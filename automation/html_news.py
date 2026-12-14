"""HTML5/CSS3/GSAP template generator for 'news' (Cinematic Documentary) videos."""

from __future__ import annotations

import html
import json
import pathlib
import re
from typing import Any

from PIL import Image

from automation.qa_gate import pick_emphasis_word
from automation.schema import SceneSpec, VideoStoryboard
from automation.html_utils import (
    _prepare_news_media,
    _safe_float,
    _smart_truncate,
    _snap_to_word,
    collect_clean_icon_uris,
    collect_screenshot_uris,
    extract_cta_keyword,
    format_stat_value,
    pick_asset_uri,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _uri(path: pathlib.Path | None) -> str:
    if path and path.is_file():
        return path.resolve().as_uri()
    return ""


def _build_subtitle_chunks(words: list[tuple[str, float, float]]) -> list[dict[str, Any]]:
    chunks: list[list[tuple[str, float, float]]] = []
    cur: list[tuple[str, float, float]] = []
    for item in words:
        cur.append(item)
        txt = " ".join(x[0] for x in cur)
        if len(cur) >= 3 or len(txt) >= 22 or item[0].endswith((",", ".", ":", "!", "?", "…")):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)

    out: list[dict[str, Any]] = []
    for ch in chunks:
        out_words = []
        for wtxt, a, b in ch:
            clean = wtxt.strip(".,:;!?…")
            is_box = len(clean) >= 7 or clean.isupper() or wtxt.endswith(("?", "!"))
            out_words.append({"t": wtxt, "a": round(float(a), 4), "b": round(float(b), 4), "box": is_box})
        out.append({"start": out_words[0]["a"], "words": out_words})
    return out


def _year_header_html(kicker: str, headline: str, sid: str) -> str:
    k_clean = html.escape(_smart_truncate(kicker or "ACTU TECH", 28).upper())
    hl_clean = html.escape(_smart_truncate(headline, 28).upper())
    sz = 82 if len(hl_clean) <= 8 else (62 if len(hl_clean) <= 16 else 44)
    return f"""
      <div class="doc-header" id="{sid}-hdr">
        <div class="doc-kicker">{k_clean}</div>
        <div class="doc-headline" style="font-size:{sz}px">{hl_clean}</div>
        <div class="doc-bar" id="{sid}-bar"></div>
      </div>
    """


def build_news_html(
    storyboard: VideoStoryboard,
    brand: dict[str, Any],
    timeline: list[dict[str, Any]],
    word_timings_by_scene: dict[str, list[tuple[str, float, float]]],
    work_dir: pathlib.Path,
) -> tuple[pathlib.Path, dict[str, list[tuple[float, str, float]]]]:
    """Build self-contained GSAP HTML composition and word-snapped SFX schedule for 'news'."""
    media_map = _prepare_news_media(storyboard, work_dir)
    media_dir = work_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    img_uris: dict[str, str] = {}
    for sid_k, rgb in media_map.items():
        p = media_dir / f"{sid_k}_doc.jpg"
        Image.fromarray(rgb).save(p, format="JPEG", quality=92)
        img_uris[sid_k] = _uri(p)

    ctx = storyboard.context_assets or {}
    screenshot_uris = collect_screenshot_uris(ctx)
    icon_uris = collect_clean_icon_uris(ctx, media_dir)

    font_inter = _uri(REPO_ROOT / "fonts" / "Inter[opsz,wght].ttf")
    font_oswald = _uri(REPO_ROOT / "fonts" / "Oswald[wght].ttf")
    font_playfair = _uri(REPO_ROOT / "fonts" / "PlayfairDisplay-Italic[wght].ttf")
    gsap_uri = _uri(REPO_ROOT / "assets" / "vendor" / "gsap.min.js")
    if not gsap_uri:
        raise FileNotFoundError("assets/vendor/gsap.min.js introuvable pour le rendu HTML/GSAP.")

    scene_divs: list[str] = []
    anim_specs: list[dict[str, Any]] = []
    scene_events: dict[str, list[tuple[float, str, float]]] = {}
    sub_data: dict[str, list[dict[str, Any]]] = {}

    for idx, entry in enumerate(timeline):
        sc: SceneSpec = entry["scene"]
        sid = sc.id
        start_t = round(float(entry["start"]), 4)
        dur = round(float(entry["D"]), 4)
        words = word_timings_by_scene.get(sid, [])
        sub_data[sid] = _build_subtitle_chunks(words)
        img_uri = img_uris.get(sid, "")

        spec: dict[str, Any] = {
            "id": sid,
            "type": sc.type,
            "start": start_t,
            "dur": dur,
            "items": [],
        }

        if sc.type == "outro":
            default_emp = "abonne-toi." if "abonne-toi" in sc.display.lower() else "abonnez-vous."
            cta_kw = extract_cta_keyword(sc.data or {}, sc.display)
            raw_cta = str((sc.data or {}).get("cta") or "").strip()
            punch = html.escape(str(sc.data.get("emphasis_word") or raw_cta or (cta_kw if cta_kw else default_emp)))
            lead_out = html.escape(str((sc.data or {}).get("line1") or ("Commente ce mot-clé :" if cta_kw else "Pour ne rien rater chaque jour,")))
            events = [(0.02, "boom", 0.68), (0.30, "shutter", 0.48)]
            scene_events[sid] = events
            spec["items"] = [{"el": f"{sid}-hero", "t": 0.04, "kind": "hero"}]
            scene_divs.append(
                f"""
                <section class="scene bg-outro" id="scene-{sid}" data-sid="{sid}">
                  <div class="flare-v"></div>
                  <div class="flare-h"></div>
                  <div class="hero-box anim-item" id="{sid}-hero">
                    <div class="hero-lead">{lead_out}</div>
                    <div class="hero-emp" id="{sid}-emp">{punch}</div>
                    <div class="hero-tail">ACTU TECH • IA &amp; CYBERSÉCURITÉ</div>
                  </div>
                </section>
                """
            )
            anim_specs.append(spec)
            continue

        if sc.type == "hook":
            lead = sc.kicker or "ALERTE TECH"
            title_words = " ".join(seg[0] for row in sc.title_lines for seg in row).strip()
            emphasis = pick_emphasis_word(
                str(sc.data.get("emphasis_word") or ""),
                title_words,
                lead,
                fallback="alerte",
            )
            tail = str(sc.data.get("body") or title_words).strip()
            if emphasis and emphasis.lower() in tail.lower():
                stripped = re.sub(rf"\b{re.escape(emphasis)}\b", "", tail, flags=re.IGNORECASE)
                stripped = re.sub(r"\s+", " ", stripped).strip(" ,:-—")
                if len(stripped.split()) >= 2:
                    tail = stripped
                else:
                    badge_fb = str(sc.data.get("badge_text") or "").strip()
                    if badge_fb and emphasis.lower() not in badge_fb.lower():
                        tail = f"{stripped} • {badge_fb}".strip(" •") if stripped else badge_fb
                    elif len(storyboard.topic) <= 46 and emphasis.lower() not in storyboard.topic.lower():
                        tail = storyboard.topic

            t_mid = round(_snap_to_word(min(dur - 0.9, max(1.6, dur * 0.52)), words), 4)
            events = [(0.02, "boom", 0.72), (0.34, "shutter", 0.52), (t_mid, "swoosh", 0.38)]
            scene_events[sid] = events
            spec["kenBurns"] = f"{sid}-bg"
            spec["items"] = [
                {"el": f"{sid}-hero", "t": 0.04, "kind": "hero"},
                {"el": f"{sid}-emp", "t": 0.14, "kind": "wipe"},
            ]
            bg_img = f'<img src="{html.escape(img_uri)}" class="kb-img" id="{sid}-bg" alt="" />' if img_uri else ""
            scene_divs.append(
                f"""
                <section class="scene bg-walnut" id="scene-{sid}" data-sid="{sid}">
                  <div class="kb-wrap">{bg_img}<div class="kb-scrim"></div></div>
                  <div class="hero-box anim-item" id="{sid}-hero">
                    <div class="hero-lead">{html.escape(_smart_truncate(lead, 42).upper())}</div>
                    <div class="hero-emp" id="{sid}-emp">{html.escape(_smart_truncate(emphasis, 22))}</div>
                    <div class="hero-tail">{html.escape(_smart_truncate(tail, 48))}</div>
                  </div>
                </section>
                """
            )
            anim_specs.append(spec)
            continue

        if sc.type == "callout":
            headline = " ".join(seg[0] for row in sc.title_lines for seg in row).strip() or sc.kicker or "CONSEIL PRATIQUE"
            l1 = str(sc.data.get("line1") or "").strip()
            l2 = str(sc.data.get("line2") or "").strip()
            if not (l1 or l2):
                l1 = _smart_truncate(str(sc.data.get("body") or sc.display), 72)
            events = [(0.01, "whip", 0.52)]
            cards_html: list[str] = []
            if l1:
                t1 = round(_snap_to_word(0.22, words), 4)
                events.append((t1, "page", 0.58))
                spec["items"].append({"el": f"{sid}-ac1", "t": t1, "kind": "card"})
                cards_html.append(
                    f'<div class="action-card anim-item" id="{sid}-ac1"><div class="ac-num">01</div><div class="ac-txt">{html.escape(_smart_truncate(l1, 76))}</div></div>'
                )
            if l2:
                t2 = round(_snap_to_word(max(0.95, min(dur - 1.2, dur * 0.46)), words), 4)
                events.extend([(t2, "page", 0.56), (round(t2 + 0.22, 4), "stamp", 0.52)])
                spec["items"].append({"el": f"{sid}-ac2", "t": t2, "kind": "card"})
                cards_html.append(
                    f'<div class="action-card anim-item" id="{sid}-ac2"><div class="ac-num">02</div><div class="ac-txt">{html.escape(_smart_truncate(l2, 76))}</div></div>'
                )
            spec["kenBurns"] = f"{sid}-bg"
            spec["header"] = f"{sid}-hdr"
            spec["bar"] = f"{sid}-bar"
            scene_events[sid] = events
            bg_img = f'<img src="{html.escape(img_uri)}" class="kb-img" id="{sid}-bg" alt="" />' if img_uri else ""
            scene_divs.append(
                f"""
                <section class="scene bg-forest" id="scene-{sid}" data-sid="{sid}">
                  <div class="kb-wrap">{bg_img}<div class="kb-scrim dark"></div></div>
                  <div class="doc-content">
                    {_year_header_html(sc.kicker or "CONSEIL PRATIQUE", headline, sid)}
                    <div class="action-stack">{"".join(cards_html)}</div>
                  </div>
                </section>
                """
            )
            anim_specs.append(spec)
            continue

        if sc.type == "checklist":
            headline = " ".join(seg[0] for row in sc.title_lines for seg in row).strip() or str(sc.data.get("card_title") or "MESURES DE PROTECTION")
            raw_rows = [str(r).strip() for r in (sc.data.get("rows") or []) if str(r).strip()]
            if not raw_rows:
                raw_rows = [str(sc.data.get("body") or sc.display).strip()]
            seen_c: set[str] = set()
            uniq_c: list[str] = []
            for r in raw_rows:
                k = r.lower()
                if k and k not in seen_c:
                    seen_c.add(k)
                    uniq_c.append(r)

            n_cards = max(1, min(3, len(uniq_c)))
            max_t = max(0.85, min(dur - 1.7, dur * 0.48))
            events = [(0.01, "page", 0.56)]
            cards_html = []
            for ci, rtxt in enumerate(uniq_c[:3]):
                base_t = 0.20 if n_cards == 1 else (0.20 + ci * (max_t - 0.20) / (n_cards - 1))
                t_in = round(_snap_to_word(base_t, words), 4)
                events.append((t_in, "ui_click" if ci % 2 == 0 else "page", 0.52))
                spec["items"].append({"el": f"{sid}-chk{ci}", "t": t_in, "kind": "card"})
                cards_html.append(
                    f'<div class="action-card anim-item" id="{sid}-chk{ci}"><div class="ac-num">0{ci + 1}</div><div class="ac-txt">{html.escape(_smart_truncate(rtxt, 76))}</div></div>'
                )
            stamp_txt = html.escape(_smart_truncate(str(sc.data.get("stamp_text") or "VÉRIFIÉ"), 12).upper())
            t_stamp = round(_snap_to_word(max(max_t + 0.25, min(dur - 1.2, dur * 0.58)), words), 4)
            events.extend([(t_stamp, "stamp", 0.72), (round(t_stamp + 0.03, 4), "boom", 0.58)])
            spec["items"].append({"el": f"{sid}-stamp", "t": t_stamp, "kind": "stamp"})
            spec["header"] = f"{sid}-hdr"
            spec["bar"] = f"{sid}-bar"
            scene_events[sid] = events
            scene_divs.append(
                f"""
                <section class="scene bg-forest grid-doc" id="scene-{sid}" data-sid="{sid}">
                  <div class="doc-content">
                    {_year_header_html(sc.kicker or "PLAN D'ACTION", headline, sid)}
                    <div class="action-stack">{"".join(cards_html)}</div>
                    <div class="rubber-stamp anim-item" id="{sid}-stamp">{stamp_txt}</div>
                  </div>
                </section>
                """
            )
            anim_specs.append(spec)
            continue

        if sc.type == "limitation":
            raw_rows = [str(r).strip() for r in (sc.data.get("rows") or []) if str(r).strip()]
            good_lbl = str(sc.data.get("good_label") or "").strip()
            good_val = str(sc.data.get("good_value") or "").strip()
            bad_lbl = str(sc.data.get("bad_label") or "").strip()
            bad_val = str(sc.data.get("bad_value") or "").strip()

            dossier_entries: list[tuple[str, str]] = []
            if raw_rows:
                seen: set[str] = set()
                for idx_r, r in enumerate(raw_rows):
                    k = r.lower()
                    if k and k not in seen:
                        seen.add(k)
                        sub_d = sc.kicker or "POINT CLÉ" if idx_r == 0 else str(sc.data.get("card_title") or "ANALYSE")
                        dossier_entries.append((r, sub_d))
            elif good_lbl or bad_lbl:
                if good_lbl:
                    dossier_entries.append((f"{good_lbl} : {good_val}" if good_val else good_lbl, sc.kicker or "FAIT CONFIRMÉ"))
                if bad_lbl:
                    dossier_entries.append((f"{bad_lbl} : {bad_val}" if bad_val else bad_lbl, str(sc.data.get("card_title") or "RISQUE ACTUEL")))

            if not dossier_entries:
                items = sc.data.get("items") or []
                for it in items[:2]:
                    txt_it = str(it.get("title") or it.get("label") or it).strip() if isinstance(it, dict) else str(it).strip()
                    if txt_it:
                        sub_it = str(it.get("subtitle") or it.get("sub") or sc.kicker or "ANALYSE") if isinstance(it, dict) else (sc.kicker or "ANALYSE")
                        dossier_entries.append((txt_it, sub_it))

            if not dossier_entries:
                fallback_txt = str(sc.data.get("body") or sc.display).strip()
                parts = [p.strip() for p in re.split(r"[.;:]\s+", fallback_txt) if len(p.strip()) > 10]
                if len(parts) >= 2:
                    dossier_entries = [(parts[0], sc.kicker or "POINT CLÉ"), (parts[1], str(sc.data.get("card_title") or "ANALYSE"))]
                else:
                    dossier_entries = [(fallback_txt, sc.kicker or "POINT CLÉ")]

            t_c2 = round(_snap_to_word(max(0.85, min(dur - 1.8, dur * 0.34)), words), 4)
            t_stamp = round(_snap_to_word(max(t_c2 + 0.40, min(dur - 1.1, dur * 0.58)), words), 4)
            events = [(0.01, "page", 0.58), (0.18, "glitch", 0.38)]
            if len(dossier_entries) > 1:
                events.append((t_c2, "page", 0.56))
            events.extend([(t_stamp, "stamp", 0.74), (round(t_stamp + 0.03, 4), "boom", 0.60)])
            scene_events[sid] = events

            stamp_txt = html.escape(_smart_truncate(str(sc.data.get("stamp_text") or "CRITIQUE"), 12).upper())
            spec["items"] = [
                {"el": f"{sid}-d1", "t": 0.08, "kind": "card"},
                {"el": f"{sid}-stamp", "t": t_stamp, "kind": "stamp"},
            ]
            d1_html = f"""
              <div class="dossier-card rot-l anim-item" id="{sid}-d1">
                <div class="d-tag">DOSSIER N° 1</div>
                <div class="d-title">{html.escape(_smart_truncate(dossier_entries[0][0], 78).upper())}</div>
                <div class="d-sub">{html.escape(_smart_truncate(dossier_entries[0][1], 56))}</div>
                <div class="rubber-stamp in-card anim-item" id="{sid}-stamp">{stamp_txt}</div>
              </div>
            """
            d2_html = ""
            if len(dossier_entries) > 1:
                spec["items"].append({"el": f"{sid}-d2", "t": t_c2, "kind": "card"})
                d2_html = f"""
                  <div class="dossier-card rot-r anim-item" id="{sid}-d2">
                    <div class="d-tag">DOSSIER N° 2</div>
                    <div class="d-title">{html.escape(_smart_truncate(dossier_entries[1][0], 78).upper())}</div>
                    <div class="d-sub">{html.escape(_smart_truncate(dossier_entries[1][1], 56))}</div>
                  </div>
                """
            scene_divs.append(
                f"""
                <section class="scene bg-desk" id="scene-{sid}" data-sid="{sid}">
                  <div class="doc-content dossier-stack">{d1_html}{d2_html}</div>
                </section>
                """
            )
            anim_specs.append(spec)
            continue

        if sc.type == "levels":
            headline = " ".join(seg[0] for row in sc.title_lines for seg in row).strip() or sc.kicker or "CHRONOLOGIE"
            raw_items = sc.data.get("items") or []
            n_items = max(1, min(3, len(raw_items)))
            t_max = max(1.0, min(dur - 1.4, dur * 0.56))
            events = [(0.01, "whoosh", 0.48)]
            tl_cards: list[str] = []
            for li, it in enumerate(raw_items[:3]):
                if isinstance(it, dict):
                    lbl = str(it.get("label") or it.get("title") or f"Étape {li + 1}")
                    sub = str(it.get("sub") or it.get("subtitle") or "")
                    frac = max(0.15, min(1.0, _safe_float(it.get("fraction"), 0.4 + li * 0.25)))
                else:
                    lbl, sub, frac = str(it), "", min(1.0, 0.4 + li * 0.25)
                base_t = 0.22 if n_items == 1 else (0.22 + li * (t_max - 0.22) / (n_items - 1))
                t_in = round(_snap_to_word(base_t, words), 4)
                events.append((t_in, "ui_click" if li < n_items - 1 else "shutter", 0.54))
                spec["items"].append({"el": f"{sid}-tl{li}", "bar": f"{sid}-tlb{li}", "frac": round(frac, 3), "t": t_in, "kind": "level"})
                sub_div = f'<div class="tl-sub">{html.escape(_smart_truncate(sub, 66))}</div>' if sub else ""
                tl_cards.append(
                    f"""
                    <div class="tl-row anim-item" id="{sid}-tl{li}">
                      <div class="tl-node">{li + 1}</div>
                      <div class="tl-card">
                        <div class="tl-title">{html.escape(_smart_truncate(lbl, 34).upper())}</div>
                        {sub_div}
                        <div class="tl-track"><div class="tl-fill" id="{sid}-tlb{li}"></div></div>
                      </div>
                    </div>
                    """
                )
            stamp_txt = str(sc.data.get("stamp_text") or "").strip()
            st_html = ""
            if stamp_txt:
                t_st = round(_snap_to_word(max(t_max + 0.30, min(dur - 1.0, dur * 0.68)), words), 4)
                events.append((t_st, "stamp", 0.68))
                spec["items"].append({"el": f"{sid}-tlstamp", "t": t_st, "kind": "stamp"})
                st_html = f'<div class="rubber-stamp anim-item" id="{sid}-tlstamp">{html.escape(_smart_truncate(stamp_txt, 12).upper())}</div>'
            spec["header"] = f"{sid}-hdr"
            spec["bar"] = f"{sid}-bar"
            spec["spine"] = f"{sid}-spine"
            scene_events[sid] = events
            scene_divs.append(
                f"""
                <section class="scene bg-walnut" id="scene-{sid}" data-sid="{sid}">
                  <div class="doc-content">
                    {_year_header_html(sc.kicker or "CHRONOLOGIE DE CRISE", headline, sid)}
                    <div class="tl-wrap">
                      <div class="tl-spine" id="{sid}-spine"></div>
                      {"".join(tl_cards)}
                    </div>
                    {st_html}
                  </div>
                </section>
                """
            )
            anim_specs.append(spec)
            continue

        if sc.type in ("cards4", "versus", "ranking_bars", "window"):
            panels = sc.data.get("panels") if isinstance(sc.data.get("panels"), list) and sc.data.get("panels") else None
            p0 = panels[0] if panels and isinstance(panels[0], dict) else sc.data
            if not img_uri and p0.get("screenshot_index") is not None:
                shot_fb = pick_asset_uri(p0.get("screenshot_index"), screenshot_uris)
                if shot_fb:
                    img_uri = shot_fb
            year_tag = str(sc.data.get("year_or_tag") or sc.kicker or "DOSSIER")
            headline = str(p0.get("title") or "").strip() or " ".join(seg[0] for row in sc.title_lines for seg in row).strip() or sc.kicker or "INFO TECH"
            items = sc.data.get("items") or sc.data.get("rows") or []
            bullets: list[tuple[str, str]] = []
            for it in items[:4]:
                if isinstance(it, dict):
                    t_b = str(it.get("title") or it.get("label") or "").strip()
                    s_b = str(it.get("subtitle") or it.get("sub") or "").strip()
                    u_ic_idx = it.get("user_icon_index") if it.get("user_icon_index") is not None else it.get("icon_index")
                    ic_u = pick_asset_uri(u_ic_idx, icon_uris)
                    bullets.append((f"{t_b} — {s_b}" if (t_b and s_b) else (t_b or s_b), ic_u))
                else:
                    bullets.append((str(it), ""))
            if not bullets and panels:
                for pn in panels[:2]:
                    if isinstance(pn, dict) and pn.get("title"):
                        ic_u = pick_asset_uri(pn.get("icon_index"), icon_uris)
                        bullets.append((f"{pn.get('title')} ({pn.get('badge_text') or pn.get('subtitle') or 'gratuit'})", ic_u))
            if not bullets:
                bullets = [(sc.display, pick_asset_uri(sc.data.get("icon_index"), icon_uris))]

            t_shutter = round(_snap_to_word(0.24, words), 4)
            t_mid = round(_snap_to_word(min(dur - 1.1, max(1.4, dur * 0.48)), words), 4)
            events = [(0.01, "page", 0.60), (t_shutter, "shutter", 0.52), (t_mid, "ui_click", 0.44)]
            scene_events[sid] = events
            spec["header"] = f"{sid}-hdr"
            spec["bar"] = f"{sid}-bar"
            spec["items"].append({"el": f"{sid}-news", "t": 0.14, "kind": "paper"})
            b_html = []
            for bi, (bln, ic_u) in enumerate(bullets[:4]):
                bt = round(_snap_to_word(0.32 + bi * 0.36, words), 4)
                spec["items"].append({"el": f"{sid}-nb{bi}", "t": bt, "kind": "row"})
                ic_tag = f'<img src="{html.escape(ic_u)}" style="width:24px;height:24px;object-fit:contain;vertical-align:middle;margin-right:8px;" alt=""/>' if ic_u else "• "
                b_html.append(f'<div class="news-bullet anim-item" id="{sid}-nb{bi}">{ic_tag}{html.escape(_smart_truncate(bln, 64))}</div>')
            photo_div = (
                f'<img src="{html.escape(img_uri)}" class="news-photo" alt="" />'
                if img_uri
                else '<div class="news-photo placeholder"></div>'
            )
            scene_divs.append(
                f"""
                <section class="scene bg-forest grid-doc" id="scene-{sid}" data-sid="{sid}">
                  <div class="doc-content">
                    {_year_header_html(sc.kicker or "ACTU TECH", year_tag, sid)}
                    <div class="newspaper anim-item" id="{sid}-news">
                      <div class="news-mast">Le Quotidien Tech</div>
                      <div class="news-rules"></div>
                      <div class="news-hl">{html.escape(_smart_truncate(headline, 40).upper())}</div>
                      {photo_div}
                      <div class="news-bullets">{"".join(b_html)}</div>
                    </div>
                  </div>
                </section>
                """
            )
            anim_specs.append(spec)
            continue

        # big_stat or fallback -> Walnut spotlight + stat/year + Polaroid
        val_txt = (
            format_stat_value(sc.data, "").strip()
            or str(sc.data.get("year_or_tag") or "")
            or (" ".join(seg[0] for row in sc.title_lines for seg in row).strip() or sc.kicker or "INFO")
        )
        cap_txt = str(sc.data.get("card_label") or sc.data.get("footer_text") or sc.kicker or storyboard.topic)
        rot_cls = "rot-l" if idx % 2 == 0 else "rot-r"
        t_sh = round(_snap_to_word(0.22, words), 4)
        t_mid = round(_snap_to_word(min(dur - 1.1, max(1.3, dur * 0.48)), words), 4)
        events = [(0.01, "whoosh", 0.50), (t_sh, "shutter", 0.58), (t_mid, "pop_soft", 0.42)]
        scene_events[sid] = events
        spec["header"] = f"{sid}-hdr"
        spec["bar"] = f"{sid}-bar"
        spec["items"] = [
            {"el": f"{sid}-pol", "t": 0.14, "kind": "paper"},
            {"el": f"{sid}-flash", "t": t_sh, "kind": "flash"},
        ]
        pol_photo = (
            f'<img src="{html.escape(img_uri)}" class="pol-img" alt="" />'
            if img_uri
            else '<div class="pol-img placeholder"></div>'
        )
        scene_divs.append(
            f"""
            <section class="scene bg-walnut" id="scene-{sid}" data-sid="{sid}">
              <div class="doc-content">
                {_year_header_html(sc.kicker or "FAIT MARQUANT", val_txt, sid)}
                <div class="polaroid {rot_cls} anim-item" id="{sid}-pol">
                  <div class="pol-frame">{pol_photo}<div class="pol-flash" id="{sid}-flash"></div></div>
                  <div class="pol-cap">{html.escape(_smart_truncate(cap_txt, 68))}</div>
                </div>
              </div>
            </section>
            """
        )
        anim_specs.append(spec)

    fonts_css = []
    if font_inter:
        fonts_css.append(f"@font-face {{ font-family: 'InterHF'; src: url('{font_inter}') format('truetype'); font-weight: 100 900; font-display: block; }}")
    if font_oswald:
        fonts_css.append(f"@font-face {{ font-family: 'OswaldHF'; src: url('{font_oswald}') format('truetype'); font-weight: 100 900; font-display: block; }}")
    if font_playfair:
        fonts_css.append(f"@font-face {{ font-family: 'PlayfairItalicHF'; src: url('{font_playfair}') format('truetype'); font-style: italic; font-weight: 100 900; font-display: block; }}")

    total_dur = round(sum(float(e["D"]) for e in timeline), 4)

    html_doc = f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=720, height=1280, initial-scale=1.0" />
<style>
{chr(10).join(fonts_css)}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{
  width: 720px; height: 1280px; overflow: hidden;
  font-family: 'InterHF', 'Inter', 'DejaVu Sans', sans-serif;
  background: #14100E; color: #F4EFE6; -webkit-font-smoothing: antialiased;
}}
#viewport {{ position: relative; width: 720px; height: 1280px; overflow: hidden; }}
.scene {{
  position: absolute; inset: 0; opacity: 0; pointer-events: none; overflow: hidden;
  display: flex; flex-direction: column; align-items: center;
}}
.bg-walnut {{
  background: radial-gradient(ellipse 75% 48% at 50% 34%, rgba(112,74,42,0.55) 0%, #1A1410 68%, #100C09 100%);
}}
.bg-forest {{
  background: radial-gradient(ellipse 80% 60% at 50% 45%, #1D5040 0%, #12342A 72%, #0B201A 100%);
}}
.bg-desk {{
  background: radial-gradient(ellipse 68% 50% at 50% 48%, rgba(62,44,32,0.72) 0%, #13110F 72%, #0B0A09 100%);
}}
.bg-outro {{
  background: radial-gradient(circle at 50% 47%, rgba(54,52,50,0.65) 0%, #0E0E0E 65%);
}}
.grid-doc::before {{
  content: ''; position: absolute; inset: 0; pointer-events: none;
  background-image:
    linear-gradient(to right, rgba(255,255,255,0.045) 1px, transparent 1px),
    linear-gradient(to bottom, rgba(255,255,255,0.045) 1px, transparent 1px);
  background-size: 48px 48px;
}}
.vignette {{
  position: absolute; inset: 0; pointer-events: none; z-index: 15;
  box-shadow: inset 0 0 130px rgba(0,0,0,0.65);
}}

.kb-wrap {{ position: absolute; inset: 0; overflow: hidden; }}
.kb-img {{ width: 100%; height: 100%; object-fit: cover; transform-origin: center center; }}
.kb-scrim {{
  position: absolute; inset: 0;
  background: linear-gradient(to bottom, rgba(0,0,0,0.45) 0%, rgba(0,0,0,0.58) 55%, rgba(0,0,0,0.78) 100%);
}}
.kb-scrim.dark {{
  background: linear-gradient(to bottom, rgba(8,14,12,0.72) 0%, rgba(8,14,12,0.64) 60%, rgba(8,14,12,0.85) 100%);
}}

.doc-content {{
  position: relative; z-index: 5; width: 100%; height: 100%;
  padding: 58px 50px 260px; display: flex; flex-direction: column; align-items: center;
}}

.hero-box {{
  position: relative; z-index: 6; margin-top: 390px; padding: 0 46px; text-align: center;
  display: flex; flex-direction: column; align-items: center; gap: 14px;
}}
.hero-lead {{
  font-size: 26px; font-weight: 600; letter-spacing: 0.16em; color: rgba(244,239,230,0.90);
  text-shadow: 0 3px 12px rgba(0,0,0,0.75);
}}
.hero-emp {{
  font-family: 'PlayfairItalicHF', Georgia, serif; font-style: italic; font-weight: 800;
  font-size: 108px; line-height: 1.04; color: #D92B2B;
  text-shadow: 0 8px 24px rgba(0,0,0,0.75);
}}
.hero-tail {{
  font-size: 27px; font-weight: 700; color: #F4EFE6; max-width: 600px; line-height: 1.25;
  text-shadow: 0 3px 14px rgba(0,0,0,0.8);
}}

.flare-v {{
  position: absolute; left: 50%; top: 140px; width: 12px; height: 900px; transform: translateX(-50%);
  background: linear-gradient(to bottom, transparent, rgba(255,255,255,0.22), transparent); filter: blur(6px);
}}
.flare-h {{
  position: absolute; top: 585px; left: 120px; right: 120px; height: 10px;
  background: linear-gradient(to right, transparent, rgba(255,255,255,0.18), transparent); filter: blur(5px);
}}

.doc-header {{ width: 100%; text-align: center; display: flex; flex-direction: column; align-items: center; margin-bottom: 34px; }}
.doc-kicker {{ font-size: 20px; font-weight: 600; letter-spacing: 0.22em; color: rgba(244,239,230,0.86); margin-bottom: 6px; }}
.doc-headline {{
  font-family: 'OswaldHF', Impact, sans-serif; font-weight: 700; color: #F4EFE6; line-height: 1.04;
  text-shadow: 0 4px 16px rgba(0,0,0,0.45);
}}
.doc-bar {{ width: 260px; height: 7px; background: #D92B2B; margin-top: 14px; transform-origin: center center; }}

.polaroid {{
  width: 428px; background: #EEE8DB; padding: 18px 18px 24px;
  box-shadow: 0 24px 48px rgba(0,0,0,0.58);
}}
.pol-frame {{ position: relative; width: 392px; height: 368px; overflow: hidden; border: 3px solid #504434; background: #262220; }}
.pol-img {{ width: 100%; height: 100%; object-fit: cover; filter: brightness(1.16) contrast(1.08); }}
.pol-flash {{ position: absolute; inset: 0; background: #FFFFFF; opacity: 0; pointer-events: none; }}
.pol-cap {{
  margin-top: 16px; text-align: center; color: #161413; font-size: 19px; font-weight: 700; line-height: 1.25;
  min-height: 44px; display: flex; align-items: center; justify-content: center;
}}
.rot-l {{ transform: rotate(-2.5deg); }}
.rot-r {{ transform: rotate(2.3deg); }}

.newspaper {{
  width: 564px; background: #EBE4D4; color: #161413; padding: 18px 26px 24px;
  transform: rotate(-2.1deg); box-shadow: 0 24px 52px rgba(0,0,0,0.55);
}}
.news-mast {{
  font-family: 'PlayfairItalicHF', Georgia, serif; font-style: italic; font-weight: 800;
  font-size: 36px; text-align: center; color: #161413; margin-bottom: 8px;
}}
.news-rules {{ border-top: 3px solid #161413; border-bottom: 1px solid #161413; height: 6px; margin-bottom: 10px; }}
.news-hl {{
  font-family: 'OswaldHF', sans-serif; font-weight: 700; font-size: 29px; text-align: center;
  color: #161413; margin-bottom: 12px; line-height: 1.12;
}}
.news-photo {{ width: 100%; height: 192px; object-fit: cover; border: 2px solid #161413; filter: grayscale(100%) contrast(1.15) brightness(1.1); margin-bottom: 14px; }}
.news-photo.placeholder {{ background: #2A2A28; }}
.news-bullets {{ display: flex; flex-direction: column; gap: 9px; }}
.news-bullet {{ font-size: 18.5px; font-weight: 600; color: #161413; line-height: 1.28; }}

.dossier-stack {{ justify-content: center; gap: 38px; padding-top: 120px; }}
.dossier-card {{
  position: relative; width: 572px; min-height: 224px; background: #EEE8DB; color: #161413;
  border-radius: 6px; padding: 22px 28px 24px; box-shadow: 0 22px 44px rgba(0,0,0,0.58);
}}
.d-tag {{ font-size: 16px; font-weight: 800; letter-spacing: 0.08em; color: #5C564E; margin-bottom: 8px; }}
.d-title {{
  font-family: 'OswaldHF', sans-serif; font-weight: 700; font-size: 29px; line-height: 1.16;
  color: #161413; margin-bottom: 14px;
}}
.d-sub {{
  font-family: 'PlayfairItalicHF', Georgia, serif; font-style: italic; font-size: 21px; color: #5C564E;
  max-width: 340px; line-height: 1.25;
}}

.rubber-stamp {{
  border: 5px solid #D92B2B; color: #D92B2B; font-family: 'OswaldHF', sans-serif;
  font-weight: 700; font-size: 32px; letter-spacing: 0.06em; padding: 4px 20px;
  display: inline-block; transform: rotate(-11deg); background: rgba(238,232,219,0.88);
  box-shadow: 0 0 0 2px rgba(217,43,43,0.45) inset; margin-top: 24px;
}}
.rubber-stamp.in-card {{ position: absolute; right: 20px; bottom: 18px; margin-top: 0; }}

.action-stack {{ width: 590px; display: flex; flex-direction: column; gap: 22px; margin-top: 12px; }}
.action-card {{
  width: 590px; min-height: 132px; background: #EEE8DB; color: #161413; border-radius: 8px;
  border-left: 9px solid #D92B2B; padding: 22px 24px;
  display: flex; align-items: center; gap: 20px; box-shadow: 0 20px 42px rgba(0,0,0,0.52);
}}
.ac-num {{
  width: 54px; height: 54px; min-width: 54px; border-radius: 10px; background: #D92B2B; color: #F4EFE6;
  font-family: 'OswaldHF', sans-serif; font-size: 28px; font-weight: 700;
  display: flex; align-items: center; justify-content: center;
}}
.ac-txt {{ font-size: 23px; font-weight: 700; line-height: 1.26; color: #161413; }}

.tl-wrap {{ position: relative; width: 590px; display: flex; flex-direction: column; gap: 20px; }}
.tl-spine {{
  position: absolute; left: 26px; top: 38px; bottom: 38px; width: 4px; background: rgba(217,43,43,0.75);
  transform-origin: top center;
}}
.tl-row {{ display: flex; align-items: center; gap: 20px; position: relative; z-index: 2; }}
.tl-node {{
  width: 52px; height: 52px; min-width: 52px; border-radius: 50%; background: #D92B2B; color: #F4EFE6;
  font-family: 'OswaldHF', sans-serif; font-size: 25px; font-weight: 700;
  display: flex; align-items: center; justify-content: center; box-shadow: 0 8px 18px rgba(0,0,0,0.45);
}}
.tl-card {{
  flex: 1; background: #EEE8DB; color: #161413; border-radius: 8px; border-left: 7px solid #D92B2B;
  padding: 16px 20px; box-shadow: 0 18px 36px rgba(0,0,0,0.48);
}}
.tl-title {{ font-family: 'OswaldHF', sans-serif; font-size: 26px; font-weight: 700; color: #161413; }}
.tl-sub {{ font-size: 18px; font-weight: 600; color: #5C564E; margin: 4px 0 10px; }}
.tl-track {{ width: 100%; height: 7px; background: #D0C8BC; overflow: hidden; }}
.tl-fill {{ width: 100%; height: 100%; background: #D92B2B; transform-origin: left center; transform: scaleX(0); }}

.subtitle-bar {{
  position: absolute; left: 28px; right: 28px; bottom: 175px; height: 74px;
  display: flex; align-items: center; justify-content: center; gap: 10px;
  z-index: 25; pointer-events: none;
}}
.sub-word {{
  font-size: 33px; font-weight: 800; color: #F4EFE6; line-height: 1.15;
  text-shadow: 0 3px 10px rgba(0,0,0,0.9); white-space: nowrap;
}}
.sub-word.cur {{ color: #D92B2B; transform: scale(1.04); }}
.sub-word.box {{
  background: #F4EFE6; color: #161413; padding: 6px 14px; text-shadow: none;
  box-shadow: 0 8px 18px rgba(0,0,0,0.5); transform: scale(1.04);
}}
</style>
</head>
<body>
<div id="viewport">
  <div class="vignette"></div>
  {"".join(scene_divs)}
  <div class="subtitle-bar" id="subtitle-bar"></div>
</div>

<script src="{html.escape(gsap_uri)}"></script>
<script>
const SCENES = {json.dumps(anim_specs, ensure_ascii=False)};
const SUB_MAP = {json.dumps(sub_data, ensure_ascii=False)};
const TOTAL_DUR = {total_dur};

const master = gsap.timeline({{ paused: true }});

SCENES.forEach((sc, idx) => {{
  const sEl = document.getElementById('scene-' + sc.id);
  const t0 = sc.start;
  const dur = sc.dur;

  if (idx === 0) {{
    gsap.set(sEl, {{ opacity: 1 }});
  }} else {{
    master.fromTo(sEl, {{ opacity: 0 }}, {{ opacity: 1, duration: 0.22, ease: 'power2.out' }}, t0);
  }}
  if (idx < SCENES.length - 1) {{
    master.to(sEl, {{ opacity: 0, duration: 0.16, ease: 'power2.in' }}, Math.max(t0 + 0.25, t0 + dur - 0.16));
  }}

  if (sc.kenBurns) {{
    const bgEl = document.getElementById(sc.kenBurns);
    if (bgEl) {{
      master.fromTo(bgEl, {{ scale: 1.0, x: 0 }}, {{ scale: 1.10, x: (idx % 2 === 0 ? -14 : 14), duration: dur, ease: 'none' }}, t0);
    }}
  }}

  if (sc.header) {{
    master.fromTo('#' + sc.header, {{ opacity: 0, y: -12 }}, {{ opacity: 1, y: 0, duration: 0.28, ease: 'power3.out' }}, t0 + 0.04);
  }}
  if (sc.bar) {{
    master.fromTo('#' + sc.bar, {{ scaleX: 0 }}, {{ scaleX: 1, duration: 0.34, ease: 'power3.out' }}, t0 + 0.10);
  }}
  if (sc.spine) {{
    master.fromTo('#' + sc.spine, {{ scaleY: 0 }}, {{ scaleY: 1, duration: Math.min(1.2, dur * 0.5), ease: 'power2.out' }}, t0 + 0.18);
  }}

  (sc.items || []).forEach((it) => {{
    const el = document.getElementById(it.el);
    if (!el) return;
    const at = t0 + it.t;
    if (it.kind === 'hero') {{
      master.fromTo(el, {{ opacity: 0, y: 20, scale: 0.96 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.34, ease: 'power3.out' }}, at);
    }} else if (it.kind === 'wipe') {{
      master.fromTo(el, {{ clipPath: 'inset(0 100% 0 0)' }}, {{ clipPath: 'inset(0 0% 0 0)', duration: 0.42, ease: 'power3.out' }}, at);
    }} else if (it.kind === 'paper') {{
      master.fromTo(el, {{ opacity: 0, y: 34, scale: 0.91 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.36, ease: 'back.out(1.25)' }}, at);
    }} else if (it.kind === 'flash') {{
      master.fromTo(el, {{ opacity: 0.72 }}, {{ opacity: 0, duration: 0.24, ease: 'power2.out' }}, at);
    }} else if (it.kind === 'card') {{
      master.fromTo(el, {{ opacity: 0, y: 24, scale: 0.95 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.30, ease: 'back.out(1.25)' }}, at);
    }} else if (it.kind === 'level') {{
      master.fromTo(el, {{ opacity: 0, x: -20 }}, {{ opacity: 1, x: 0, duration: 0.28, ease: 'power3.out' }}, at);
      const bEl = document.getElementById(it.bar);
      if (bEl) master.to(bEl, {{ scaleX: it.frac, duration: 0.42, ease: 'power3.out' }}, at + 0.08);
    }} else if (it.kind === 'stamp') {{
      master.fromTo(el, {{ opacity: 0, scale: 2.3 }}, {{ opacity: 1, scale: 1, duration: 0.18, ease: 'back.out(1.4)' }}, at);
      master.to(sEl, {{ x: -4, y: 3, duration: 0.04 }}, at + 0.08);
      master.to(sEl, {{ x: 4, y: -3, duration: 0.04 }}, at + 0.12);
      master.to(sEl, {{ x: 0, y: 0, duration: 0.05 }}, at + 0.16);
    }} else if (it.kind === 'row') {{
      master.fromTo(el, {{ opacity: 0, x: -10 }}, {{ opacity: 1, x: 0, duration: 0.24, ease: 'power2.out' }}, at);
    }}
  }});
}});

window.__master = master;
let lastSubKey = '';

window.__seek = function(gt) {{
  master.time(Math.max(0, Math.min(TOTAL_DUR - 0.001, gt)));

  let curSc = SCENES[SCENES.length - 1];
  for (let i = 0; i < SCENES.length; i++) {{
    if (gt >= SCENES[i].start && gt < SCENES[i].start + SCENES[i].dur) {{
      curSc = SCENES[i];
      break;
    }}
  }}
  const localT = gt - curSc.start;
  const chunks = SUB_MAP[curSc.id] || [];
  let subKey = curSc.id + ':none';
  let activeChunk = null;
  let activeIdx = 0;

  if (chunks.length > 0) {{
    activeChunk = chunks[0];
    for (let i = 0; i < chunks.length; i++) {{
      if (localT >= chunks[i].start - 0.05) activeChunk = chunks[i];
    }}
    for (let j = 0; j < activeChunk.words.length; j++) {{
      if (localT >= activeChunk.words[j].a - 0.04) activeIdx = j;
    }}
    subKey = curSc.id + ':' + chunks.indexOf(activeChunk) + ':' + activeIdx;
  }}

  if (subKey !== lastSubKey) {{
    lastSubKey = subKey;
    const bar = document.getElementById('subtitle-bar');
    if (!activeChunk) {{
      bar.innerHTML = '';
    }} else {{
      bar.innerHTML = activeChunk.words.map((w, idx) => {{
        const cls = idx === activeIdx ? (w.box ? 'sub-word box' : 'sub-word cur') : 'sub-word';
        return '<span class="' + cls + '">' + w.t.replace(/&/g,'&amp;').replace(/</g,'&lt;') + '</span>';
      }}).join('');
    }}
  }}
}};

window.__seek(0);
</script>
</body>
</html>
"""
    html_path = work_dir / "news.html"
    html_path.write_text(html_doc, encoding="utf-8")
    return html_path, scene_events
