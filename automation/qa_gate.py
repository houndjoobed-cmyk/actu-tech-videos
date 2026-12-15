"""Automated 2-level quality assurance gate (deterministic rules, media metrics, Gemini Vision)."""

from __future__ import annotations

import json
import pathlib
import re
import subprocess
from typing import Any

from automation.schema import SceneSpec, VideoStoryboard, build_outro_scene

FRENCH_STOPWORDS: set[str] = {
    "ne", "n", "le", "la", "les", "un", "une", "des", "du", "de", "d",
    "ce", "cet", "cette", "ces", "et", "ou", "en", "au", "aux", "a",
    "à", "pour", "par", "sur", "dans", "avec", "sans", "pas", "plus",
    "très", "tres", "tout", "tous", "toute", "toutes", "mon", "ma", "mes",
    "ton", "ta", "tes", "son", "sa", "ses", "vos", "votre", "notre", "nos",
    "qui", "que", "quoi", "si", "se", "est", "sont", "fait", "chez",
    "comment", "pourquoi", "quand", "il", "elle", "on", "nous", "vous", "ils",
    "va", "ont", "peut", "faut", "bien", "bon", "mal", "trop",
}

_ENGLISH_QUERY_MARKERS = (
    "best ",
    "how to",
    "repos",
    "top ",
    "guide for",
    "what is",
    "tutorial",
    "learn ",
    " vs ",
    "features of",
)

_FORMAL_PAT = re.compile(
    r"\b(?:vous|votre|vos|appliquez|vérifiez|mettez|protégez|n'attendez|attendez|auditez|repérez|inspectez|abonnez-vous)\b",
    re.IGNORECASE,
)
_INFORMAL_PAT = re.compile(
    r"\b(?:tu|ton|ta|tes|crée|active|commence|rédige|pousse|valide|lances?|abonne-toi)\b",
    re.IGNORECASE,
)


def _safe_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", ".").rstrip("% ").strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _qualitative_fraction(label: str, default: float = 0.72) -> float:
    low = str(label or "").strip().lower()
    if any(k in low for k in ("maximal", "maximum", "critique", "total")):
        return 0.96
    if any(k in low for k in ("très élevé", "tres eleve", "très fort", "leader")):
        return 0.86
    if any(k in low for k in ("élevé", "eleve", "fort", "haut")):
        return 0.74
    if any(k in low for k in ("moyen", "modéré", "modere")):
        return 0.54
    if any(k in low for k in ("faible", "bas", "limité", "limite", "nul")):
        return 0.30
    return default


def _strip_ellipsis(text: str) -> str:
    return re.sub(r"[…\.]{3,}$", "", text.strip()).strip()


def _smart_short(text: str, max_chars: int) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(s) <= max_chars:
        return s
    cut = s[: max_chars - 1].rsplit(" ", 1)[0].rstrip(",;:-")
    if len(cut) < max_chars // 2:
        cut = s[: max_chars - 1].rstrip()
    return f"{cut}…"


def pick_emphasis_word(
    explicit: str,
    title_words: str,
    kicker: str = "",
    fallback: str = "alerte",
) -> str:
    """Return a strong, meaningful emphasis word and reject French function/stop words."""
    clean_exp = re.sub(r"^[^\wÀ-ÿ]+|[^\wÀ-ÿ]+$", "", str(explicit or "").strip())
    if len(clean_exp) >= 3 and clean_exp.lower() not in FRENCH_STOPWORDS:
        return clean_exp.lower()

    candidates: list[str] = []
    for src in (title_words, kicker):
        for raw in re.findall(r"[A-Za-zÀ-ÿ0-9-]+", str(src or "")):
            tok = raw.strip("-").lower()
            if len(tok) >= 4 and tok not in FRENCH_STOPWORDS and not tok.isdigit():
                candidates.append(tok)
    if candidates:
        return max(candidates, key=len)
    return fallback


def detect_formal_tone(storyboard: VideoStoryboard) -> bool:
    """Infer whether non-outro scenes address the viewer with 'vous' (True) or 'tu' (False)."""
    formal_hits = 0
    informal_hits = 0
    for sc in storyboard.scenes:
        if sc.type == "outro":
            continue
        blob = f"{sc.display} {sc.kicker} {json.dumps(sc.data, ensure_ascii=False)}"
        formal_hits += len(_FORMAL_PAT.findall(blob))
        informal_hits += len(_INFORMAL_PAT.findall(blob))
    if formal_hits == informal_hits:
        return storyboard.mode == "news"
    return formal_hits > informal_hits


def _split_concise_tips(display_text: str) -> tuple[str, str]:
    clean = re.sub(r"\s+", " ", str(display_text or "")).strip()
    clean = re.sub(
        r"^(?:mon conseil|conseil pratique|à retenir|attention|piège fréquent(?: à éviter)?)\s*[:—-]\s*",
        "",
        clean,
        flags=re.IGNORECASE,
    ).strip()
    parts = [p.strip(" .,;:") for p in re.split(r"[,;:]\s+|\s+et\s+", clean) if len(p.strip()) >= 8]
    if len(parts) >= 2:
        return _smart_short(parts[0].capitalize(), 42), _smart_short(parts[1].capitalize(), 42)
    if len(parts) == 1:
        words = parts[0].split()
        mid = max(1, len(words) // 2)
        p1 = _smart_short(" ".join(words[:mid]).capitalize(), 42)
        p2 = _smart_short(" ".join(words[mid:]).capitalize(), 42) if mid < len(words) else "À appliquer dès maintenant"
        return p1, p2
    return "À appliquer sur tes projets", "Vérifie chaque étape clé"


def _make_french_search_query(scene: SceneSpec, storyboard: VideoStoryboard) -> str:
    base = str(scene.data.get("card_title") or "").strip()
    if base and not any(m in f" {base.lower()} " for m in _ENGLISH_QUERY_MARKERS):
        title_txt = " ".join(seg[0] for row in scene.title_lines for seg in row).strip()
        cand = f"{base} {title_txt}".strip() if len(base) < 14 and title_txt else base
        return _smart_short(cand, 32)
    topic_clean = re.sub(r"^(?:comment fonctionne|c'est quoi|comprendre)\s+", "", storyboard.topic, flags=re.IGNORECASE).strip()
    kicker_clean = re.sub(r"^\d+\s*[•·-]\s*", "", scene.kicker or "").strip()
    if topic_clean and kicker_clean and len(topic_clean) + len(kicker_clean) <= 30:
        return f"{kicker_clean.title()} {topic_clean}"
    return _smart_short(topic_clean or "Bonnes pratiques tech", 32)


def audit_storyboard_rules(storyboard: VideoStoryboard, brand: dict[str, Any]) -> dict[str, Any]:
    """Deterministically validate & auto-repair known storyboard rendering/tone bugs."""
    auto_fixed: list[str] = []
    warnings: list[str] = []
    blocking: list[str] = []

    if storyboard.mode == "montage":
        return {
            "passed": True,
            "auto_fixed": [],
            "warnings": [],
            "blocking": [],
        }

    use_formal = detect_formal_tone(storyboard)
    full_video_text = (
        f"{storyboard.topic} "
        + " ".join(f"{s.display} {s.kicker}" for s in storyboard.scenes)
    ).lower()

    # 0. Chapter continuity on s01 in concept mode
    if storyboard.mode == "concept" and len(storyboard.scenes) >= 2:
        s01, s02 = storyboard.scenes[0], storyboard.scenes[1]
        if not str(s01.data.get("chapter") or "").strip():
            ch2 = str(s02.data.get("chapter") or "").strip()
            if ch2:
                s01.data["chapter"] = ch2
                auto_fixed.append(f"s01: chapitre aligné sur s02 ('{ch2}')")

    for sc in storyboard.scenes:
        title_str = " ".join(seg[0] for row in sc.title_lines for seg in row).strip()

        # Keep TTS free of visual markup tokens ({pill} for chibi, [highlight] for docu)
        clean_tts = sc.tts.replace("{", "").replace("}", "").replace("[", "").replace("]", "")
        if clean_tts != sc.tts:
            sc.tts = clean_tts
            auto_fixed.append(f"{sc.id}: balises visuelles nettoyées dans tts")

        # 0b. Clear off-topic brand_logo when the brand is never discussed in topic/script
        exp_brand = str(sc.data.get("brand_logo") or "").strip().lower()
        if exp_brand and not re.search(rf"\b{re.escape(exp_brand)}\b", full_video_text):
            sc.data["brand_logo"] = ""
            auto_fixed.append(f"{sc.id}: brand_logo hors-sujet '{exp_brand}' retiré")

        # 1. White text on light cream background in concept mode
        if storyboard.mode == "concept" and sc.type != "outro":
            fixed_white = False
            new_tl = []
            for row in sc.title_lines:
                new_row = []
                for txt, col in row:
                    if str(col).lower() == "white":
                        new_row.append((txt, "ink"))
                        fixed_white = True
                    else:
                        new_row.append((txt, col))
                new_tl.append(new_row)
            if fixed_white:
                sc.title_lines = new_tl  # type: ignore[assignment]
                auto_fixed.append(f"{sc.id}: titre blanc converti en encre sombre")

        # 2. News hook / callout emphasis_word stopword guard
        if storyboard.mode == "news" and sc.type in ("hook", "callout"):
            exp = str(sc.data.get("emphasis_word") or "").strip()
            safe_emp = pick_emphasis_word(exp, title_str, sc.kicker, fallback=("alerte" if sc.type == "hook" else "vigilance"))
            if safe_emp != exp.strip().lower():
                sc.data["emphasis_word"] = safe_emp
                auto_fixed.append(f"{sc.id}: emphasis_word '{exp or '(vide)'}' → '{safe_emp}'")

        # 3. Ranking bars: normalize rows/items and warn if < 2 bars
        if sc.type == "ranking_bars":
            raw_rows = sc.data.get("rows") or sc.data.get("items") or []
            if isinstance(raw_rows, list) and raw_rows:
                norm_rows: list[dict[str, Any]] = []
                vals = [
                    v
                    for v in (_safe_float(it.get("value")) for it in raw_rows if isinstance(it, dict))
                    if v is not None
                ]
                max_val = max(vals) if vals else 100.0
                for idx_r, it in enumerate(raw_rows[:4]):
                    if not isinstance(it, dict):
                        continue
                    lbl = str(it.get("label") or it.get("title") or f"Option {idx_r + 1}").strip()
                    unit = str(it.get("unit") or "%").strip()
                    num_val = _safe_float(it.get("value"))
                    num_frac = _safe_float(it.get("fraction"))
                    if num_val is not None:
                        denom = 100.0 if ("%" in unit and max_val <= 100.0) else max(max_val, 1.0)
                        frac = max(0.08, min(1.0, num_val / denom))
                        val_txt = str(int(num_val)) if abs(num_val - round(num_val)) < 1e-6 else f"{num_val:.1f}"
                        unit_disp = f" {unit}" if unit and not unit.startswith(" ") else unit
                        sub = f"{val_txt}{unit_disp}".strip()
                    else:
                        sub = str(it.get("sub") or it.get("subtitle") or it.get("value") or "").strip()
                        frac = max(0.08, min(1.0, num_frac if num_frac is not None else _qualitative_fraction(sub)))
                    norm_rows.append(
                        {
                            "label": lbl,
                            "value": num_val if num_val is not None else it.get("value"),
                            "unit": unit if num_val is not None else "",
                            "fraction": frac,
                            "sub": sub,
                            "highlight": bool(it.get("highlight", idx_r == 0)),
                        }
                    )
                if "rows" not in sc.data or not sc.data.get("rows"):
                    auto_fixed.append(f"{sc.id}: barres normalisées depuis data.items")
                sc.data["rows"] = norm_rows
            if len(sc.data.get("rows") or []) < 2:
                blocking.append(f"{sc.id}: ranking_bars contient moins de 2 barres comparatives")

        # 4. Concept checklist French search_query guard & clean length <= 36 chars (no '…')
        if storyboard.mode == "concept" and sc.type == "checklist":
            sq = str(sc.data.get("search_query") or "").strip()
            sq_low = f" {sq.lower()} "
            if (not sq) or any(m in sq_low for m in _ENGLISH_QUERY_MARKERS):
                new_sq = _make_french_search_query(sc, storyboard)
                sc.data["search_query"] = new_sq.rstrip("…").strip()
                auto_fixed.append(f"{sc.id}: search_query anglais/vide '{sq}' → '{sc.data['search_query']}'")
            elif len(sq) > 36:
                words = sq.split()
                trimmed = ""
                for w in words:
                    cand = f"{trimmed} {w}".strip()
                    if len(cand) <= 34:
                        trimmed = cand
                    else:
                        break
                new_sq = trimmed or sq[:34].strip()
                sc.data["search_query"] = new_sq
                auto_fixed.append(f"{sc.id}: search_query raccourci sans coupure → '{new_sq}'")

        # 5. Prevent verbatim subtitle dumps in limitation & callout
        if sc.type == "limitation":
            has_cmp = bool(sc.data.get("good_label") or sc.data.get("bad_label"))
            has_chibi_lim = storyboard.mode == "chibi" and bool(
                sc.data.get("struck_label") or sc.data.get("before_title") or sc.data.get("icon_index") is not None
            )
            rows = [str(r).strip() for r in (sc.data.get("rows") or []) if str(r).strip()]
            if not has_cmp and not has_chibi_lim and (not rows or rows == [sc.display]):
                p1, p2 = _split_concise_tips(sc.display)
                sc.data["rows"] = [p1, p2]
                auto_fixed.append(f"{sc.id}: points concis générés pour limitation")
            for r in sc.data.get("rows") or []:
                if len(str(r)) > 85:
                    warnings.append(f"{sc.id}: ligne dossier longue ({len(str(r))} car.)")

        if sc.type == "checklist":
            for r in sc.data.get("rows") or []:
                if len(str(r)) > 85:
                    warnings.append(f"{sc.id}: ligne checklist longue ({len(str(r))} car.)")

        if sc.type == "callout":
            has_chibi_flow = bool(
                sc.data.get("flow_icons") or sc.data.get("flow_nodes") or sc.data.get("flow_result")
            )
            if not has_chibi_flow:
                l1 = str(sc.data.get("line1") or "").strip()
                l2 = str(sc.data.get("line2") or "").strip()
                if not (l1 and l2):
                    p1, p2 = _split_concise_tips(sc.display)
                    if not l1:
                        sc.data["line1"] = p1
                    if not l2:
                        sc.data["line2"] = p2
                    auto_fixed.append(f"{sc.id}: conseils courts line1/line2 extraits pour callout")

        # 6. News cards4 headline vs bullet count consistency
        if storyboard.mode == "news" and sc.type == "cards4":
            items = sc.data.get("items") or []
            if ("QUATRE" in title_str.upper() or re.search(r"\b4\b", title_str)) and len(items) < 4:
                warnings.append(f"{sc.id}: titre mentionne 4 faits mais items={len(items)}")

    # 7. Outro tone alignment (tu vs vous) only when not overriding a custom user script/PDF
    ctx_meta = storyboard.context_assets or {}
    has_custom_script = bool(str(ctx_meta.get("user_script") or "").strip() or ctx_meta.get("user_pdfs"))
    if storyboard.mode in ("news", "concept", "pop") and not has_custom_script:
        outro = storyboard.scenes[-1]
        outro_is_formal = "abonnez-vous" in outro.display.lower()
        if outro_is_formal != use_formal:
            storyboard.scenes[-1] = build_outro_scene(outro.id, brand, mode=storyboard.mode, formal=use_formal)
            auto_fixed.append(
                f"{outro.id}: outro harmonisé ({'vouvoiement' if use_formal else 'tutoiement'})"
            )

    return {
        "passed": len(blocking) == 0,
        "auto_fixed": auto_fixed,
        "warnings": warnings,
        "blocking": blocking,
    }


def audit_media_metrics(
    mp4_path: pathlib.Path,
    render_stats: dict[str, Any],
    ffmpeg_bin: str,
    mode: str = "news",
) -> dict[str, Any]:
    """Verify rendered MP4 technical metrics (duration, file size, loudness)."""
    warnings: list[str] = []
    blocking: list[str] = []

    dur = float(render_stats.get("duration_sec") or 0.0)
    size_mb = float(render_stats.get("size_mb") or 0.0)
    min_dur = 12.0 if mode in ("chibi", "story3d", "saas", "montage") else 28.0
    if dur < min_dur:
        blocking.append(f"Durée trop courte ({dur}s < {min_dur:.0f}s)")
    elif dur > 82.0:
        warnings.append(f"Vidéo longue ({dur}s > 82s)")

    if not mp4_path.exists() or size_mb < 0.3:
        blocking.append(f"Fichier MP4 invalide ou trop petit ({size_mb} Mo)")

    mean_db: float | None = None
    max_db: float | None = None
    if mp4_path.exists() and ffmpeg_bin:
        try:
            proc = subprocess.run(
                [ffmpeg_bin, "-i", str(mp4_path), "-af", "volumedetect", "-f", "null", "-"],
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )
            stderr = proc.stderr or ""
            m_mean = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", stderr)
            m_max = re.search(r"max_volume:\s*([-\d.]+)\s*dB", stderr)
            if m_mean:
                mean_db = float(m_mean.group(1))
            if m_max:
                max_db = float(m_max.group(1))
            if mean_db is not None:
                if mean_db < -29.0:
                    blocking.append(f"Audio trop faible ({mean_db:.1f} dB)")
                elif mean_db > -8.0:
                    warnings.append(f"Audio très fort ({mean_db:.1f} dB)")
        except Exception as exc:
            warnings.append(f"Mesure audio ignorée ({exc})")

    return {
        "passed": len(blocking) == 0,
        "duration_sec": dur,
        "size_mb": size_mb,
        "mean_volume_db": mean_db,
        "max_volume_db": max_db,
        "warnings": warnings,
        "blocking": blocking,
    }


def audit_contact_sheet_vision(
    sheet_path: pathlib.Path,
    storyboard: VideoStoryboard,
) -> dict[str, Any]:
    """Inspect all rendered scenes in qa_sheet.jpg using Gemini Vision (multimodal)."""
    if not sheet_path.is_file():
        return {
            "available": False,
            "passed": True,
            "score": None,
            "blocking_issues": [],
            "minor_notes": ["Planche qa_sheet.jpg absente"],
            "fix_instructions": "",
        }

    try:
        from google.genai import types
        from automation.storyboard_gen import _call_gemini_with_retry, _extract_json, _get_client

        manifest = [
            {
                "id": sc.id,
                "type": sc.type,
                "kicker": sc.kicker,
                "title": " ".join(seg[0] for row in sc.title_lines for seg in row).strip(),
                "display": sc.display,
            }
            for sc in storyboard.scenes
        ]
        prompt = f"""Tu es le contrôleur qualité vidéo senior d'Actu Tech ({storyboard.mode}).
Inspecte attentivement cette planche contact contenant 1 image par scène (dans l'ordre s01..s{len(storyboard.scenes):02d}) pour la vidéo « {storyboard.topic} ».

MANIFESTE DES SCÈNES :
{json.dumps(manifest, ensure_ascii=False, indent=2)}

VÉRIFIE CES 9 POINTS STRICTS :
1. Texte tronqué ou coupé par « … » à l'intérieur d'un titre, d'une fiche Dossier, d'une carte ou de la barre de recherche.
2. Mot d'emphase rouge isolé absurde ou mot-outil vide (ex: « ne », « le », « de » en géant au centre) ou doublon exact titre+mot.
3. Graphique vide ou incomplet (ex: barre unique sans valeurs ni comparaison dans ranking_bars).
4. Texte anglais non intentionnel dans l'interface française (ex: requête de recherche anglaise) ou logo de marque hors-sujet (ex: logo Google/Cloudflare sur un sujet généraliste qui n'en parle pas).
5. Carte ou fiche Dossier principale recopiant mot pour mot toute la phrase du sous-titre du bas au lieu d'un résumé court.
6. Chevauchement illisible ou contraste texte/fond cassé (texte blanc sur fond crème, etc.).
7. Faute d'orthographe ou écriture phonétique ridicule (ex: « Guitte-Heub », « Clôde » à l'écran).
8. Écran noir/cassé ou deux scènes consécutives visuellement identiques.
9. Texte positif barré par erreur en rouge (ex: « 100 % LÉGAL » ou « GRATUIT » rayé en rouge), ou fenêtre logicielle blanche quasi vide avec une icône éclair générique sans capture ni sous-titre.

CONVENTIONS NORMALES DE LA CHARTE (NE PAS SIGNALER COMME ANOMALIE) :
- Les sous-titres tout en bas s'affichent dynamiquement par tranches de 2 à 3 mots parlés (c'est NORMAL sur une capture fixe qu'une phrase ne soit pas complète tout en bas).
- Une scène `window` multi-panneaux (`panels` à 2 outils, ex: Photopea puis Inkscape, ou DaVinci puis Blender) bascule d'un outil à l'autre au milieu de la scène : sur la capture fixe de la planche, un seul des deux panneaux est visible à cet instant, et ce n'est PAS une erreur.
- En mode `news`, le grand chiffre ou l'année en haut (`2026`, `238M`) au-dessus du journal `Le Quotidien Tech`, ainsi que le tampon rouge (`CRITIQUE`, `PATCHÉ`) sur les fiches Dossier font partie du design normal.
- En mode `concept`, les vignettes blanches peuvent contenir une icône vectorielle générique si aucune marque spécifique n'est concernée.

Note globale sur 10 (`score`). Déclare `passed: false` UNIQUEMENT s'il y a au moins 1 défaut bloquant réel parmi les points 1 à 8 (jamais sur les conventions normales).
Si `passed: false`, rédige `fix_instructions` en français clair pour corriger le JSON du storyboard en 1 passe (sans changer le format/sujet).

RÉPONDS STRICTEMENT EN JSON :
{{
  "passed": true,
  "score": 9,
  "blocking_issues": [],
  "minor_notes": [],
  "fix_instructions": ""
}}"""

        client = _get_client()
        resp = _call_gemini_with_retry(
            client=client,
            contents=[
                types.Part.from_bytes(data=sheet_path.read_bytes(), mime_type="image/jpeg"),
                prompt,
            ],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
            ),
            retries=2,
            preferred_models=[
                "gemini-3.5-flash",
                "gemini-3.5-flash-lite",
                "gemini-3.1-flash-lite",
                "gemini-3-flash-preview",
            ],
            role="qa",
        )
        parsed = _extract_json(resp.text or "{}")
        blocking = [str(x).strip() for x in (parsed.get("blocking_issues") or []) if str(x).strip()]
        minor = [str(x).strip() for x in (parsed.get("minor_notes") or []) if str(x).strip()]
        score_raw = parsed.get("score")
        score = int(score_raw) if isinstance(score_raw, (int, float)) else None
        passed = bool(parsed.get("passed", len(blocking) == 0)) and len(blocking) == 0
        return {
            "available": True,
            "passed": passed,
            "score": score,
            "blocking_issues": blocking,
            "minor_notes": minor,
            "fix_instructions": str(parsed.get("fix_instructions") or "").strip(),
        }
    except Exception as exc:
        print(f"[qa_gate] Vision QA skipped: {exc}", flush=True)
        return {
            "available": False,
            "passed": True,
            "score": None,
            "blocking_issues": [],
            "minor_notes": [f"QA visuel IA indisponible ({exc})"],
            "fix_instructions": "",
        }
