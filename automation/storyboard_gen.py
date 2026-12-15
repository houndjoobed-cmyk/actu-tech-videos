"""Gemini-powered topic research, storyboard generation, and Telegram feedback revision."""

from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import re
import time
from typing import Any, Literal

from google import genai
from google.genai import types
from pydantic import ValidationError

from automation.schema import VideoMode, VideoStoryboard, build_outro_scene

DEFAULT_MODEL = os.environ.get("GEMINI_MODEL", "").strip() or "gemini-4-hydrogen"

PHONETIC_GUIDE = """
RÈGLES OBLIGATOIRES D'ORTHOGRAPHE ET DE VOIX OFF (`display` et `tts`) :
Le moteur de voix off par défaut (`edge-tts` multilingue) prononce naturellement le français ET les termes techniques anglais.
1. ORTHOGRAPHE EXACTE PARTOUT : écris TOUJOURS les vrais noms propres et termes tech correctement orthographiés
   (GitHub, Claude, Anthropic, OpenAI, ChatGPT, Google, Vercel, Docker, API, Cloud, Pull Request, Commit, tokens, benchmarks, Zero Trust, phishing, ransomware, framework, prompt...)
   dans TOUS les champs : `title_lines`, `kicker`, `data`, `social`, `display` et `tts`.
2. INTERDICTION ABSOLUE d'écrire des transcriptions phonétiques inventées (JAMAIS « Guitte-Heub », « Clôde », « Antropike », « Gougle », « Vèrcèle », « tokènes », « bèntchemarks », « Pôle-Request », etc.).
3. `display` et `tts` doivent contenir la MÊME phrase complète parlée en voix off (1 à 2 phrases fluides, ~12 à 25 mots).
   Ne mets JAMAIS un simple titre court en MAJUSCULES dans `display` !
"""

SCENE_CATALOG_GUIDE = """
CATALOGUE STRICT DES 10 TYPES DE SCÈNES (`type` + structure exacte de `data`) :
Longueur cible totale : 7 à 9 scènes, ~135 à 165 mots au total dans `display` (durée finale dynamique ~55 à 65 secondes).
Chaque titre (`title_lines`) contient 1 à 2 lignes max, courtes (<= 16 caractères par ligne), sous forme [[texte, "ink"|"red"|"white"], ...].
`kicker` est un court sur-titre en MAJUSCULES (<= 28 caractères).

1. `hook` (TOUJOURS en scène s01 — accroche forte dans les 3 premières secondes)
   data: {
     "mascot_expr": "wink" | "happy" | "smug" | "worry",
     "mascot_label": "IA" (ou "4", "!", "CYB" — max 3 caractères),
     "badge_text": "NOUVEAU !" (ou "ALERTE !", "ESSENTIEL", max 16 car.),
     "icon": "star" | "ai" | "shield" | "rocket" | "code" | "api" | "chart" | "flask" | "phone",
     "brand_logos": ["openai", "anthropic"] // optionnel : 1 à 3 logos de marques affichés côte à côte (ex: chatgpt/openai, claude/anthropic, google/gemini, github, docker)
   }

2. `cards4` (3 ou 4 cartes empilées avec icône)
   data: {
     "items": [
       {"title": "TITRE COURT", "subtitle": "Explication en 5-7 mots", "icon": "code|api|ai|chart|shield|flask|star|rocket|phone", "color": "yellow|green|peach|blue|white"}
     ]
   }

3. `levels` (2 à 4 barres horizontales progressives)
   data: {
     "items": [
       {"label": "ÉTAPE 1", "sub": "Courte note", "fraction": 0.30, "color": "green|yellow|orange|red|blue"}
     ],
     "stamp_text": "Optionnel ex: ULTRA RAPIDE"
   }

4. `checklist` (1 grande carte contenant 3 lignes cochées en vert)
   data: {
     "card_title": "CE QU'IL FAIT" (optionnel),
     "rows": ["Point clé numéro un", "Point clé numéro deux", "Point clé numéro trois"]
   }

5. `big_stat` (1 chiffre géant animé + jauge + badge)
   data: {
     "stat_value": 95,
     "stat_prefix": "−",
     "stat_suffix": " %",
     "card_label": "DE TEMPS GAGNÉ",
     "gauge_fraction": 0.95,
     "badge_text": "RECORD",
     "footer_text": "Précision courte sous la carte"
   }

6. `ranking_bars` (comparatif 2 ou 3 barres horizontales sur 100)
   data: {
     "rows": [
       {"label": "MODÈLE A", "value": 84.2, "unit": " %", "highlight": true},
       {"label": "MODÈLE B", "value": 71.8, "unit": " %", "highlight": false}
     ],
     "badge_text": "N°1"
   }

7. `versus` (2 cartes face à face avec pastille VS)
   data: {
     "left_title": "OPTION A",
     "left_value": "84,2",
     "left_unit": "%",
     "right_title": "OPTION B",
     "right_value": "71,8",
     "right_unit": "%",
     "footer_text": "Comparaison sur un critère clair"
   }

8. `limitation` (OBLIGATOIRE au moins 1 fois pour la crédibilité : nuance, risque, limite ou piège)
   data: {
     "card_title": "CE QU'IL FAUT SAVOIR",
     "good_label": "Avantage / Cas idéal",
     "good_value": "Rapide",
     "bad_label": "Limite / Risque",
     "bad_value": "À vérifier",
     "badge_text": "ATTENTION",
     "mascot_label": "!"
   }

9. `callout` (conseil pratique avec grande bulle verte + mascotte)
   data: {
     "line1": "Premier conseil court",
     "line2": "Deuxième conseil court",
     "mascot_expr": "wink" | "happy" | "smug",
     "mascot_label": "IA"
   }

10. `outro` (TOUJOURS en dernière scène)
   data: {
     "line1": "ACTU TECH",
     "line2": "IA & CYBERSÉCURITÉ",
     "tagline": "Veille IA, Cyber & Concepts Tech",
     "cta": "S'ABONNER",
     "cta_keyword": "MOTCLE_SI_COMMENTAIRE",
     "mascot_label": "IA"
   }

11. `window` (fenêtre / carte dédiée pour montrer une CAPTURE D'ÉCRAN réelle `CAPTURE #i` et/ou une ICÔNE `ICÔNE #i`)
   data: {
     "window_title": "Nom du logiciel / site",
     "screenshot_index": 1,
     "icon_index": 1,
     "badge_text": "Note courte ✓",
     "panels": [
       {"title": "Outil 1", "screenshot_index": 1, "icon_index": 1, "badge_text": "..."}
     ]
   }
Note : si l'utilisateur a fourni des icônes (`ICÔNE #1..M`) ou captures (`CAPTURE #1..N`), tu peux aussi ajouter `user_icon_index` dans les items de `cards4`/`levels` et `icon_index` / `screenshot_index` dans `hook`, `big_stat`, `callout` !
"""

CHIBI_SCENE_CATALOG_GUIDE = """
CATALOGUE STRICT DES SCÈNES POUR LE MODE `chibi` (Blueprint + Avatar Chibi + Pilules Indigo) :
IMPORTANT : utilise UNIQUEMENT ces champs dans `data` ! N'invente JAMAIS de marques ou chiffres absents du sujet/script (jamais de « Claude », « ChatGPT », « document-brut.pdf », « 84 000 », « 80 000 » ou « DOC » s'ils ne sont pas dans le script).
- N'inclus `icon_index`, `left_icon_index`, `right_icon_indices`, `user_icon_index`, `flow_icons` ou `screenshot_index` QUE si des icônes / captures réelles sont listées dans le brief ; s'il y a 0 image fournie, laisse ces champs absents et renseigne `subtitle` + `tags` / `right_lines`.
Sur chaque scène `s01..sNN`, tu peux définir :
- `"chibi_pose"`: `""` (masqué sur `s01` hook) ou `"present" | "stop" | "magnifier" | "shock" | "wink" | "point"`
- `"rail_step"`: `0` (masqué), `1`, `2` ou `3` (doit correspondre aux 3 labels de `s01.data.rail_labels`)

Types disponibles pour `chibi` :
1. `hook` (TOUJOURS en `s01`)
   data: {
     "rail_labels": ["Étape 1", "Étape 2", "Étape 3"], // 3 mots très courts tirés du script (ex: ["Design", "Vidéo", "Ton studio"])
     "chibi_pose": "",
     "hook_question": "Titre d'accroche court",
     "badge_text": "Pilule indigo ex: GRATUIT",
     "left_title": "Coût ou problème actuel",
     "left_sub": "Courte précision optionnelle",
     "left_badge": "ex: 67 €/mois",
     "left_icon_index": 4, // index ICÔNE #... si pertinent
     "right_title": "Solution gratuite",
     "right_icon_indices": [3, 5, 6, 1], // ou "right_lines": ["✓ Point 1", "✓ Point 2", "✓ Point 3"]
     "right_badge": "ex: 0 € / mois",
     "old_value": 67, // entier optionnel pour compteur animé (avec "new_value" et "value_suffix")
     "new_value": 0,
     "value_suffix": " €/mois",
     "counter_label": "ABONNEMENT MENSUEL",
     "brand_tag": "Actu Tech • Gratuit"
   }

2. `limitation` (problème, coût caché ou comparatif Avant/Après)
   data: {
     "chibi_pose": "stop",
     "rail_step": 0,
     "struck_label": "Ce qu'on veut éviter ex: Abonnement 67 €/mois",
     // Option A (focus simple avec icône ex: cadenas) :
     "icon_index": 4,
     "card_title": "Titre court du blocage ou de la limite",
     "card_sub": "Courte phrase explicative (<= 50 car.)",
     "badge_text": "Ce qui change ✓",
     // Option B (comparaison 2 cartes) :
     "before_title": "Payant", "before_sub": "...", "before_icon_index": 4,
     "after_title": "Libre", "after_sub": "...", "after_icon_index": 2
   }

3. `cards4` (2, 3 ou 4 cartes outils/points clés — supporte 4 cartes en grille 2x2 !)
   data: {
     "chibi_pose": "present",
     "rail_step": 0,
     "card_title": "Titre de section (ex: 4 alternatives gratuites)",
     "items": [
       {"title": "Photopea", "subtitle": "remplace Photoshop", "user_icon_index": 3}
     ],
     // NE METS "targets" QUE si des plateformes cibles sont citées dans le script ; NE METS PAS ["Claude","ChatGPT"] !
     // NE METS "metric_label" QUE si le script parle d'une jauge/saturation (ex: charge CPU).
     "badge_text": "Optionnel ex: 100 % gratuit"
   }

4. `window` (fenêtre macOS avec vraie capture d'écran OU 2 outils en transition dans la même scène)
   data: {
     "chibi_pose": "magnifier",
     "rail_step": 1,
     // Utilise "panels" (liste de 1 ou 2 objets) quand une scène présente 1 OU 2 logiciels successifs :
     "panels": [
       {
         "title": "Photopea — Navigateur",
         "screenshot_index": 3, // index CAPTURE #... réel !
         "icon_index": 3,       // index ICÔNE #... réel
         "badge_text": "Dans le navigateur • 0 €"
       },
       {
         "title": "Inkscape — Vectoriel",
         "icon_index": 5,       // si pas de capture dédiée, affiche une belle carte vitrine avec son icône
         "subtitle": "Logos, icônes & illustrations SVG",
         "tags": ["SVG", "Vectoriel", "Gratuit"],
         "badge_text": "Open source • PC & Mac"
       }
     ]
     // (Pour 1 seul écran, tu peux aussi mettre directement "window_title", "screenshot_index", "icon_index", "badge_text".)
   }

5. `checklist` (3 ou 4 pilules vertes cochées en cascade)
   data: {
     "chibi_pose": "wink",
     "rail_step": 3,
     "icon_index": 2,
     "card_title": "Ce qui est garanti",
     "rows": ["PC & Mac", "Sans filigrane", "Usage professionnel"]
   }

6. `callout` (schéma flux horizontal ou conseil clé)
   data: {
     "chibi_pose": "shock",
     "rail_step": 3,
     "card_title": "TON STUDIO COMPLET",
     "flow_icons": [3, 5, 6, 1], // jusqu'à 4 index ICÔNE #... -> "Ton studio" -> "0 € / mois"
     "flow_left_label": "4 logiciels pros",
     "flow_center": "Ton studio",
     "flow_center_sub": "Design & Vidéo",
     "flow_result": "0 € / mois",
     "flow_result_sub": "Pour toujours",
     "badge_text": "Économie : 800 €/an"
   }

7. `big_stat` (1 chiffre géant animé OU tableau comparatif réel)
   data: {
     "stat_value": 0, "stat_prefix": "", "stat_suffix": " € / mois",
     "card_label": "TON NOUVEAU BUDGET", "badge_text": "100 % GRATUIT", "icon_index": 2
   }

8. `terminal` / `grid` (uniquement si le script montre une commande terminal ou un traitement par lot)

9. `outro` (TOUJOURS en dernière scène)
   data: {
     "chibi_pose": "point",
     "rail_step": 3,
     "cta_keyword": "MOTCLE", // mot exact cité après "Commente ..." dans le script !
     "dm1": "Voici la liste complète !",
     "dm2": "Tous les liens sont prêts."
   }
"""


def _get_client() -> genai.Client:
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("Variable d'environnement GEMINI_API_KEY manquante.")
    try:
        return genai.Client(api_key=api_key, http_options=types.HttpOptions(api_version="v1beta", timeout=65_000))
    except TypeError:
        try:
            return genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=65_000))
        except TypeError:
            return genai.Client(api_key=api_key)


def _extract_json(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        text = text[start : end + 1]
    return json.loads(text)


def _recent_topics_summary(history: dict[str, Any], limit: int = 40) -> list[str]:
    videos = history.get("videos", [])[-limit:]
    out: list[str] = []
    for v in videos:
        t = str(v.get("topic", "")).strip()
        title = str(v.get("title", "")).strip()
        if t:
            out.append(f"- {t}" + (f" ({title})" if title else ""))
    return out


def _is_quota_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(m in msg for m in ("429", "resource_exhausted", "exceeded your current quota", "quota"))


def _is_transient_gemini_error(exc: Exception) -> bool:
    msg = str(exc)
    markers = (
        "503",
        "429",
        "500",
        "504",
        "UNAVAILABLE",
        "RESOURCE_EXHAUSTED",
        "DEADLINE_EXCEEDED",
        "high demand",
        "overloaded",
        "timeout",
        "timed out",
        "ReadTimeout",
    )
    return any(m.lower() in msg.lower() for m in markers)


def _parse_quota_error_meta(msg: str) -> tuple[int | None, int | None]:
    """Extract daily quota limit and retry_delay_sec from a Gemini 429 error string."""
    limit_val: int | None = None
    m_lim = re.search(r"limit:\s*(\d+)", msg) or re.search(r'"quotaValue"\s*:\s*"(\d+)"', msg)
    if m_lim:
        try:
            limit_val = int(m_lim.group(1))
        except ValueError:
            pass
    retry_sec: int | None = None
    m_del = re.search(r'"retryDelay"\s*:\s*"(\d+)s"', msg)
    if m_del:
        try:
            retry_sec = int(m_del.group(1))
        except ValueError:
            pass
    else:
        m_hms = re.search(r"retry in\s+(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?", msg, re.IGNORECASE)
        if m_hms and any(m_hms.groups()):
            h = int(m_hms.group(1) or 0)
            mi = int(m_hms.group(2) or 0)
            sc = int(float(m_hms.group(3) or 0))
            retry_sec = h * 3600 + mi * 60 + sc
    return limit_val, retry_sec


def _report_ai_usage_to_worker(events: list[dict[str, Any]]) -> None:
    """Best-effort report of Gemini model usage/429 events to the Cloudflare Worker KV."""
    if not events:
        return
    token = (
        os.environ.get("IMAGE_API_SECRET", "").strip()
        or os.environ.get("RUNNER_API_SECRET", "").strip()
        or os.environ.get("TELEGRAM_WEBHOOK_SECRET", "").strip()
    )
    if not token:
        return
    base = (
        os.environ.get("BRIEF_API_URL", "").strip()
        or "https://actu-tech-telegram-webhook.houndjoobed.workers.dev/brief"
    ).rstrip("/")
    try:
        import requests

        requests.post(
            f"{base}/ai-usage",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"events": events},
            timeout=6,
        )
    except Exception:
        pass


def _call_gemini_with_retry(
    client: genai.Client,
    contents: Any,
    config: types.GenerateContentConfig,
    retries: int = 2,
    preferred_models: list[str] | None = None,
    role: str = "video",
) -> Any:
    models: list[str] = []
    if preferred_models:
        for pm in preferred_models:
            m = str(pm or "").strip()
            if m and m not in models:
                models.append(m)
    else:
        models.append(DEFAULT_MODEL)
        for extra in os.environ.get("GEMINI_FALLBACK_MODELS", "").split(","):
            m = extra.strip()
            if m and m not in models:
                models.append(m)
    for fb in (
        "gemini-4-hydrogen",
        "gemini-3.5-flash",
        "gemini-3-flash-preview",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    ):
        if fb not in models:
            models.append(fb)

    delays = [3, 8]
    last_exc: Exception | None = None
    usage_events: list[dict[str, Any]] = []

    for idx, model_name in enumerate(models):
        max_attempts = max(1, min(2, retries))
        for attempt in range(max_attempts):
            try:
                print(
                    f"[storyboard_gen] Calling {model_name} (attempt {attempt + 1}/{max_attempts})...",
                    flush=True,
                )
                resp = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=config,
                )
                usage_events.append({"model": model_name, "role": role, "status": 200})
                _report_ai_usage_to_worker(usage_events)
                return resp
            except Exception as exc:
                msg = str(exc)
                last_exc = exc
                if ("404" in msg or "NOT_FOUND" in msg) and idx < len(models) - 1:
                    print(
                        f"[storyboard_gen] Model {model_name} unavailable (404), falling back...",
                        flush=True,
                    )
                    break
                if idx > 0 and ("404" in msg or "NOT_FOUND" in msg):
                    break
                if _is_quota_error(exc):
                    lim, retry_s = _parse_quota_error_meta(msg)
                    usage_events.append({
                        "model": model_name,
                        "role": role,
                        "status": 429,
                        "limit": lim,
                        "retry_delay_sec": retry_s,
                    })
                    print(
                        f"[storyboard_gen] Quota exhausted on {model_name} (429), switching immediately...",
                        flush=True,
                    )
                    break
                if _is_transient_gemini_error(exc) and attempt < max_attempts - 1:
                    delay = delays[min(attempt, len(delays) - 1)]
                    print(
                        f"[storyboard_gen] Gemini transient error on {model_name} "
                        f"(attempt {attempt + 1}/{max_attempts}), retrying in {delay}s...",
                        flush=True,
                    )
                    time.sleep(delay)
                    continue
                if _is_transient_gemini_error(exc):
                    break
                _report_ai_usage_to_worker(usage_events)
                raise

    _report_ai_usage_to_worker(usage_events)
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("Aucun modèle Gemini disponible.")


def _fetch_rss_headlines(limit: int = 12) -> list[dict[str, str]]:
    """Fetch fresh real tech & cybersecurity news headlines from free public RSS feeds."""
    import xml.etree.ElementTree as ET
    import requests

    feeds = [
        ("The Hacker News", "https://feeds.feedburner.com/TheHackersNews"),
        ("BleepingComputer", "https://www.bleepingcomputer.com/feed/"),
        ("TechCrunch", "https://techcrunch.com/feed/"),
    ]
    items: list[dict[str, str]] = []
    for source_name, url in feeds:
        try:
            resp = requests.get(
                url,
                headers={"User-Agent": "ActuTechVideoBot/1.0"},
                timeout=12,
            )
            if not resp.ok:
                continue
            root = ET.fromstring(resp.content)
            for el in root.findall(".//item")[:5]:
                title = (el.findtext("title") or "").strip()
                link = (el.findtext("link") or "").strip()
                desc_raw = (el.findtext("description") or "").strip()
                desc = re.sub(r"<[^>]+>", " ", desc_raw)
                desc = re.sub(r"\s+", " ", desc).strip()[:220]
                if title and link:
                    items.append({"source": source_name, "title": title, "summary": desc, "url": link})
        except Exception as exc:
            print(f"[storyboard_gen] RSS fetch skipped ({source_name}): {exc}", flush=True)
    return items[:limit]


def _research_latest_news(
    client: genai.Client,
    recent_topics: list[str],
    topic_override: str | None = None,
) -> tuple[str, list[str]]:
    """Step 1: Search live RSS feeds + Gemini Google Search for a verified tech/AI/cyber news item."""
    today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    excluded = "\n".join(recent_topics) if recent_topics else "Aucun sujet précédent."
    rss_items = [] if topic_override else _fetch_rss_headlines(limit=12)
    rss_block = ""
    rss_urls: list[str] = []
    if rss_items:
        lines = []
        for idx, it in enumerate(rss_items, 1):
            lines.append(f"{idx}. [{it['source']}] {it['title']} — {it['summary']} ({it['url']})")
            rss_urls.append(it["url"])
        rss_block = "\nACTUALITÉS RÉELLES DU JOUR (FLUX RSS VÉRIFIÉS) :\n" + "\n".join(lines) + "\n"

    if topic_override:
        query_prompt = (
            f"Date du jour : {today}. Recherche des informations précises, vérifiées et récentes "
            f"sur ce sujet tech/IA/cybersécurité : « {topic_override} ».\n"
            "Fournis un dossier factuel en français avec :\n"
            "1. Un titre clair du sujet.\n"
            "2. Les faits et chiffres exacts vérifiés (versions, benchmarks, prix, dates, impact concret).\n"
            "3. Au moins une limite, nuance ou précaution réelle.\n"
            "4. Comment les développeurs ou utilisateurs peuvent le tester ou s'en protéger.\n"
            "5. Les URLs des sources consultées."
        )
    else:
        query_prompt = (
            f"Date du jour : {today}. Choisis UNE actualité tech ou cybersécurité majeure et réelle parmi les flux RSS ci-dessous "
            "(ou via Google Search si disponible). NE PARLE JAMAIS de notre propre pipeline vidéo.\n"
            f"{rss_block}\n"
            f"INTERDIT de choisir un sujet déjà traité ci-dessous :\n{excluded}\n\n"
            "Fournis un dossier factuel structuré en français avec :\n"
            "1. Sujet précis et angle accrocheur.\n"
            "2. 4 à 6 faits/chiffres vérifiés tirés des sources (n'invente aucun chiffre).\n"
            "3. Au moins 1 limite, risque ou nuance vérifiée.\n"
            "4. Application concrète ou mesure de protection.\n"
            "5. Les URLs exactes des sources."
        )

    sources: list[str] = []
    if not rss_items:
        try:
            resp = client.models.generate_content(
                model=DEFAULT_MODEL,
                contents=query_prompt,
                config=types.GenerateContentConfig(
                    tools=[types.Tool(google_search=types.GoogleSearch())],
                    temperature=0.2,
                ),
            )
            brief = resp.text or ""
            for cand in getattr(resp, "candidates", []) or []:
                gm = getattr(cand, "grounding_metadata", None)
                if gm and getattr(gm, "grounding_chunks", None):
                    for ch in gm.grounding_chunks:
                        web = getattr(ch, "web", None)
                        if web and getattr(web, "uri", None):
                            sources.append(str(web.uri))
            if brief.strip():
                merged = list(dict.fromkeys(sources + rss_urls))[:5]
                return brief, merged
        except Exception as exc:
            print(f"[storyboard_gen] Google Search fallback triggered: {exc}", flush=True)

    # Fallback using RSS headlines directly without Google Search grounding
    resp = _call_gemini_with_retry(
        client=client,
        contents=query_prompt.replace("(ou via Google Search si disponible)", ""),
        config=types.GenerateContentConfig(temperature=0.25),
    )
    return (resp.text or f"Actualité technique sur : {topic_override or 'la cybersécurité IA'}."), rss_urls[:4]


def pick_topic(
    mode: VideoMode,
    topics_cfg: dict[str, Any],
    history: dict[str, Any],
    topic_override: str | None = None,
) -> tuple[str, str | None]:
    """Select the next topic without repeating anything in history."""
    if topic_override:
        return topic_override.strip(), None

    used_ids = {str(v.get("topic_id", "")) for v in history.get("videos", [])}
    used_topics_lower = {str(v.get("topic", "")).strip().lower() for v in history.get("videos", [])}

    for item in topics_cfg.get("priority_queue", []):
        if isinstance(item, str):
            item_topic = item.strip()
            item_id = f"pq:{item_topic.lower()[:60]}"
            if item_topic and item_id not in used_ids and item_topic.lower() not in used_topics_lower:
                return item_topic, item_id
        elif isinstance(item, dict):
            item_mode = item.get("mode")
            item_topic = str(item.get("topic", "")).strip()
            item_id = str(item.get("id", "")).strip() or (f"pq:{item_topic.lower()[:60]}" if item_topic else "")
            if item_mode and item_mode != mode:
                continue
            if item_topic and item_topic.lower() not in used_topics_lower and item_id not in used_ids:
                return item_topic, item_id

    if mode == "concept":
        for item in topics_cfg.get("concept_bank", []):
            item_id = str(item.get("id", ""))
            item_topic = str(item.get("topic", "")).strip()
            if item_id not in used_ids and item_topic.lower() not in used_topics_lower:
                return item_topic, item_id

    return "", None


_PHONETIC_FIXES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bguitte[- ]?heub\b", re.IGNORECASE), "GitHub"),
    (re.compile(r"\bcl[ôo]de\b", re.IGNORECASE), "Claude"),
    (re.compile(r"\bantropike\b", re.IGNORECASE), "Anthropic"),
    (re.compile(r"\bgougle\b", re.IGNORECASE), "Google"),
    (re.compile(r"\bv[èe]rc[èe]le\b", re.IGNORECASE), "Vercel"),
    (re.compile(r"\bop[èe]ne\s+[ée]\s+a[ïi]e\b", re.IGNORECASE), "OpenAI"),
    (re.compile(r"\btchatte\s+j[ée]\s+p[ée]\s+t[ée]\b", re.IGNORECASE), "ChatGPT"),
    (re.compile(r"\bdok[èe]re\b", re.IGNORECASE), "Docker"),
    (re.compile(r"\bclaoude\b", re.IGNORECASE), "Cloud"),
    (re.compile(r"\btok[èe]nes\b", re.IGNORECASE), "tokens"),
    (re.compile(r"\btok[èe]ne\b", re.IGNORECASE), "token"),
    (re.compile(r"\bb[èe]ntchemarks\b", re.IGNORECASE), "benchmarks"),
    (re.compile(r"\bb[èe]ntchemark\b", re.IGNORECASE), "benchmark"),
    (re.compile(r"\bp(?:[ôo]le|oule)[- ]?request\b", re.IGNORECASE), "Pull Request"),
    (re.compile(r"\bfichingue\b", re.IGNORECASE), "phishing"),
    (re.compile(r"\branne[- ]?somme[- ]?ou[èe]re\b", re.IGNORECASE), "ransomware"),
    (re.compile(r"\bfr[ée]me[- ]?oueurke\b", re.IGNORECASE), "framework"),
    (re.compile(r"\bpronptes\b", re.IGNORECASE), "prompts"),
    (re.compile(r"\bpronpte\b", re.IGNORECASE), "prompt"),
    (re.compile(r"\bsue[- ]?b[ée]nte\b", re.IGNORECASE), "SWE-bench"),
    (re.compile(r"\bactu\s+t[èe]k\b", re.IGNORECASE), "Actu Tech"),
    (re.compile(r"\bfotop[ée]a\b", re.IGNORECASE), "Photopea"),
    (re.compile(r"\bbl[èe]ndeur\b", re.IGNORECASE), "Blender"),
    (re.compile(r"\bdavinntchi\b", re.IGNORECASE), "DaVinci"),
]


def _clean_text(text: str) -> str:
    out = text
    for pattern, repl in _PHONETIC_FIXES:
        out = pattern.sub(
            lambda m, r=repl: r.upper() if m.group(0).isupper() else r,
            out,
        )
    return out


def _sanitize_payload_spelling(obj: Any) -> Any:
    if isinstance(obj, str):
        return _clean_text(obj)
    if isinstance(obj, list):
        return [_sanitize_payload_spelling(x) for x in obj]
    if isinstance(obj, dict):
        cleaned = {k: _sanitize_payload_spelling(v) for k, v in obj.items()}
        if "scenes" in cleaned and isinstance(cleaned["scenes"], list):
            for sc in cleaned["scenes"]:
                if not isinstance(sc, dict):
                    continue
                disp = str(sc.get("display") or "").strip()
                tts = str(sc.get("tts") or "").strip()
                if tts and (
                    (len(disp.split()) < 6 and len(tts.split()) >= 8)
                    or (len(disp) < 0.55 * len(tts) and disp.isupper())
                ):
                    sc["display"] = tts
                elif disp:
                    sc["tts"] = disp.replace("{", "").replace("}", "").replace("[", "").replace("]", "")
                if cleaned.get("mode") == "concept" and sc.get("type") != "outro":
                    tl = sc.get("title_lines")
                    if isinstance(tl, list):
                        for row in tl:
                            if isinstance(row, list):
                                for seg in row:
                                    if isinstance(seg, list) and len(seg) >= 2 and str(seg[1]).lower() == "white":
                                        seg[1] = "ink"
        return cleaned
    return obj


def _build_vision_asset_parts(
    user_screenshots: list[dict[str, Any]],
    user_icons: list[dict[str, Any]],
) -> list[Any]:
    """Convert user-uploaded screenshots and icons into compact multimodal JPEG parts for Gemini Vision."""
    import io
    from PIL import Image

    parts: list[Any] = []
    combined: list[tuple[str, dict[str, Any], int]] = [
        ("CAPTURE", item, 640) for item in user_screenshots
    ] + [
        ("ICÔNE", item, 256) for item in user_icons
    ]
    for kind_lbl, item, max_side in combined[:16]:
        path_str = str(item.get("path") or "").strip()
        if not path_str or not pathlib.Path(path_str).is_file():
            continue
        try:
            with Image.open(path_str) as im:
                rgb = im.convert("RGB")
                rgb.thumbnail((max_side, max_side))
                buf = io.BytesIO()
                rgb.save(buf, format="JPEG", quality=82)
                img_bytes = buf.getvalue()
            idx = item.get("index", 1)
            cap = str(item.get("caption") or item.get("filename") or "").strip()
            lbl = f"{kind_lbl} #{idx}" + (f" ({cap})" if cap else "")
            parts.append(lbl)
            parts.append(types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"))
        except Exception as exc:
            print(f"[storyboard_gen] Vision asset skipped ({path_str}): {exc}", flush=True)
    return parts


def _build_feedback_image_parts(feedback_images: list[dict[str, Any]]) -> list[Any]:
    """Convert user-submitted error/annotation screenshots into higher-detail JPEG parts for revision Vision."""
    import io
    from PIL import Image

    parts: list[Any] = []
    for idx_pos, item in enumerate(feedback_images[:8], 1):
        path_str = str(item.get("path") or "").strip()
        if not path_str or not pathlib.Path(path_str).is_file():
            continue
        try:
            with Image.open(path_str) as im:
                rgb = im.convert("RGB")
                rgb.thumbnail((960, 960))
                buf = io.BytesIO()
                rgb.save(buf, format="JPEG", quality=86)
                img_bytes = buf.getvalue()
            idx = item.get("index", idx_pos)
            cap = str(item.get("caption") or item.get("filename") or "").strip()
            lbl = f"CAPTURE D'ERREUR / RETOUR UTILISATEUR #{idx}" + (f" ({cap})" if cap else "")
            parts.append(lbl)
            parts.append(types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"))
        except Exception as exc:
            print(f"[storyboard_gen] Feedback image skipped ({path_str}): {exc}", flush=True)
    return parts


def _build_pdf_parts(user_pdfs: list[dict[str, Any]]) -> list[Any]:
    """Attach uploaded script PDF documents directly as multimodal PDF parts for Gemini."""
    parts: list[Any] = []
    for item in user_pdfs[:4]:
        path_str = str(item.get("path") or "").strip()
        p = pathlib.Path(path_str) if path_str else None
        if not p or not p.is_file():
            continue
        if p.stat().st_size > 15 * 1024 * 1024:
            print(f"[storyboard_gen] PDF skipped (>15 MB): {p.name}", flush=True)
            continue
        idx = item.get("index", 1)
        fname = str(item.get("filename") or p.name).strip()
        parts.append(f"DOCUMENT PDF SCRIPT #{idx} ({fname}) :")
        parts.append(types.Part.from_bytes(data=p.read_bytes(), mime_type="application/pdf"))
    return parts


def _generate_json_with_retry(
    client: genai.Client,
    prompt: str,
    video_id: str,
    mode: VideoMode,
    topic_hint: str,
    brand: dict[str, Any],
    enforce_brand_outro: bool = True,
    aspect_ratio: Literal["9:16", "16:9"] = "9:16",
    context_assets: dict[str, Any] | None = None,
    media_parts: list[Any] | None = None,
) -> VideoStoryboard:
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    last_error = ""
    current_prompt = prompt

    for attempt in range(2):
        contents: Any = [current_prompt, *media_parts] if media_parts else current_prompt
        resp = _call_gemini_with_retry(
            client=client,
            contents=contents,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.35 if attempt == 0 else 0.15,
            ),
        )
        raw = resp.text or "{}"
        try:
            payload = _extract_json(raw)
            payload.setdefault("mode", mode)
            payload = _sanitize_payload_spelling(payload)
            payload.setdefault("video_id", video_id)
            payload.setdefault("aspect_ratio", aspect_ratio)
            if context_assets:
                payload["context_assets"] = context_assets
            payload.setdefault("topic", topic_hint or payload.get("social", {}).get("title", "Tech"))
            payload.setdefault("version", 1)
            payload.setdefault("created_at", now_iso)
            sb = VideoStoryboard.model_validate(payload)
            if enforce_brand_outro and mode in ("news", "concept", "pop"):
                sb.scenes[-1] = build_outro_scene(sb.scenes[-1].id, brand, mode=mode)
            return sb
        except (json.JSONDecodeError, ValidationError, ValueError) as exc:
            last_error = str(exc)
            current_prompt = (
                f"{prompt}\n\nCORRECTION REQUISE : ta réponse JSON précédente était invalide :\n{last_error}\n"
                f"Réponds UNIQUEMENT avec un objet JSON valide respectant strictement le schéma."
            )

    raise RuntimeError(f"Échec génération storyboard valide après 2 tentatives : {last_error}")


def generate_storyboard(
    mode: VideoMode,
    brand: dict[str, Any],
    topics_cfg: dict[str, Any],
    history: dict[str, Any],
    topic_override: str | None = None,
    context_assets: dict[str, Any] | None = None,
) -> tuple[VideoStoryboard, str | None]:
    """Generate a complete, validated storyboard for any of the 8 supported video modes."""
    ctx = dict(context_assets or {})
    if mode == "montage":
        rush_str = str(ctx.get("rush_local_path") or "").strip()
        if not rush_str or not pathlib.Path(rush_str).is_file():
            raise ValueError("Le format 'montage' nécessite une vidéo brute (rush_file_id ou rush_url).")
        from automation.pipeline_montage import analyze_rush_with_gemini

        return analyze_rush_with_gemini(pathlib.Path(rush_str), topic_override or "", brand, context_assets=ctx), None

    client = _get_client()
    now = dt.datetime.now(dt.timezone.utc)
    video_id = now.strftime("%Y%m%d-%H%M%S") + f"-{mode[:3]}"

    user_script = str(ctx.get("user_script") or "").strip()
    user_pdfs: list[dict[str, Any]] = list(ctx.get("user_pdfs") or [])
    if user_pdfs and re.fullmatch(r"\[.*(?:pdf|document|extrait|script|fichier).*\]", user_script, re.IGNORECASE):
        user_script = ""
        ctx["user_script"] = ""
    has_user_script = bool(user_script or user_pdfs)
    creative_notes = str(ctx.get("creative_notes") or "").strip()
    user_screenshots: list[dict[str, Any]] = list(ctx.get("user_screenshots") or [])
    user_icons: list[dict[str, Any]] = list(ctx.get("user_icons") or [])
    reference_spec = ctx.get("reference_spec") if isinstance(ctx.get("reference_spec"), dict) else None

    selected_topic, topic_id = pick_topic(mode, topics_cfg, history, topic_override)
    recent = _recent_topics_summary(history)
    aspect_ratio: Literal["9:16", "16:9"] = (
        "16:9" if (ctx.get("aspect_ratio") == "16:9" or (mode == "saas" and ctx.get("aspect_ratio") != "9:16")) else "9:16"
    )
    enforce_outro = (mode in ("news", "concept", "pop")) and not has_user_script

    sources: list[str] = []
    if mode == "news":
        if has_user_script:
            topic_label = (
                selected_topic
                or (user_script.splitlines()[0][:120] if user_script else "")
                or (pathlib.Path(str(user_pdfs[0].get("filename") or "")).stem if user_pdfs else "")
                or "Sujet utilisateur"
            )
            context_block = (
                "MODE : DOCUMENTAIRE CINÉMATIQUE (`news`) ADAPTÉ AU SCRIPT UTILISATEUR\n"
                f"Sujet : « {topic_label} ».\n"
                "CONSIGNES POUR `news` AVEC SCRIPT UTILISATEUR :\n"
                "- Respecte le ton du script (tutoiement ou vouvoiement tel qu'écrit) et n'injecte AUCUNE actualité externe.\n"
                "- Sur chaque scène visuelle sans capture utilisateur dédiée, fournis `image_prompt` en ANGLAIS adapté au script (si une capture CAPTURE #i correspond, renseigne `screenshot_index`).\n"
                "- Sur `hook` et `callout`, ajoute `emphasis_word` (1 mot fort en français) ; sur `limitation`/`checklist`, ajoute `stamp_text`."
            )
        else:
            rss_direct = [] if selected_topic else _fetch_rss_headlines(limit=12)
            if not selected_topic and len(rss_direct) >= 3:
                excluded = "\n".join(recent) if recent else "Aucun sujet précédent."
                rss_lines = [
                    f"{idx}. [{it['source']}] {it['title']} — {it['summary']} ({it['url']})"
                    for idx, it in enumerate(rss_direct, 1)
                ]
                sources = [it["url"] for it in rss_direct[:5]]
                brief = (
                    "ACTUALITÉS RÉELLES DU JOUR (FLUX RSS VÉRIFIÉS) :\n"
                    + "\n".join(rss_lines)
                    + f"\n\nChoisis UNE actualité tech ou cybersécurité majeure parmi ces titres (INTERDIT de choisir un sujet déjà traité :\n{excluded})\n"
                    + "Utilise uniquement les URLs correspondantes dans `social.sources` et NE PARLE JAMAIS de notre propre pipeline vidéo."
                )
                print(f"[storyboard_gen] Fast-path RSS news ({len(rss_direct)} articles, 1 Gemini call)", flush=True)
            else:
                brief, sources = _research_latest_news(client, recent, selected_topic or None)
                time.sleep(1)
            context_block = (
                f"MODE : VEILLE ACTUALITÉ TECH / IA / CYBERSÉCURITÉ (STYLE DOCUMENTAIRE CINÉMATIQUE)\n"
                f"Dossier factuel vérifié :\n{brief}\n\n"
                "N'invente aucun chiffre qui ne figure pas dans le dossier ci-dessus.\n"
                "CONSIGNES SPÉCIFIQUES AU FORMAT DOCUMENTAIRE (`news`) :\n"
                "- Adopte le VOUVOIEMENT (`vous`, `votre`, `vos`) de façon cohérente dans toute la vidéo (y compris l'outro).\n"
                "- Écris toute la narration comme UN SEUL RÉCIT ORAL FLUIDE ET RYTHMÉ (phrases courtes et percutantes de 8 à 16 mots).\n"
                "- Raconte une histoire captivante (7 à 9 scènes, ~140 à 175 mots) avec `image_prompt` en ANGLAIS sur chaque scène visuelle.\n"
                "- Sur `hook` et `callout`, ajoute `emphasis_word` (1 seul mot fort porteur de sens en français).\n"
                "- Sur `limitation` ou `checklist`, ajoute `stamp_text` ('CRITIQUE', 'COMPROMIS', 'EXPLOITÉ' ou 'PATCHÉ')."
            )
            topic_label = selected_topic or "Actualité IA & Tech du jour"
    elif mode == "chibi":
        topic_label = (
            selected_topic
            or (user_script.splitlines()[0][:120] if user_script else "")
            or (pathlib.Path(str(user_pdfs[0].get("filename") or "")).stem if user_pdfs else "")
            or "Outil open source indispensable pour gagner du temps avec l'IA"
        )
        chibi_scene_rule = (
            "- Durée & Structure (6 à 12 SCÈNES `s01..sNN`) : commence par `hook`, termine par `outro`, et suis fidèlement le déroulé du script/PDF en choisissant les types exacts parmi `cards4`, `limitation`, `window`, `checklist`, `callout`, `big_stat`, `terminal`, `grid`.\n"
            "- Si une scène mentionne deux logiciels de suite (ex: Photopea + Inkscape, ou DaVinci + Blender), utilise `type: \"window\"` avec `"
            '"panels": [{...}, {...}]` pour montrer les DEUX outils dans la fenêtre macOS avec leurs vraies captures et icônes !\n'
            "- S'il y a 4 outils/éléments, mets les 4 dans `cards4.data.items` (grille 2×2). Ne force JAMAIS `targets: [\"Claude\", \"ChatGPT\"]` ni `metric_label` s'ils ne sont pas dans le sujet !\n"
            "- Si le PDF donne des noms de prononciation phonétique (ex: `Fotopéa`), utilise TOUJOURS l'orthographe normale (`Photopea`, `DaVinci`, `Blender`) dans `display` et `tts`."
            if has_user_script
            else "- Structure recommandée (`s01..s08`) : `s01` `hook` (avec `hook_question`, `badge_text`, `left_title`, `right_title`, `right_lines` ou `right_icon_indices`, `old_value`, `new_value`, `counter_label`), `s02` `cards4`, `s03` `limitation`, `s04` `window`, `s05` `checklist`, `s06` `callout` ou `big_stat`, `s07` `grid` ou `terminal`, `s08` `outro` (`cta_keyword`, `dm1`, `dm2`)."
        )
        context_block = (
            f"MODE : TUTO / EXPLICATIF STYLE @GREGOIRE.LA (BLUEPRINT + AVATAR CHIBI + PILULES INDIGO)\n"
            f"Sujet / Outil demandé : « {topic_label} ».\n"
            "CONSIGNES DU FORMAT `chibi` :\n"
            "- Tutoiement dynamique, phrases orales rapides et concrètes (8 à 24 mots par scène).\n"
            "- DANS `display`, encadre 1 à 2 mots ou expressions clés par scène avec des accolades `{...}` (ex: `{gratuit}`, `{open source}`, `{0 €}`, `{ADOBE}`) pour faire popper les badges indigo !\n"
            f"{chibi_scene_rule}\n"
            "- Respecte STRICTEMENT les champs `data` du catalogue `chibi` ci-dessous et n'invente JAMAIS aucune donnée hors-sujet (ni Claude/ChatGPT, ni PDF, ni 84 000/80 000, ni `DOC`).\n"
            "- Varie les poses Chibi dans `data.chibi_pose` (`present`, `stop`, `magnifier`, `shock`, `wink`, `point`) et définis `s01.data.rail_labels` (3 labels courts) + `data.rail_step` (0..3)."
        )
    elif mode == "story3d":
        topic_label = (
            selected_topic
            or (user_script.splitlines()[0][:120] if user_script else "")
            or (pathlib.Path(str(user_pdfs[0].get("filename") or "")).stem if user_pdfs else "")
            or "Que se passe-t-il si tu débranches Internet pendant 24 heures ?"
        )
        context_block = (
            f"MODE : HISTOIRE 3D CUTAWAY STYLE ZACK D FILMS ('QUE SE PASSE-T-IL SI...')\n"
            f"Histoire / Phénomène demandé : « {topic_label} ».\n"
            "CONSIGNES POUR `story3d` (7 à 10 scènes `shot`, dernière scène `outro`) :\n"
            "- Ton calme, factuel, hypnotique et progressif (phrases directes de 10 à 18 mots).\n"
            "- Sur CHAQUE scène (`s01..sNN`), renseigne `data.visual_prompt` en ANGLAIS décrivant précisément une scène 3D cutaway style Pixar/Blender (sans texte dans l'image) ; si une capture CAPTURE #i est pertinente sur une scène, renseigne aussi `data.screenshot_index`.\n"
            "- Utilise `type: \"shot\"` sur les scènes 1 à N-1 et `type: \"outro\"` sur la dernière scène avec le twist final ou CTA."
        )
    elif mode == "pop":
        topic_label = (
            selected_topic
            or (user_script.splitlines()[0][:120] if user_script else "")
            or (pathlib.Path(str(user_pdfs[0].get("filename") or "")).stem if user_pdfs else "")
            or "Comment fonctionnent les Agents IA en 4 étapes simples"
        )
        context_block = (
            f"MODE : EXPLICATIF POP NÉO-BRUTALISTE + MASCOTTE (COULEURS VIVES, GROS CONTOURS NOIRS)\n"
            f"Sujet à vulgariser : « {topic_label} ».\n"
            "CONSIGNES POUR `pop` (6 à 10 scènes : `hook`, puis `cards4`/`levels`/`checklist`/`window`/`big_stat`/`versus`/`limitation`/`callout`, fini par `outro`) :\n"
            "- Tutoiement fun et punchy. Renseigne `mascot_expr` ('wink'|'happy'|'smug'|'worry') sur `hook` et `callout`.\n"
            "- Utilise `window` (ou `screenshot_index`) pour les captures fournies, `user_icon_index`/`icon_index` pour les icônes fournies, et `cta_keyword` en `outro` si le script demande de commenter un mot-clé."
        )
    elif mode == "docu":
        topic_label = (
            selected_topic
            or (user_script.splitlines()[0][:120] if user_script else "")
            or (pathlib.Path(str(user_pdfs[0].get("filename") or "")).stem if user_pdfs else "")
            or "Comment une petite équipe a bâti une infrastructure mondiale en 5 ans"
        )
        docu_struct = (
            "- Garde la structure de ton script/PDF avec les codes Documentaire (tu peux intégrer `window` pour les captures, `cards4`/`checklist`/`limitation`/`big_stat`, et en option `chapters` ou `rewind` si le script s'y prête ; termine sur `outro` avec `poster_title` ou `cta_keyword`).\n"
            "- Respecte le ton (tu/vous) choisi par l'utilisateur."
            if has_user_script
            else "- Vouvoiement journalistique sérieux et rythmé.\n- Inclus obligatoirement une scène `type: \"chapters\"` (4 items 1/4→4/4), une scène `type: \"rewind\"` (`data.from_year`, `data.to_year`), `big_stat`, `cards4`, et termine sur `type: \"outro\"` (`data.poster_title: \"DOCUMENTAIRE\"`)."
        )
        context_block = (
            f"MODE : DOCUMENTAIRE ÉDITORIAL INSTITUTIONNEL (NOIR / ROUGE / CRÈME / JAUNE / VERT FORÊT)\n"
            f"Sujet documentaire : « {topic_label} ».\n"
            "CONSIGNES POUR `docu` (6 à 10 scènes) :\n"
            f"{docu_struct}\n"
            "- DANS `display`, encadre 1 à 2 mots-clés forts par scène entre crochets `[...]` pour les surligner en boîte jaune dans les sous-titres !\n"
            "- Ajoute `data.image_prompt` en anglais sur les scènes illustrées sans capture fournie."
        )
    elif mode == "saas":
        topic_label = (
            selected_topic
            or (user_script.splitlines()[0][:120] if user_script else "")
            or (pathlib.Path(str(user_pdfs[0].get("filename") or "")).stem if user_pdfs else "")
            or "Automatisez vos rapports clients en 1 clic grâce à votre assistant IA"
        )
        saas_req = (
            "- Démarre par `hook` et termine par `outro` (`data.cta`), et choisis librement `window` (avec `screenshot_index`/`panels`), `cards4` (2 à 4 cartes avec `user_icon_index`), `checklist`, `limitation`, `big_stat`, ou `toggle` selon les scènes du script."
            if has_user_script
            else "- Démarre par `type: \"hook\"`, inclus obligatoirement une scène `type: \"toggle\"` (`data.off_label`, `data.on_label`), des scènes `cards4` / `big_stat`, et termine sur `type: \"outro\"` avec `data.cta`."
        )
        context_block = (
            f"MODE : MOTION DESIGN PRODUIT / SAAS STYLE APPLE & LINEAR (DARK GLASS + COBALT + DAYLIGHT)\n"
            f"Produit / Service à présenter : « {topic_label} ».\n"
            "CONSIGNES POUR `saas` (6 à 10 scènes) :\n"
            f"{saas_req}"
        )
    else:
        if not selected_topic and not has_user_script:
            excluded = "\n".join(recent)
            selected_topic = (
                "Un concept technique fondamental (IA, Cybersécurité, Cloud, DevOps ou Architecture Web) "
                f"non encore traité dans cette liste :\n{excluded}"
            )
        topic_label = (
            selected_topic
            or (user_script.splitlines()[0][:120] if user_script else "")
            or (pathlib.Path(str(user_pdfs[0].get("filename") or "")).stem if user_pdfs else "")
            or "Concept technique"
        )
        concept_struct = (
            "- Adapte la progression `data.chapter` (« 1 ... », « 2 ... », « 3 ... ») directement aux étapes du script fourni.\n"
            "- Utilise `window` (`screenshot_index` + `icon_index`) dès qu'une capture utilisateur est pertinente, et `user_icon_index` dans `cards4`/`levels` pour ses vraies icônes."
            if has_user_script
            else "- Adopte le TUTOIEMENT (`tu`, `ton`, `tes`) et structure en 3 chapitres (`1 C'est quoi ?`, `2 Comment ça marche`, `3 En pratique`) dans `data.chapter`.\n- Sur `cards4`/`levels`, indique un vrai slug d'icône Lucide sur chaque item."
        )
        context_block = (
            f"MODE : EXPLICATION D'UN CONCEPT CLÉ INFORMATIQUE / IA / CYBER (STYLE APPLE UI / ÉDITORIAL)\n"
            f"Sujet à expliquer : « {topic_label} ».\n"
            "CONSIGNES SPÉCIFIQUES AU FORMAT EXPLICATIF (`concept`) :\n"
            f"{concept_struct}\n"
            "- INTERDIT d'utiliser la couleur `'white'` dans `title_lines`."
        )

    extra_directives: list[str] = []
    if has_user_script:
        pdf_names = ", ".join(str(d.get("filename") or "script.pdf") for d in user_pdfs)
        script_intro = f"SCRIPT FOURNI PAR L'UTILISATEUR :\n«««\n{user_script}\n»»»\n" if user_script else ""
        pdf_intro = f"DOCUMENT(S) PDF SCRIPT CI-JOINT(S) ({pdf_names}) : lis intégralement le document PDF joint.\n" if user_pdfs else ""
        extra_directives.append(
            "SOURCE SCRIPT UTILISATEUR (MODE FIDÈLE + SAVOIR-FAIRE CRÉATIF — NE SOIS PAS CARRÉ) :\n"
            f"{pdf_intro}{script_intro}"
            "RÈGLES CRÉATIVES ESSENTIELLES SUR CE SCRIPT :\n"
            "1. RESPECT FIDÈLE : garde le fil logique, les idées, les faits, les noms d'outils et les phrases marquantes de ce script sans le trahir ni changer le sujet.\n"
            "2. NE SOIS PAS RIGIDE / CARRÉ : ne te contente pas de découper platement le texte ! Injecte TOUT le savoir-faire du format "
            f"`{mode}` : transforme les chiffres en `big_stat`/compteurs, les étapes/outils en `cards4`/terminaux, les comparaisons en `versus`/`limitation`, "
            "les interfaces en `window`, et ajoute de courtes transitions orales fluides si une phrase en a besoin.\n"
            "3. INTERDICTION D'HALLUCINATION : n'invente JAMAIS de marques, chiffres, années ou exemples issus d'un autre sujet ou d'un ancien modèle s'ils ne figurent pas dans ce script/PDF.\n"
            "4. Pense visuel & animations : chaque scène doit déclencher de vraies micro-animations adaptées à ce qui est dit."
        )
    if creative_notes:
        extra_directives.append(f"NOTES ET ENVIES CRÉATIVES DE L'UTILISATEUR :\n« {creative_notes} »")
    if user_screenshots or user_icons:
        ss_desc = "\n".join(
            f"- CAPTURE #{s['index']} ({s.get('filename', '')}) : {s.get('caption') or 'capture écran fournie ci-jointe'}"
            for s in user_screenshots
        ) or "Aucune capture."
        ic_desc = "\n".join(
            f"- ICÔNE #{ic['index']} ({ic.get('filename', '')}) : {ic.get('caption') or 'icône/logo fourni ci-joint'}"
            for ic in user_icons
        ) or "Aucune icône."
        extra_directives.append(
            "MÉDIAS RÉELS ENVOYÉS PAR L'UTILISATEUR (TU LES VOIS TOUS EN IMAGES CI-JOINTES) :\n"
            f"Captures d'écran disponibles :\n{ss_desc}\n"
            f"Icônes / logos disponibles :\n{ic_desc}\n"
            "UTILISATION OBLIGATOIRE ET PRÉCISE : inspecte visuellement CHAQUE image ci-jointe !\n"
            "- Utilise les numéros `CAPTURE #1..N` dans `data.screenshot_index` (ou `panels[i].screenshot_index`) sur la scène du logiciel exact montré par la capture.\n"
            "- Utilise les numéros `ICÔNE #1..M` dans `icon_index`, `user_icon_index`, `left_icon_index`, `right_icon_indices`, `flow_icons`, ou `panels[i].icon_index` selon l'outil correspondant !"
        )
    if reference_spec:
        extra_directives.append(
            "MODÈLE VIDÉO ANALYSÉ À REPRODUIRE (FICHE STYLE) :\n"
            f"- Résumé style : {reference_spec.get('style_summary_fr', '')}\n"
            f"- Rythme / Pacing : {reference_spec.get('pacing', '')}\n"
            f"- Playbook visuel : {reference_spec.get('visual_playbook', '')}"
        )

    directives_block = ("\n\n" + "\n\n".join(extra_directives)) if extra_directives else ""
    media_parts = _build_vision_asset_parts(user_screenshots, user_icons) + _build_pdf_parts(user_pdfs)

    scene_guide = CHIBI_SCENE_CATALOG_GUIDE if mode == "chibi" else SCENE_CATALOG_GUIDE

    prompt = f"""Tu es le scénariste et directeur artistique de la chaîne « {brand['brand_name']} ».
Crée un storyboard JSON complet pour une vidéo courte en français ({aspect_ratio}).

{context_block}{directives_block}

{PHONETIC_GUIDE}

{scene_guide}

FORMAT JSON EXACT ATTENDU :
{{
  "video_id": "{video_id}",
  "mode": "{mode}",
  "aspect_ratio": "{aspect_ratio}",
  "topic": "Sujet court en 4 à 10 mots",
  "version": 1,
  "created_at": "{now.isoformat()}",
  "social": {{
    "title": "Titre accrocheur <= 80 caractères (inclure #Shorts à la fin)",
    "caption": "Description engageante en français (2-3 phrases + question pour commentaires)",
    "hashtags": ["#IA", "#Tech", "#Astuce", "#Shorts"],
    "sources": {json.dumps(sources, ensure_ascii=False)}
  }},
  "scenes": [
    {{
      "id": "s01",
      "type": "hook",
      "tts": "...",
      "display": "...",
      "kicker": "...",
      "title_lines": [[["MOT 1", "ink"]], [["FORT", "red"]]],
      "data": {{ ... }}
    }}
  ]
}}

RÈGLES DE QUALITÉ FINALES :
- Respecte STRICTEMENT le mode `{mode}` et les types de scènes demandés ci-dessus.
- Aucun texte tronqué : garde les titres et labels courts et percutants.
"""

    sb = _generate_json_with_retry(
        client=client,
        prompt=prompt,
        video_id=video_id,
        mode=mode,
        topic_hint=topic_label[:200],
        brand=brand,
        enforce_brand_outro=enforce_outro,
        aspect_ratio=aspect_ratio,
        context_assets=ctx,
        media_parts=media_parts or None,
    )
    if sources and not sb.social.sources:
        sb.social.sources = sources
    return sb, topic_id


def transcribe_telegram_voice(audio_path: pathlib.Path) -> str:
    """Transcribe a French Telegram voice note (.ogg/.oga) using Gemini multimodal."""
    client = _get_client()
    audio_bytes = audio_path.read_bytes()
    ext = audio_path.suffix.lower()
    mime = "audio/ogg" if ext in (".ogg", ".oga") else "audio/mpeg"

    resp = _call_gemini_with_retry(
        client=client,
        contents=[
            types.Part.from_bytes(data=audio_bytes, mime_type=mime),
            (
                "Transcris fidèlement cette note vocale en français. Il s'agit d'instructions de montage "
                "ou de correction sur une vidéo tech/IA/cybersécurité. Retourne uniquement la transcription brute, sans commentaire."
            ),
        ],
        config=types.GenerateContentConfig(temperature=0.0),
    )
    transcript = (resp.text or "").strip()
    if not transcript:
        raise RuntimeError("Impossible de transcrire la note vocale Telegram.")
    return transcript


_MODE_REVISION_RULES: dict[str, str] = {
    "chibi": (
        "- Format `chibi` (@gregoire.la) : garde les accolades `{mot}` dans `display` pour les pilules indigo, "
        "`data.chibi_pose`, `s01.data.rail_labels` / `data.rail_step`, `window.panels` et `outro.cta_keyword`."
    ),
    "news": (
        "- Format `news` (documentaire cinématique) : conserve le même ton (`vous` ou celui du script), "
        "`image_prompt` en anglais sur les scènes sans `screenshot_index`, `emphasis_word` (`hook`/`callout`) "
        "et `stamp_text` (`limitation`/`checklist`)."
    ),
    "concept": (
        "- Format `concept` (Apple UI / édito) : garde `data.chapter` (« 1 ... », « 2 ... », « 3 ... »), "
        "n'utilise JAMAIS la couleur `'white'` dans `title_lines`, préserve `window` / `user_icon_index`, "
        "et si plusieurs marques/outils sont cités sur `hook` (ex. ChatGPT et Claude), renseigne `data.brand_logos` (ex: `[\"openai\", \"anthropic\"]`)."
    ),
    "pop": (
        "- Format `pop` (néo-brutaliste + mascotte) : conserve le tutoiement dynamique, `mascot_expr` sur `hook`/`callout`, "
        "`window`/`screenshot_index` et `user_icon_index` / `icon_index`."
    ),
    "docu": (
        "- Format `docu` (documentaire institutionnel) : garde les crochets `[mot]` dans `display` (surlignage jaune), "
        "`image_prompt` en anglais sur les scènes illustrées sans capture, `chapters` / `rewind` si présents et `poster_title` sur `outro`."
    ),
    "saas": (
        "- Format `saas` (Motion Design SaaS) : préserve `aspect_ratio`, les scènes `toggle` (`off_label`/`on_label`), "
        "`window` / `cards4` / `big_stat` et `data.cta` sur `outro`."
    ),
    "story3d": (
        "- Format `story3d` (3D Cutaway Zack D Films) : garde `type: \"shot\"` sur les scènes 1..N-1 et `type: \"outro\"` à la fin, "
        "avec un `data.visual_prompt` détaillé en ANGLAIS (style Pixar/Blender sans texte dans l'image) et `data.screenshot_index` optionnel. "
        "Ne transforme JAMAIS ces plans en `cards4` ou `versus`."
    ),
    "montage": (
        "- Format `montage` (cut de rush utilisateur) : garde TOUTES les scènes avec `type: \"shot\"` (JAMAIS `outro` ni `cards4`), "
        "des timecodes valides `data.start`, `data.end`, `data.zoom` (0 <= start < end, extraits du rush), et mets à jour `s01.kicker` si le titre accroche change."
    ),
}


def revise_storyboard(
    storyboard: VideoStoryboard,
    feedback_text: str,
    brand: dict[str, Any],
    voice_audio_path: pathlib.Path | None = None,
    voice_audio_paths: list[pathlib.Path] | None = None,
    pre_transcribed_voices: list[str] | None = None,
    feedback_images: list[dict[str, Any]] | None = None,
    qa_mode: bool = False,
) -> tuple[VideoStoryboard, str]:
    """Apply user feedback (text, voice notes, and/or error screenshots) or QA instructions to a storyboard."""
    client = _get_client()

    effective_feedback = (feedback_text or "").strip()
    all_voice_paths: list[pathlib.Path] = []
    seen_voice_keys: set[str] = set()
    for candidate in list(voice_audio_paths or []) + ([voice_audio_path] if voice_audio_path else []):
        if candidate and candidate.exists():
            key = str(candidate.resolve())
            if key not in seen_voice_keys:
                seen_voice_keys.add(key)
                all_voice_paths.append(candidate)

    clean_pre = [str(t).strip() for t in (pre_transcribed_voices or []) if str(t).strip()]
    voice_notes: list[str] = []
    if clean_pre:
        for idx, transcribed in enumerate(clean_pre, 1):
            prefix = f"[Note vocale #{idx}] :" if len(clean_pre) > 1 or len(all_voice_paths) > 1 else "[Note vocale] :"
            voice_notes.append(f"{prefix} {transcribed}")
        # Transcribe any extra audio files beyond Worker-verified transcripts
        for idx in range(len(clean_pre), len(all_voice_paths)):
            transcribed = transcribe_telegram_voice(all_voice_paths[idx])
            if transcribed:
                voice_notes.append(f"[Note vocale #{idx + 1}] : {transcribed}")
    else:
        for idx, vp in enumerate(all_voice_paths, 1):
            transcribed = transcribe_telegram_voice(vp)
            if transcribed:
                prefix = f"[Note vocale #{idx}] :" if len(all_voice_paths) > 1 else "[Note vocale] :"
                voice_notes.append(f"{prefix} {transcribed}")

    if voice_notes:
        joined_voices = "\n".join(voice_notes)
        effective_feedback = (
            f"{effective_feedback}\n{joined_voices}".strip()
            if effective_feedback
            else joined_voices
        )

    feedback_img_parts = _build_feedback_image_parts(list(feedback_images or []))
    if not effective_feedback and feedback_img_parts:
        n_fb_imgs = len(feedback_img_parts) // 2
        effective_feedback = (
            f"Correction visuelle demandée à partir de {n_fb_imgs} capture(s) d'écran de scènes défectueuses."
        )

    if not effective_feedback and not feedback_img_parts:
        raise ValueError("Aucun retour texte, vocal ou capture d'écran fourni pour modifier la vidéo.")

    touches_outro = any(k in effective_feedback.lower() for k in ("outro", "fin", "abonner", "marque"))
    target_version = storyboard.version if qa_mode else storyboard.version + 1
    role_intro = (
        "Une inspection qualité automatique a détecté des défauts visuels précis sur le rendu :"
        if qa_mode
        else f"L'utilisateur a regardé la v{storyboard.version} de la vidéo sur Telegram et demande ces modifications précises :"
    )

    if storyboard.mode == "chibi":
        scene_guide = CHIBI_SCENE_CATALOG_GUIDE
    elif storyboard.mode in ("story3d", "montage"):
        scene_guide = ""
    else:
        scene_guide = SCENE_CATALOG_GUIDE
    mode_rule = _MODE_REVISION_RULES.get(storyboard.mode, "")
    ctx_assets = storyboard.context_assets or {}
    has_user_script = bool(str(ctx_assets.get("user_script") or "").strip() or ctx_assets.get("user_pdfs"))
    revise_media_parts = (
        _build_vision_asset_parts(
            list(ctx_assets.get("user_screenshots") or []),
            list(ctx_assets.get("user_icons") or []),
        )
        + _build_pdf_parts(list(ctx_assets.get("user_pdfs") or []))
    )

    fb_images_note = ""
    if feedback_img_parts:
        n_fb_imgs = len(feedback_img_parts) // 2
        fb_images_note = (
            f"\nCAPTURES D'ERREUR / RETOUR UTILISATEUR JOINTES ({n_fb_imgs}) :\n"
            "- Observe attentivement chaque image `CAPTURE D'ERREUR / RETOUR UTILISATEUR #i` "
            "(texte affiché à l'écran, badge, tableau, terminal, flèches, cercles rouges ou annotations) "
            "et retrouve la ou les scènes exactes (`s01`, `s02`, ...) dans le STORYBOARD ACTUEL ci-dessous qui correspondent à ce visuel.\n"
            "- Corrige directement ces scènes ciblées (`visual_type`, `title`, `subtitle`, `display`, `tts`, "
            "`badge`, `ui_card`, `terminal_lines`, `flow_steps`, `stat_value`, `screenshot_index`, `icon_index`, `asset_query`, `visual_prompt`, etc.).\n"
            "- ATTENTION : ne mets JAMAIS une `CAPTURE D'ERREUR / RETOUR UTILISATEUR #i` dans `screenshot_index` ou `icon_index` du storyboard ; "
            "seules les pièces originales `CAPTURE #k` / `ICÔNE #k` (si présentes) servent à afficher des médias dans la vidéo.\n"
        )

    all_media_parts = feedback_img_parts + revise_media_parts
    outro_rule = (
        "Garde TOUTES les scènes en `type: \"shot\"` numérotées séquentiellement (`s01`, `s02`, ...)."
        if storyboard.mode == "montage"
        else "Garde la dernière scène de type `outro` et les scènes numérotées séquentiellement (`s01`, `s02`, ...)."
    )

    prompt = f"""Tu es le monteur vidéo de « {brand['brand_name']} ».
{role_intro}

CORRECTIONS REQUISES :
« {effective_feedback} »
{fb_images_note}
RÈGLES DU FORMAT `{storyboard.mode}` :
{mode_rule}

STORYBOARD ACTUEL (JSON) :
{storyboard.model_dump_json(indent=2)}

{PHONETIC_GUIDE}

{scene_guide}

CONSIGNES :
1. Applique EXACTEMENT les corrections demandées (raccourcir un label, fixer un tableau/barre/badge/texte montré sur la capture d'erreur, passer une requête en français, corriger les index CAPTURE # / ICÔNE #, supprimer toute donnée hors-sujet, etc.).
2. CONSERVE LE MÊME NOMBRE DE SCÈNES ({len(storyboard.scenes)}) et le MÊME SUJET/SCRIPT d'origine (« {storyboard.topic} »). NE CRÉE JAMAIS une nouvelle vidéo méta qui parle de la correction elle-même !
3. Conserve les autres scènes intactes pour ne pas casser ce qui fonctionne déjà, et préserve tous les `screenshot_index`, `icon_index`, `user_icon_index`, `left_icon_index`, `right_icon_indices`, `flow_icons` et médias d'origine sur toutes les scènes non visées par la correction.
4. {outro_rule}
5. Garde `version` à {target_version}.
6. Retourne UNIQUEMENT le JSON complet mis à jour.
"""

    before_scenes_dump = [s.model_dump() for s in storyboard.scenes]
    updated = _generate_json_with_retry(
        client=client,
        prompt=prompt,
        video_id=storyboard.video_id,
        mode=storyboard.mode,
        topic_hint=storyboard.topic,
        brand=brand,
        enforce_brand_outro=(not touches_outro and not has_user_script and storyboard.mode in ("news", "concept", "pop")),
        aspect_ratio=storyboard.aspect_ratio,
        context_assets=storyboard.context_assets,
        media_parts=all_media_parts or None,
    )
    after_scenes_dump = [s.model_dump() for s in updated.scenes]
    if not qa_mode and after_scenes_dump == before_scenes_dump:
        print("[storyboard_gen] Revision produced no scene diff, retrying once with strict diff instruction...", flush=True)
        retry_prompt = (
            f"{prompt}\n\nATTENTION CRITIQUE : ta réponse précédente n'a effectué AUCUN changement dans `scenes`. "
            "Tu DOIS modifier concrètement la ou les scènes visées par la demande (ex: `data.brand_logos`, `title_lines`, `display`, `tts`, `data`) !"
        )
        updated = _generate_json_with_retry(
            client=client,
            prompt=retry_prompt,
            video_id=storyboard.video_id,
            mode=storyboard.mode,
            topic_hint=storyboard.topic,
            brand=brand,
            enforce_brand_outro=(not touches_outro and not has_user_script and storyboard.mode in ("news", "concept", "pop")),
            aspect_ratio=storyboard.aspect_ratio,
            context_assets=storyboard.context_assets,
            media_parts=all_media_parts or None,
        )
        after_scenes_dump = [s.model_dump() for s in updated.scenes]

    changed_ids = [
        sc_a.get("id")
        for sc_b, sc_a in zip(before_scenes_dump, after_scenes_dump)
        if sc_b != sc_a
    ]
    if len(after_scenes_dump) != len(before_scenes_dump):
        changed_ids.append(f"count:{len(before_scenes_dump)}->{len(after_scenes_dump)}")
    print(f"[storyboard_gen] Revised scenes changed: {changed_ids}", flush=True)

    updated.video_id = storyboard.video_id
    updated.version = target_version
    if storyboard.mode == "montage":
        ctx_out = dict(updated.context_assets or {})
        synced_segs = []
        for sc in updated.scenes:
            s_val = sc.data.get("start")
            e_val = sc.data.get("end")
            try:
                sf = float(s_val)
                ef = float(e_val)
                if ef > sf >= 0.0:
                    synced_segs.append({
                        "start": round(sf, 3),
                        "end": round(ef, 3),
                        "label": str(sc.kicker or sc.display or "Plan")[:24],
                        "zoom": float(sc.data.get("zoom") or 1.0),
                    })
            except (TypeError, ValueError):
                pass
        if synced_segs:
            ctx_out["keep_segments"] = synced_segs
        if updated.scenes and updated.scenes[0].kicker:
            ctx_out["hook_title"] = str(updated.scenes[0].kicker).strip()[:30].upper()
        updated.context_assets = ctx_out
    return updated, effective_feedback
