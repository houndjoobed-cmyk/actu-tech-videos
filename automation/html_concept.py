"""HTML5/CSS3/GSAP template generator for 'concept' (CENIT Apple Editorial UI) videos."""

from __future__ import annotations

import html
import json
import pathlib
from typing import Any

from automation.media_assets import fetch_brand_logo, fetch_ui_icon
from automation.schema import SceneSpec, VideoStoryboard
from automation.html_utils import (
    BLUE_HEX,
    MUTED_HEX,
    SAGE_HEX,
    TERRACOTTA_HEX,
    _extract_chapter,
    _guess_brand_slug,
    _guess_brand_slugs,
    _pick_icon_slug,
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
            is_pill = len(clean) >= 7 or clean.isupper() or wtxt.endswith(("?", "!"))
            out_words.append({"t": wtxt, "a": round(float(a), 4), "b": round(float(b), 4), "pill": is_pill})
        out.append({"start": out_words[0]["a"], "words": out_words})
    return out


def _render_title_html(scene: SceneSpec) -> str:
    lines = scene.title_lines or [[(scene.kicker or "TECH", "ink")]]
    parts: list[str] = []
    for row in lines[:2]:
        segs = []
        for txt, col in row:
            cls = "t-red" if col == "red" else "t-ink"
            segs.append(f'<span class="{cls}">{html.escape(txt)}</span>')
        parts.append(f'<div class="title-line">{" ".join(segs)}</div>')
    full_len = sum(len(s[0]) for r in lines[:2] for s in r)
    sz = 48 if full_len <= 24 else (42 if full_len <= 34 else 36)
    return f'<div class="scene-title" style="font-size:{sz}px">{"".join(parts)}</div>'


def _icon_img_or_glyph(icon_uri: str, glyph: str, bg_rgba: str, color_hex: str) -> str:
    if icon_uri:
        inner = f'<img src="{html.escape(icon_uri)}" alt="" class="ico-img" />'
    else:
        inner = f'<span class="ico-glyph" style="color:{color_hex}">{html.escape(glyph)}</span>'
    return f'<div class="ico-box" style="background:{bg_rgba}">{inner}</div>'


def build_concept_html(
    storyboard: VideoStoryboard,
    brand: dict[str, Any],
    timeline: list[dict[str, Any]],
    word_timings_by_scene: dict[str, list[tuple[str, float, float]]],
    work_dir: pathlib.Path,
) -> tuple[pathlib.Path, dict[str, list[tuple[float, str, float]]]]:
    """Build self-contained GSAP HTML composition and word-snapped SFX schedule for 'concept'."""
    media_dir = work_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)

    logo_cache: dict[str, pathlib.Path | None] = {}
    icon_cache: dict[tuple[str, str], pathlib.Path | None] = {}

    def get_icon_uri(slug: str, color_hex: str) -> str:
        key = (slug, color_hex)
        if key not in icon_cache:
            safe_hex = color_hex.lstrip("#")
            icon_cache[key] = fetch_ui_icon(slug, media_dir / f"ico_{slug}_{safe_hex}.png", color_hex=color_hex)
        return _uri(icon_cache[key])

    for sc in storyboard.scenes:
        for s_item in _guess_brand_slugs(storyboard, sc, max_logos=3):
            if s_item and s_item not in logo_cache:
                logo_cache[s_item] = fetch_brand_logo(s_item, media_dir / f"logo_{s_item}.png")

    ctx = storyboard.context_assets or {}
    screenshot_uris = collect_screenshot_uris(ctx)
    icon_uris = collect_clean_icon_uris(ctx, media_dir)

    font_inter = _uri(REPO_ROOT / "fonts" / "Inter[opsz,wght].ttf")
    gsap_uri = _uri(REPO_ROOT / "assets" / "vendor" / "gsap.min.js")
    if not gsap_uri:
        raise FileNotFoundError("assets/vendor/gsap.min.js introuvable pour le rendu HTML/GSAP.")

    brand_short = html.escape(str(brand.get("brand_name") or "ACTU TECH").split("/")[0].strip().upper()[:14] or "ACTU TECH")
    brand_spaced = " ".join(brand_short)
    handle = html.escape(str(brand.get("handle") or "@actutech.ia"))
    tagline = html.escape(_smart_truncate(str(brand.get("outro_tagline") or "Veille IA, Cyber & Concepts Tech"), 46))

    scene_divs: list[str] = []
    anim_specs: list[dict[str, Any]] = []
    scene_events: dict[str, list[tuple[float, str, float]]] = {}
    sub_data: dict[str, list[dict[str, Any]]] = {}

    n_scenes = len(timeline)
    prev_ch_num = ""

    for idx, entry in enumerate(timeline):
        sc: SceneSpec = entry["scene"]
        sid = sc.id
        start_t = round(float(entry["start"]), 4)
        dur = round(float(entry["D"]), 4)
        words = word_timings_by_scene.get(sid, [])
        sub_data[sid] = _build_subtitle_chunks(words)

        if sc.type == "outro":
            events = [(0.03, "ding", 0.56), (0.34, "ui_pop", 0.44), (0.72, "ui_click", 0.42)]
            scene_events[sid] = events
            cta_kw = extract_cta_keyword(sc.data or {}, sc.display)
            cta_raw = str((sc.data or {}).get("cta") or "").strip()
            btn_txt = cta_raw or (f"Commente {cta_kw}" if cta_kw else "✓ Abonné")
            dm_hint = str((sc.data or {}).get("dm1") or "").strip()
            save_txt = _smart_truncate(dm_hint, 26) if dm_hint else "Sauvegarde"
            scene_divs.append(
                f"""
                <section class="scene scene-outro" id="scene-{sid}" data-sid="{sid}">
                  <div class="outro-stack">
                    <div class="outro-brand" id="{sid}-brand">
                      <svg class="outro-prism" viewBox="0 0 120 74" fill="none">
                        <path class="prism-draw" d="M22 60 L60 12 L98 60" stroke="#1A1918" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>
                        <path class="prism-draw" d="M12 60 L108 60" stroke="#1A1918" stroke-width="4.5" stroke-linecap="round"/>
                        <path class="prism-draw" d="M60 12 L60 60" stroke="#C86D51" stroke-width="4.5" stroke-linecap="round"/>
                      </svg>
                      <div class="outro-name">{brand_spaced}</div>
                    </div>
                    <div class="outro-btn outro-save" id="{sid}-save">{html.escape(save_txt)}</div>
                    <div class="outro-btn-wrap" id="{sid}-subwrap">
                      <div class="outro-btn outro-sub" id="{sid}-sub">{html.escape(_smart_truncate(btn_txt, 22))}</div>
                      <div class="burst-ring" id="{sid}-burst"></div>
                    </div>
                    <div class="outro-meta" id="{sid}-meta">
                      <div class="outro-handle">{handle}</div>
                      <div class="outro-tagline">{tagline}</div>
                    </div>
                    <svg class="cursor-svg" id="{sid}-cursor" viewBox="0 0 32 32" fill="none">
                      <path d="M6 3 L26 15 L16 18 L12 28 Z" fill="#1E1D1B" stroke="#FFFFFF" stroke-width="2.2" stroke-linejoin="round"/>
                    </svg>
                  </div>
                </section>
                """
            )
            anim_specs.append({"id": sid, "type": "outro", "start": start_t, "dur": dur, "isOutro": True})
            continue

        ch_num, ch_label = _extract_chapter(sc, idx, n_scenes)
        chapter_changed = (idx == 0) or (ch_num != prev_ch_num)
        prev_ch_num = ch_num
        events = [(0.01, "swoosh", 0.42)] if chapter_changed else [(0.01, "pop_soft", 0.24)]

        slugs = _guess_brand_slugs(storyboard, sc, max_logos=3)
        slug = slugs[0] if slugs else ""
        logo_uri = _uri(logo_cache.get(slug)) if slug else ""
        hook_logo_uris = [_uri(logo_cache.get(s_item)) for s_item in slugs if _uri(logo_cache.get(s_item))]
        title_html = _render_title_html(sc)
        body_html = ""
        spec: dict[str, Any] = {
            "id": sid,
            "type": sc.type,
            "start": start_t,
            "dur": dur,
            "chNum": ch_num,
            "chLabel": ch_label,
            "chChanged": chapter_changed,
            "items": [],
        }

        if sc.type == "hook":
            hook_ico_slug = _pick_icon_slug(str(sc.data.get("icon") or ""), storyboard.topic, sc.display)
            hook_ico_uri = get_icon_uri(hook_ico_slug, TERRACOTTA_HEX)
            user_hook_ic = pick_asset_uri(sc.data.get("left_icon_index") or sc.data.get("icon_index"), icon_uris)
            hook_shot = pick_asset_uri(sc.data.get("screenshot_index"), screenshot_uris)
            use_multi_row = not user_hook_ic and len(hook_logo_uris) >= 2
            if use_multi_row:
                tiles_inner = "".join(
                    f'<div class="app-tile app-tile-multi"><img src="{html.escape(u)}" class="tile-logo" alt="" /></div>'
                    for u in hook_logo_uris[:3]
                )
                tile_block_html = f'<div class="app-tile-row anim-item" id="{sid}-tile">{tiles_inner}</div>'
            else:
                if user_hook_ic:
                    tile_inner = f'<img src="{html.escape(user_hook_ic)}" class="tile-logo" alt="" />'
                elif logo_uri:
                    tile_inner = f'<img src="{html.escape(logo_uri)}" class="tile-logo" alt="" />'
                elif hook_ico_uri:
                    tile_inner = f'<div class="tile-tint"><img src="{html.escape(hook_ico_uri)}" class="tile-ico" alt="" /></div>'
                else:
                    lbl = html.escape(str(slug or sc.data.get("mascot_label") or "IA")[:4].upper())
                    tile_inner = f'<div class="tile-dark">{lbl}</div>'
                tile_block_html = f'<div class="app-tile anim-item" id="{sid}-tile">{tile_inner}</div>'

            badge_txt = html.escape(_smart_truncate(str(sc.data.get("badge_text") or "L'ESSENTIEL"), 24))
            sub_txt = html.escape(_smart_truncate(str(sc.data.get("hook_sub") or sc.data.get("hook_question") or storyboard.topic), 64))
            sub_user_ic = pick_asset_uri(sc.data.get("icon_index"), icon_uris)
            sub_ico_uri = sub_user_ic or get_icon_uri(_pick_icon_slug(str(sc.data.get("icon") or ""), sub_txt, ""), BLUE_HEX)
            t_tile = round(_snap_to_word(0.08, words, 0.18), 4)
            t_badge = round(_snap_to_word(0.28, words), 4)
            t_ctx = round(_snap_to_word(min(max(0.85, dur * 0.36), max(0.95, dur - 1.4)), words), 4)
            events.extend([(t_tile, "ui_pop", 0.48), (t_badge, "ding", 0.44), (t_ctx, "ui_click", 0.40)])
            spec["items"] = [
                {"el": f"{sid}-tile", "t": t_tile, "kind": "pop"},
                {"el": f"{sid}-badge", "t": t_badge, "kind": "pop"},
                {"el": f"{sid}-ctx", "t": t_ctx, "kind": "card"},
            ]
            ctx_card_html = (
                f'<div class="shot-card anim-item" id="{sid}-ctx"><img src="{html.escape(hook_shot)}" class="shot-img" alt=""/></div>'
                if hook_shot
                else f'<div class="ui-card anim-item" id="{sid}-ctx">{_icon_img_or_glyph(sub_ico_uri, "•", "rgba(68,108,179,0.14)", BLUE_HEX)}<div class="card-txt"><div class="card-t">{sub_txt}</div></div></div>'
            )
            body_html = f"""
              <div class="hook-wrap">
                {tile_block_html}
                <div class="pill-badge anim-item" id="{sid}-badge">{badge_txt}</div>
                {ctx_card_html}
              </div>
            """

        elif sc.type == "window" or (sc.data.get("screenshot_index") is not None and screenshot_uris):
            panels = sc.data.get("panels") if isinstance(sc.data.get("panels"), list) and sc.data.get("panels") else None
            p0 = panels[0] if panels and isinstance(panels[0], dict) else sc.data
            shot_u = pick_asset_uri(p0.get("screenshot_index"), screenshot_uris)
            ic_u = pick_asset_uri(p0.get("icon_index"), icon_uris)
            win_title = html.escape(_smart_truncate(str(p0.get("title") or sc.data.get("window_title") or sc.kicker or storyboard.topic), 36))
            badge_w = html.escape(_smart_truncate(str(p0.get("badge_text") or sc.data.get("badge_text") or ""), 30))
            t_w = round(_snap_to_word(0.14, words), 4)
            t_b = round(_snap_to_word(max(0.65, min(dur - 1.0, dur * 0.48)), words), 4)
            events.extend([(t_w, "ui_pop", 0.48), (t_b, "ui_click", 0.42)])
            spec["items"] = [{"el": f"{sid}-win", "t": t_w, "kind": "card"}]
            badge_div = ""
            if badge_w:
                spec["items"].append({"el": f"{sid}-wbdg", "t": t_b, "kind": "pop"})
                badge_div = f'<div class="sage-pill anim-item" id="{sid}-wbdg">{badge_w}</div>'
            ic_chip = f'<img src="{html.escape(ic_u)}" style="width:28px;height:28px;object-fit:contain;" alt=""/>' if ic_u else ""
            if shot_u:
                win_body = f'<img src="{html.escape(shot_u)}" class="win-shot-img" alt=""/>'
            else:
                p_sub = html.escape(_smart_truncate(str(p0.get("subtitle") or sc.display), 72))
                win_body = f'<div class="win-showcase">{f"<img src={chr(34)}{html.escape(ic_u)}{chr(34)} class={chr(34)}win-ic-lg{chr(34)} alt={chr(34)}{chr(34)}/>" if ic_u else ""}<div class="card-t">{win_title}</div><div class="card-s">{p_sub}</div></div>'
            body_html = f"""
              <div class="hook-wrap">
                <div class="win-card anim-item" id="{sid}-win">
                  <div class="win-bar"><span class="dot r"></span><span class="dot y"></span><span class="dot g"></span>{ic_chip}<span class="win-title">{win_title}</span></div>
                  <div class="win-stage">{win_body}</div>
                </div>
                {badge_div}
              </div>
            """

        elif sc.type == "cards4":
            raw_items = sc.data.get("items") or []
            accents = [
                ("rgba(200,109,81,0.14)", TERRACOTTA_HEX),
                ("rgba(68,108,179,0.14)", BLUE_HEX),
                ("rgba(46,107,68,0.14)", SAGE_HEX),
                ("rgba(115,108,98,0.14)", MUTED_HEX),
            ]
            n_items = max(1, min(4, len(raw_items)))
            max_rev = max(0.85, min(dur - 1.5, dur * 0.56))
            cards_markup: list[str] = []
            for i, it in enumerate(raw_items[:4]):
                if isinstance(it, dict):
                    t_txt = str(it.get("title") or it.get("label") or f"Point {i + 1}")
                    s_txt = str(it.get("subtitle") or it.get("sub") or "")
                    exp_ico = str(it.get("icon") or "")
                    u_ic_idx = it.get("user_icon_index") if it.get("user_icon_index") is not None else it.get("icon_index")
                else:
                    t_txt, s_txt, exp_ico, u_ic_idx = str(it), "", "", None
                bg_rgba, col_hex = accents[i % len(accents)]
                ico_uri = pick_asset_uri(u_ic_idx, icon_uris) or get_icon_uri(_pick_icon_slug(exp_ico, t_txt, s_txt), col_hex)
                base_t = 0.20 if n_items == 1 else (0.20 + i * (max_rev - 0.20) / (n_items - 1))
                t_in = round(_snap_to_word(base_t, words), 4)
                events.append((t_in, "ui_pop" if i % 2 == 0 else "ui_click", 0.46))
                el_id = f"{sid}-c{i}"
                spec["items"].append({"el": el_id, "t": t_in, "kind": "card_hl", "color": col_hex})
                sub_div = f'<div class="card-s">{html.escape(_smart_truncate(s_txt, 82))}</div>' if s_txt.strip() else ""
                cards_markup.append(
                    f"""
                    <div class="ui-card anim-item" id="{el_id}">
                      {_icon_img_or_glyph(ico_uri, str(i + 1), bg_rgba, col_hex)}
                      <div class="card-txt">
                        <div class="card-t">{html.escape(_smart_truncate(t_txt, 46))}</div>
                        {sub_div}
                      </div>
                    </div>
                    """
                )
            body_html = f'<div class="card-stack">{"".join(cards_markup)}</div>'

        elif sc.type == "levels":
            raw_items = sc.data.get("items") or []
            accents = [
                ("rgba(68,108,179,0.14)", BLUE_HEX),
                ("rgba(46,107,68,0.14)", SAGE_HEX),
                ("rgba(200,109,81,0.14)", TERRACOTTA_HEX),
                ("rgba(115,108,98,0.14)", MUTED_HEX),
            ]
            n_items = max(1, min(4, len(raw_items)))
            max_rev = max(0.85, min(dur - 1.5, dur * 0.56))
            steps_markup: list[str] = []
            for i, it in enumerate(raw_items[:4]):
                if isinstance(it, dict):
                    t_txt = str(it.get("title") or it.get("label") or f"Étape {i + 1}")
                    s_txt = str(it.get("subtitle") or it.get("sub") or "")
                    exp_ico = str(it.get("icon") or "")
                    u_ic_idx = it.get("user_icon_index") if it.get("user_icon_index") is not None else it.get("icon_index")
                    frac = max(0.12, min(1.0, _safe_float(it.get("fraction"), 0.3 + i * 0.22) or (0.3 + i * 0.22)))
                else:
                    t_txt, s_txt, exp_ico, u_ic_idx, frac = str(it), "", "", None, min(1.0, 0.35 + i * 0.2)
                bg_rgba, col_hex = accents[i % len(accents)]
                ico_uri = pick_asset_uri(u_ic_idx, icon_uris) or get_icon_uri(_pick_icon_slug(exp_ico, t_txt, s_txt), col_hex)
                base_t = 0.20 if n_items == 1 else (0.20 + i * (max_rev - 0.20) / (n_items - 1))
                t_in = round(_snap_to_word(base_t, words), 4)
                events.append((t_in, "ui_click" if i < n_items - 1 else "ding", 0.46))
                el_id = f"{sid}-lvl{i}"
                bar_id = f"{sid}-lbar{i}"
                spec["items"].append({"el": el_id, "bar": bar_id, "frac": round(frac, 3), "t": t_in, "kind": "level"})
                pct_str = f"{int(round(frac * 100))} %"
                sub_div = f'<div class="card-s">{html.escape(_smart_truncate(s_txt, 54))}</div>' if s_txt.strip() else ""
                steps_markup.append(
                    f"""
                    <div class="lvl-card anim-item" id="{el_id}">
                      {_icon_img_or_glyph(ico_uri, str(i + 1), bg_rgba, col_hex)}
                      <div class="lvl-body">
                        <div class="lvl-head">
                          <span class="card-t">{html.escape(_smart_truncate(t_txt, 34))}</span>
                          <span class="lvl-pct" style="color:{col_hex}">{pct_str}</span>
                        </div>
                        {sub_div}
                        <div class="prog-track"><div class="prog-fill" id="{bar_id}" style="background:{col_hex}"></div></div>
                      </div>
                    </div>
                    """
                )
            stamp_txt = str(sc.data.get("stamp_text") or "").strip()
            stamp_html = ""
            if stamp_txt and n_items <= 3:
                t_st = round(_snap_to_word(min(dur - 1.0, max(max_rev + 0.30, dur * 0.68)), words), 4)
                events.append((t_st, "ui_pop", 0.42))
                spec["items"].append({"el": f"{sid}-stamp", "t": t_st, "kind": "pop"})
                stamp_html = f'<div class="sage-pill anim-item" id="{sid}-stamp">{html.escape(_smart_truncate(stamp_txt.upper(), 22))}</div>'
            spec["rail"] = f"{sid}-rail"
            body_html = f"""
              <div class="lvl-wrap">
                <div class="lvl-rail" id="{sid}-rail"></div>
                <div class="card-stack">{"".join(steps_markup)}</div>
                {stamp_html}
              </div>
            """

        elif sc.type == "checklist":
            rows = [str(r) for r in (sc.data.get("rows") or [])]
            query = _smart_truncate(str(sc.data.get("search_query") or sc.data.get("card_title") or storyboard.topic), 42)
            type_end = round(min(1.35, max(0.80, dur * 0.28)), 4)
            events.extend([(0.12, "typing", 0.50), (type_end + 0.04, "ui_click", 0.46)])
            spec["search"] = {"el": f"{sid}-sbar", "textEl": f"{sid}-stext", "ripple": f"{sid}-ripple", "cursor": f"{sid}-cur", "query": query, "tEnd": type_end}

            n_rows = max(1, min(3, len(rows)))
            t0 = type_end + 0.18
            t1 = max(t0 + 0.3, min(dur - 1.2, dur * 0.66))
            chk_cards: list[str] = []
            for i, r in enumerate(rows[:3]):
                base_t = t0 if n_rows == 1 else (t0 + i * (t1 - t0) / (n_rows - 1))
                t_in = round(_snap_to_word(base_t, words), 4)
                events.append((t_in, "ui_pop", 0.48))
                el_id = f"{sid}-chk{i}"
                path_id = f"{sid}-chkpath{i}"
                spec["items"].append({"el": el_id, "path": path_id, "t": t_in, "kind": "check"})
                chk_cards.append(
                    f"""
                    <div class="ui-card anim-item" id="{el_id}">
                      <div class="ico-box" style="background:rgba(46,107,68,0.14)">
                        <svg class="chk-svg" viewBox="0 0 28 28" fill="none">
                          <path id="{path_id}" class="chk-path" d="M6 14.5 L11.5 20 L22 9" stroke="{SAGE_HEX}" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>
                        </svg>
                      </div>
                      <div class="card-txt"><div class="card-t">{html.escape(_smart_truncate(r, 64))}</div></div>
                    </div>
                    """
                )
            body_html = f"""
              <div class="chk-wrap">
                <div class="search-bar" id="{sid}-sbar">
                  <svg class="search-ico" viewBox="0 0 24 24" fill="none">
                    <circle cx="11" cy="11" r="7" stroke="#8A8277" stroke-width="2.4"/>
                    <path d="M16.5 16.5 L21 21" stroke="#8A8277" stroke-width="2.4" stroke-linecap="round"/>
                  </svg>
                  <span class="search-txt" id="{sid}-stext"></span><span class="search-caret"></span>
                  <div class="search-ripple" id="{sid}-ripple"></div>
                </div>
                <svg class="cursor-svg chk-cursor" id="{sid}-cur" viewBox="0 0 32 32" fill="none">
                  <path d="M6 3 L26 15 L16 18 L12 28 Z" fill="#1E1D1B" stroke="#FFFFFF" stroke-width="2.2" stroke-linejoin="round"/>
                </svg>
                <div class="card-stack">{"".join(chk_cards)}</div>
              </div>
            """

        elif sc.type == "ranking_bars":
            raw_rows = sc.data.get("rows") or sc.data.get("items") or []
            norm_items: list[dict[str, Any]] = []
            vals = [v for v in (_safe_float(it.get("value")) for it in raw_rows if isinstance(it, dict)) if v is not None]
            max_v = max(vals) if vals else 100.0
            for i_r, it in enumerate(raw_rows[:4]):
                if not isinstance(it, dict):
                    continue
                lbl = str(it.get("label") or it.get("title") or f"Option {i_r + 1}").strip()
                unit = str(it.get("unit") or "%").strip()
                num_v = _safe_float(it.get("value"))
                num_f = _safe_float(it.get("fraction"))
                if num_v is not None:
                    denom = 100.0 if ("%" in unit and max_v <= 100.0) else max(max_v, 1.0)
                    frac = max(0.10, min(1.0, num_v / denom))
                    v_txt = str(int(num_v)) if abs(num_v - round(num_v)) < 1e-6 else f"{num_v:.1f}"
                    sub = f"{v_txt} {unit}" if unit and not unit.startswith(" ") else f"{v_txt}{unit}"
                else:
                    frac = max(0.10, min(1.0, num_f if num_f is not None else 0.75))
                    sub = str(it.get("sub") or it.get("subtitle") or it.get("value") or "")
                norm_items.append({"label": lbl, "sub": sub.strip(), "frac": round(frac, 3), "hl": bool(it.get("highlight", i_r == 0))})
            if not norm_items:
                norm_items = [{"label": sc.kicker or "IMPACT", "sub": "80 %", "frac": 0.8, "hl": True}]

            badge_txt = str(sc.data.get("badge_text") or "").strip()
            badge_div = f'<div class="sage-chip">{html.escape(_smart_truncate(badge_txt.upper(), 24))}</div>' if badge_txt else ""
            cols = [TERRACOTTA_HEX, BLUE_HEX, SAGE_HEX, MUTED_HEX]
            bars_html: list[str] = []
            fill_end = min(dur - 1.1, max(1.4, dur * 0.58))
            n_b = len(norm_items)
            for bi, item in enumerate(norm_items):
                col = TERRACOTTA_HEX if item["hl"] else cols[(bi + 1) % len(cols)]
                bt = round(_snap_to_word(0.18 + bi * ((fill_end - 0.18) / max(1, n_b)), words), 4)
                events.append((bt, "ui_pop" if bi == 0 else "ui_click", 0.46))
                b_id = f"{sid}-rbar{bi}"
                spec["items"].append({"el": b_id, "frac": item["frac"], "t": bt, "kind": "bar"})
                sub_col = TERRACOTTA_HEX if item["hl"] else MUTED_HEX
                bars_html.append(
                    f"""
                    <div class="rank-row">
                      <div class="rank-head">
                        <span class="rank-lbl">{html.escape(_smart_truncate(item["label"], 26))}</span>
                        <span class="rank-val" style="color:{sub_col}">{html.escape(_smart_truncate(item["sub"], 18))}</span>
                      </div>
                      <div class="rank-track"><div class="rank-fill" id="{b_id}" style="background:{col}"></div></div>
                    </div>
                    """
                )
            spec["cardEl"] = f"{sid}-rcard"
            body_html = f'<div class="white-panel anim-item" id="{sid}-rcard">{badge_div}{"".join(bars_html)}</div>'

        elif sc.type in ("versus", "limitation"):
            good_lbl = str(sc.data.get("good_label") or "").strip()
            bad_lbl = str(sc.data.get("bad_label") or "").strip()
            struck_lbl = str(sc.data.get("struck_label") or "").strip()
            lim_title = str(sc.data.get("card_title") or "").strip()
            if sc.type == "limitation" and (struck_lbl or lim_title) and not (good_lbl or bad_lbl):
                badge_txt = html.escape(_smart_truncate(struck_lbl or str(sc.data.get("badge_text") or "ATTENTION"), 30))
                sub_t = html.escape(_smart_truncate(str(sc.data.get("card_sub") or sc.display), 68))
                ic_lim = pick_asset_uri(sc.data.get("icon_index"), icon_uris) or get_icon_uri("shield", TERRACOTTA_HEX)
                t_c = round(_snap_to_word(0.24, words), 4)
                events.extend([(t_c, "ui_pop", 0.48), (round(t_c + 0.12, 4), "glitch", 0.30)])
                spec["items"] = [
                    {"el": f"{sid}-att", "t": 0.12, "kind": "pop"},
                    {"el": f"{sid}-cmpb", "t": t_c, "kind": "shake_card"},
                ]
                body_html = f"""
                  <div class="card-stack cmp-stack">
                    <div class="pill-badge anim-item" id="{sid}-att">{badge_txt}</div>
                    <div class="cmp-card anim-item" id="{sid}-cmpb">
                      {_icon_img_or_glyph(ic_lim, "!", "rgba(200,109,81,0.15)", TERRACOTTA_HEX)}
                      <div class="card-txt">
                        <div class="card-t">{html.escape(_smart_truncate(lim_title or sc.kicker, 42))}</div>
                        <div class="card-s">{sub_t}</div>
                      </div>
                    </div>
                  </div>
                """
            elif sc.type == "limitation" and (good_lbl or bad_lbl):
                badge_txt = html.escape(_smart_truncate(str(sc.data.get("badge_text") or "ATTENTION"), 22).upper())
                ico_good = get_icon_uri("check", SAGE_HEX)
                ico_bad = get_icon_uri("shield", TERRACOTTA_HEX)
                t_g = round(_snap_to_word(0.24, words), 4)
                t_b = round(_snap_to_word(max(0.85, min(dur - 1.3, dur * 0.46)), words), 4)
                spec["items"].append({"el": f"{sid}-att", "t": 0.12, "kind": "pop"})
                cards_cmp: list[str] = [f'<div class="pill-badge anim-item" id="{sid}-att">{badge_txt}</div>']
                if good_lbl:
                    g_val = html.escape(_smart_truncate(str(sc.data.get("good_value") or "PROTÉGÉ"), 18).upper())
                    events.append((t_g, "ui_pop", 0.48))
                    spec["items"].append({"el": f"{sid}-cmpg", "t": t_g, "kind": "card"})
                    cards_cmp.append(
                        f"""
                        <div class="cmp-card anim-item" id="{sid}-cmpg">
                          {_icon_img_or_glyph(ico_good, "✓", "rgba(46,107,68,0.14)", SAGE_HEX)}
                          <div class="card-txt">
                            <div class="cmp-tag" style="background:#DFECE0;color:{SAGE_HEX}">{g_val}</div>
                            <div class="card-t">{html.escape(_smart_truncate(good_lbl, 68))}</div>
                          </div>
                        </div>
                        """
                    )
                if bad_lbl:
                    b_val = html.escape(_smart_truncate(str(sc.data.get("bad_value") or "RISQUE"), 18).upper())
                    events.extend([(t_b, "glitch", 0.34), (t_b + 0.05, "ui_click", 0.44)])
                    spec["items"].append({"el": f"{sid}-cmpb", "t": t_b, "kind": "shake_card"})
                    cards_cmp.append(
                        f"""
                        <div class="cmp-card anim-item" id="{sid}-cmpb">
                          {_icon_img_or_glyph(ico_bad, "!", "rgba(200,109,81,0.15)", TERRACOTTA_HEX)}
                          <div class="card-txt">
                            <div class="cmp-tag" style="background:#F8E4DE;color:{TERRACOTTA_HEX}">{b_val}</div>
                            <div class="card-t">{html.escape(_smart_truncate(bad_lbl, 68))}</div>
                          </div>
                        </div>
                        """
                    )
                body_html = f'<div class="card-stack cmp-stack">{"".join(cards_cmp)}</div>'
            else:
                rows = [str(r) for r in (sc.data.get("rows") or []) if str(r).strip()]
                if not rows:
                    left_t = str(sc.data.get("left_title") or "").strip()
                    right_t = str(sc.data.get("right_title") or "").strip()
                    if left_t or right_t:
                        rows = [
                            f"{left_t} : {sc.data.get('left_value', '')}{sc.data.get('left_unit', '')}".strip(),
                            f"{right_t} : {sc.data.get('right_value', '')}{sc.data.get('right_unit', '')}".strip(),
                        ]
                        if sc.data.get("footer_text"):
                            rows.append(str(sc.data["footer_text"]))
                    elif sc.data.get("body"):
                        rows = [str(sc.data.get("body"))]
                    else:
                        rows = [sc.display]
                term_title = html.escape(_smart_truncate(str(sc.data.get("card_title") or sc.data.get("title") or "terminal — actu-tech"), 36))
                t_term = round(_snap_to_word(0.16, words), 4)
                t_mid = round(_snap_to_word(max(0.85, dur * 0.46), words), 4)
                events.extend([(t_term, "typing", 0.48), (t_mid, "ui_pop", 0.44)])
                spec["items"].append({"el": f"{sid}-term", "t": t_term, "kind": "card"})
                term_rows: list[str] = []
                for ri, r in enumerate(rows[:4]):
                    rt = round(_snap_to_word(0.26 + ri * 0.34, words), 4)
                    spec["items"].append({"el": f"{sid}-tr{ri}", "t": rt, "kind": "row"})
                    prompt_col = TERRACOTTA_HEX if ri == 0 else "#78C891"
                    term_rows.append(
                        f'<div class="term-row anim-item" id="{sid}-tr{ri}"><span style="color:{prompt_col}">&gt;</span><span>{html.escape(r)}</span></div>'
                    )
                body_html = f"""
                  <div class="term-card anim-item" id="{sid}-term">
                    <div class="term-top">
                      <span class="dot r"></span><span class="dot y"></span><span class="dot g"></span>
                      <span class="term-title">{term_title}</span>
                    </div>
                    <div class="term-body">{"".join(term_rows)}</div>
                  </div>
                """

        elif sc.type == "big_stat":
            val_s = html.escape(format_stat_value(sc.data, sc.kicker or "0"))
            lbl = html.escape(_smart_truncate(str(sc.data.get("card_label") or sc.kicker or "CHIFFRE CLÉ"), 42))
            foot = html.escape(_smart_truncate(str(sc.data.get("footer_text") or ""), 46))
            badge = html.escape(_smart_truncate(str(sc.data.get("badge_text") or ""), 26))
            stat_ic = pick_asset_uri(sc.data.get("icon_index"), icon_uris)
            ic_html = f'<img src="{html.escape(stat_ic)}" style="width:68px;height:68px;object-fit:contain;" alt=""/>' if stat_ic else ""
            t_stat = round(_snap_to_word(0.16, words), 4)
            t_mid = round(_snap_to_word(max(0.8, dur * 0.45), words), 4)
            events.extend([(t_stat, "ding", 0.50), (t_mid, "ui_pop", 0.44)])
            spec["items"].append({"el": f"{sid}-stat", "t": t_stat, "kind": "pop"})
            foot_html = f'<div class="sage-chip">{badge}</div>' if badge else (f'<div class="stat-foot">{foot}</div>' if foot else "")
            body_html = f"""
              <div class="white-panel stat-panel anim-item" id="{sid}-stat">
                {ic_html}
                <div class="stat-val">{val_s}</div>
                <div class="stat-lbl">{lbl}</div>
                {foot_html}
              </div>
            """

        else:  # callout or fallback
            callout_ico_slug = _pick_icon_slug(str(sc.data.get("icon") or ""), storyboard.topic, sc.display)
            c_ico_uri = get_icon_uri(callout_ico_slug, BLUE_HEX)
            flow_icons = sc.data.get("flow_icons") if isinstance(sc.data.get("flow_icons"), list) else []
            c_user_ic = pick_asset_uri(sc.data.get("icon_index") or (flow_icons[0] if flow_icons else None), icon_uris)
            if c_user_ic:
                tile_inner = f'<img src="{html.escape(c_user_ic)}" class="tile-logo" alt="" />'
            elif logo_uri:
                tile_inner = f'<img src="{html.escape(logo_uri)}" class="tile-logo" alt="" />'
            elif c_ico_uri:
                tile_inner = f'<div class="tile-tint blue"><img src="{html.escape(c_ico_uri)}" class="tile-ico" alt="" /></div>'
            else:
                tile_inner = f'<div class="tile-dark">{html.escape((slug or "TECH")[:4].upper())}</div>'

            line1 = str(sc.data.get("line1") or sc.data.get("card_title") or sc.data.get("flow_center") or "").strip()
            line2 = str(sc.data.get("line2") or sc.data.get("flow_result") or sc.data.get("badge_text") or "").strip()
            spec["items"].append({"el": f"{sid}-ctile", "t": 0.08, "kind": "pop"})
            tip_cards: list[str] = []
            if line1 or line2:
                if line1:
                    t1 = round(_snap_to_word(0.24, words), 4)
                    events.append((t1, "ui_pop", 0.48))
                    spec["items"].append({"el": f"{sid}-tip1", "t": t1, "kind": "card"})
                    tip_cards.append(
                        f'<div class="ui-card anim-item" id="{sid}-tip1">{_icon_img_or_glyph(get_icon_uri("check", SAGE_HEX), "1", "rgba(46,107,68,0.14)", SAGE_HEX)}<div class="card-txt"><div class="card-t">{html.escape(_smart_truncate(line1, 60))}</div></div></div>'
                    )
                if line2:
                    t2 = round(_snap_to_word(max(0.85, min(dur - 1.2, dur * 0.46)), words), 4)
                    events.append((t2, "ding", 0.48))
                    spec["items"].append({"el": f"{sid}-tip2", "t": t2, "kind": "card"})
                    tip_cards.append(
                        f'<div class="ui-card anim-item" id="{sid}-tip2">{_icon_img_or_glyph(get_icon_uri("rocket", TERRACOTTA_HEX), "2", "rgba(200,109,81,0.14)", TERRACOTTA_HEX)}<div class="card-txt"><div class="card-t">{html.escape(_smart_truncate(line2, 60))}</div></div></div>'
                    )
            else:
                t_b = round(_snap_to_word(0.22, words), 4)
                events.extend([(t_b, "ui_pop", 0.48), (_snap_to_word(max(0.85, dur * 0.48), words), "ding", 0.44)])
                spec["items"].append({"el": f"{sid}-tip1", "t": t_b, "kind": "card"})
                tip_cards.append(
                    f'<div class="white-panel anim-item" id="{sid}-tip1"><div class="card-t" style="text-align:center">{html.escape(_smart_truncate(str(sc.data.get("body") or sc.display), 96))}</div></div>'
                )
            body_html = f'<div class="hook-wrap"><div class="app-tile anim-item" id="{sid}-ctile">{tile_inner}</div><div class="card-stack">{"".join(tip_cards)}</div></div>'

        scene_events[sid] = events
        anim_specs.append(spec)
        scene_divs.append(
            f"""
            <section class="scene" id="scene-{sid}" data-sid="{sid}">
              {title_html}
              <div class="stage">{body_html}</div>
            </section>
            """
        )

    font_css = (
        f"@font-face {{ font-family: 'InterHF'; src: url('{font_inter}') format('truetype'); font-weight: 100 900; font-display: block; }}"
        if font_inter
        else ""
    )
    total_dur = round(sum(float(e["D"]) for e in timeline), 4)

    html_doc = f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=720, height=1280, initial-scale=1.0" />
<style>
{font_css}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{
  width: 720px; height: 1280px; overflow: hidden;
  font-family: 'InterHF', 'Inter', 'DejaVu Sans', system-ui, sans-serif;
  background: #F2EAE0; color: #1A1918;
  -webkit-font-smoothing: antialiased;
}}
#viewport {{
  position: relative; width: 720px; height: 1280px; overflow: hidden;
  background: radial-gradient(ellipse 90% 75% at 50% 42%, #F8F3EC 0%, #EFE4D6 55%, #E3D2BE 100%);
}}
.grid-bg {{
  position: absolute; inset: 0; pointer-events: none;
  background-image:
    linear-gradient(to right, rgba(115,108,98,0.065) 1px, transparent 1px),
    linear-gradient(to bottom, rgba(115,108,98,0.065) 1px, transparent 1px);
  background-size: 60px 60px;
}}
.ambient-orb {{
  position: absolute; width: 480px; height: 480px; left: 120px; top: 260px; border-radius: 50%;
  background: radial-gradient(circle, rgba(200,109,81,0.10) 0%, rgba(200,109,81,0) 70%);
  pointer-events: none;
}}
.top-chrome {{
  position: absolute; top: 0; left: 0; width: 720px; height: 92px;
  display: flex; align-items: center; justify-content: space-between; padding: 26px 42px 0;
  z-index: 20;
}}
.top-prism {{ width: 52px; height: 32px; }}
.top-brand {{ font-size: 16px; font-weight: 700; letter-spacing: 0.24em; color: rgba(26,25,24,0.68); }}
.chapter-pill {{
  position: absolute; top: 108px; left: 50%; transform: translateX(-50%);
  display: inline-flex; align-items: center; gap: 12px;
  background: #FFFFFF; padding: 8px 20px 8px 10px; border-radius: 26px;
  box-shadow: 0 8px 22px rgba(38,28,18,0.09); z-index: 20; white-space: nowrap;
}}
.ch-num {{
  width: 30px; height: 30px; border-radius: 9px; background: #1E1D1B; color: #FFFFFF;
  display: flex; align-items: center; justify-content: center; font-size: 18px; font-weight: 800;
}}
.ch-lbl {{ font-size: 21px; font-weight: 700; color: #1A1918; }}

.scene {{
  position: absolute; inset: 0; opacity: 0; pointer-events: none;
  padding: 176px 56px 260px; display: flex; flex-direction: column; align-items: center;
}}
.scene-outro {{ padding-top: 290px; }}
.scene-title {{
  text-align: center; font-weight: 800; line-height: 1.14; letter-spacing: -0.02em;
  margin-bottom: 28px; width: 100%;
}}
.title-line {{ display: block; }}
.t-ink {{ color: #1A1918; }}
.t-red {{ color: #C86D51; }}
.stage {{
  width: 100%; flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: flex-start;
  padding-top: 12px;
}}

.hook-wrap {{ width: 100%; display: flex; flex-direction: column; align-items: center; gap: 24px; padding-top: 10px; }}
.app-tile {{
  width: 156px; height: 156px; border-radius: 34px; background: #FFFFFF;
  box-shadow: 0 18px 40px rgba(38,28,18,0.14);
  display: flex; align-items: center; justify-content: center; padding: 24px;
}}
.app-tile-row {{ display: flex; align-items: center; justify-content: center; gap: 20px; }}
.app-tile-multi {{ width: 124px; height: 124px; border-radius: 28px; padding: 18px; }}
.tile-logo {{ width: 104px; height: 104px; object-fit: contain; border-radius: 20px; }}
.app-tile-multi .tile-logo {{ width: 76px; height: 76px; border-radius: 16px; }}
.tile-tint {{
  width: 112px; height: 112px; border-radius: 26px; background: rgba(200,109,81,0.13);
  display: flex; align-items: center; justify-content: center;
}}
.tile-tint.blue {{ background: rgba(68,108,179,0.13); }}
.tile-ico {{ width: 64px; height: 64px; object-fit: contain; }}
.tile-dark {{
  width: 112px; height: 112px; border-radius: 26px; background: #1E1D1B; color: #FFFFFF;
  display: flex; align-items: center; justify-content: center; font-size: 32px; font-weight: 800;
}}
.pill-badge {{
  background: #FFFFFF; color: #C86D51; padding: 12px 34px; border-radius: 28px;
  font-size: 20px; font-weight: 800; letter-spacing: 0.04em;
  box-shadow: 0 10px 24px rgba(38,28,18,0.10);
}}

.card-stack {{ width: 608px; display: flex; flex-direction: column; gap: 16px; position: relative; z-index: 2; }}
.ui-card {{
  width: 608px; min-height: 114px; background: #FFFFFF; border-radius: 22px;
  padding: 18px 22px; display: flex; align-items: center; gap: 18px;
  box-shadow: 0 12px 28px rgba(38,28,18,0.10);
  border: 2px solid rgba(255,255,255,0.8);
}}
.ico-box {{
  width: 72px; height: 72px; min-width: 72px; border-radius: 18px;
  display: flex; align-items: center; justify-content: center;
}}
.ico-img {{ width: 46px; height: 46px; object-fit: contain; }}
.shot-card {{
  width: 608px; background: #FFFFFF; border-radius: 22px; padding: 10px;
  box-shadow: 0 14px 32px rgba(38,28,18,0.12); overflow: hidden;
}}
.shot-img {{ width: 100%; height: 310px; object-fit: cover; border-radius: 14px; display: block; }}
.win-card {{
  width: 608px; background: #FFFFFF; border-radius: 22px; overflow: hidden;
  box-shadow: 0 16px 36px rgba(38,28,18,0.14); border: 1.5px solid rgba(38,28,18,0.08);
}}
.win-bar {{
  height: 46px; padding: 0 18px; display: flex; align-items: center; gap: 9px;
  background: #FAF7F2; border-bottom: 1px solid rgba(38,28,18,0.08);
}}
.win-title {{ font-size: 17px; font-weight: 700; color: #3A352E; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.win-stage {{ width: 608px; height: 344px; overflow: hidden; background: #FFFFFF; display: flex; align-items: center; justify-content: center; }}
.win-shot-img {{ width: 100%; height: 100%; object-fit: cover; transform: scale(1.05); display: block; }}
.win-showcase {{ padding: 28px 34px; display: flex; flex-direction: column; align-items: center; gap: 14px; text-align: center; }}
.win-ic-lg {{ width: 88px; height: 88px; object-fit: contain; }}
.ico-glyph {{ font-size: 28px; font-weight: 800; }}
.card-txt {{ flex: 1; display: flex; flex-direction: column; gap: 4px; }}
.card-t {{ font-size: 24px; font-weight: 800; color: #1A1918; line-height: 1.22; }}
.card-s {{ font-size: 19px; font-weight: 500; color: #736C62; line-height: 1.28; }}

.lvl-wrap {{ position: relative; width: 608px; display: flex; flex-direction: column; align-items: center; gap: 18px; }}
.lvl-rail {{
  position: absolute; left: 57px; top: 44px; bottom: 72px; width: 4px; border-radius: 2px;
  background: linear-gradient(to bottom, rgba(68,108,179,0.35), rgba(46,107,68,0.45), rgba(200,109,81,0.45));
  transform-origin: top center; z-index: 1;
}}
.lvl-card {{
  width: 608px; background: #FFFFFF; border-radius: 22px; padding: 16px 22px;
  display: flex; align-items: center; gap: 18px;
  box-shadow: 0 12px 26px rgba(38,28,18,0.10);
}}
.lvl-body {{ flex: 1; display: flex; flex-direction: column; gap: 6px; }}
.lvl-head {{ display: flex; align-items: center; justify-content: space-between; gap: 12px; }}
.lvl-pct {{ font-size: 19px; font-weight: 800; white-space: nowrap; }}
.prog-track {{ width: 100%; height: 11px; border-radius: 6px; background: #ECE6DE; overflow: hidden; margin-top: 2px; }}
.prog-fill {{ width: 100%; height: 100%; border-radius: 6px; transform-origin: left center; transform: scaleX(0); }}
.sage-pill {{
  background: #DFECE0; color: #2E6B44; padding: 10px 28px; border-radius: 24px;
  font-size: 19px; font-weight: 800; letter-spacing: 0.03em; box-shadow: 0 8px 18px rgba(38,28,18,0.08);
}}

.chk-wrap {{ position: relative; width: 608px; display: flex; flex-direction: column; gap: 20px; }}
.search-bar {{
  position: relative; width: 608px; height: 76px; border-radius: 38px; background: #1E1D1B;
  box-shadow: 0 14px 32px rgba(30,29,27,0.22);
  display: flex; align-items: center; padding: 0 28px; gap: 14px; overflow: hidden;
}}
.search-ico {{ width: 26px; height: 26px; flex-shrink: 0; }}
.search-txt {{ color: #FFFFFF; font-size: 24px; font-weight: 600; white-space: nowrap; }}
.search-caret {{ width: 3px; height: 28px; background: #C86D51; border-radius: 2px; margin-left: 2px; }}
.search-ripple {{
  position: absolute; left: 290px; top: 38px; width: 26px; height: 26px; border-radius: 50%;
  border: 3px solid rgba(200,109,81,0.75); transform: translate(-50%, -50%) scale(0); opacity: 0;
  pointer-events: none;
}}
.chk-svg {{ width: 34px; height: 34px; }}
.chk-path {{ stroke-dasharray: 36; stroke-dashoffset: 36; }}
.cursor-svg {{
  position: absolute; width: 34px; height: 34px; z-index: 30; pointer-events: none;
  filter: drop-shadow(0 6px 10px rgba(0,0,0,0.28)); opacity: 0;
}}
.chk-cursor {{ left: 320px; top: 44px; }}

.white-panel {{
  width: 608px; background: #FFFFFF; border-radius: 26px; padding: 28px 30px;
  box-shadow: 0 14px 34px rgba(38,28,18,0.11);
  display: flex; flex-direction: column; gap: 20px;
}}
.sage-chip {{
  align-self: flex-start; background: #DFECE0; color: #2E6B44;
  padding: 7px 18px; border-radius: 14px; font-size: 16px; font-weight: 800; letter-spacing: 0.04em;
}}
.rank-row {{ display: flex; flex-direction: column; gap: 8px; }}
.rank-head {{ display: flex; align-items: baseline; justify-content: space-between; gap: 12px; }}
.rank-lbl {{ font-size: 22px; font-weight: 800; color: #1A1918; }}
.rank-val {{ font-size: 21px; font-weight: 800; white-space: nowrap; }}
.rank-track {{ width: 100%; height: 20px; border-radius: 10px; background: #ECE6DE; overflow: hidden; }}
.rank-fill {{ width: 100%; height: 100%; border-radius: 10px; transform-origin: left center; transform: scaleX(0); }}

.cmp-stack {{ align-items: center; gap: 18px; }}
.cmp-card {{
  width: 608px; background: #FFFFFF; border-radius: 24px; padding: 22px 24px;
  display: flex; align-items: center; gap: 18px; box-shadow: 0 14px 32px rgba(38,28,18,0.11);
}}
.cmp-tag {{
  display: inline-block; align-self: flex-start; padding: 5px 14px; border-radius: 12px;
  font-size: 16px; font-weight: 800; letter-spacing: 0.03em; margin-bottom: 4px;
}}

.term-card {{
  width: 608px; background: #1E1D1B; border-radius: 24px; overflow: hidden;
  box-shadow: 0 18px 40px rgba(30,29,27,0.24);
}}
.term-top {{
  height: 52px; padding: 0 22px; display: flex; align-items: center; gap: 9px;
  border-bottom: 1px solid rgba(255,255,255,0.09);
}}
.dot {{ width: 12px; height: 12px; border-radius: 50%; display: inline-block; }}
.dot.r {{ background: #EC6A5E; }} .dot.y {{ background: #F4BF4F; }} .dot.g {{ background: #61C554; }}
.term-title {{ margin-left: 10px; color: #C3BEB6; font-size: 18px; font-weight: 700; }}
.term-body {{ padding: 24px 26px 28px; display: flex; flex-direction: column; gap: 14px; }}
.term-row {{ display: flex; gap: 12px; color: #F2EEE8; font-size: 21px; font-weight: 500; line-height: 1.38; }}

.stat-panel {{ align-items: center; text-align: center; padding: 34px 30px; gap: 12px; }}
.stat-val {{ font-size: 76px; font-weight: 900; color: #C86D51; line-height: 1.05; }}
.stat-lbl {{ font-size: 24px; font-weight: 800; color: #1A1918; }}
.stat-foot {{ font-size: 19px; font-weight: 500; color: #736C62; }}
.stat-panel .sage-chip {{ align-self: center; margin-top: 6px; }}

.outro-stack {{
  position: relative; width: 100%; display: flex; flex-direction: column; align-items: center; gap: 22px;
}}
.outro-brand {{ display: flex; flex-direction: column; align-items: center; gap: 14px; margin-bottom: 8px; }}
.outro-prism {{ width: 120px; height: 74px; }}
.prism-draw {{ stroke-dasharray: 130; stroke-dashoffset: 130; }}
.outro-name {{ font-size: 28px; font-weight: 800; letter-spacing: 0.22em; color: #1A1918; }}
.outro-btn {{
  width: 256px; height: 62px; border-radius: 31px; display: flex; align-items: center; justify-content: center;
  font-size: 24px; font-weight: 700; box-shadow: 0 10px 26px rgba(38,28,18,0.11);
}}
.outro-save {{ background: #FFFFFF; color: #1A1918; }}
.outro-btn-wrap {{ position: relative; }}
.outro-sub {{ background: #8AAD92; color: #FFFFFF; }}
.burst-ring {{
  position: absolute; inset: -6px; border-radius: 38px;
  border: 3px solid #8AAD92; opacity: 0; transform: scale(0.88); pointer-events: none;
}}
.outro-meta {{ text-align: center; margin-top: 10px; }}
.outro-handle {{
  display: inline-block; font-size: 34px; font-weight: 800; color: #1A1918;
  border-bottom: 3px solid #1A1918; padding-bottom: 4px; margin-bottom: 8px;
}}
.outro-tagline {{ font-size: 20px; font-weight: 500; color: #736C62; }}

.subtitle-bar {{
  position: absolute; left: 30px; right: 30px; bottom: 192px; height: 72px;
  display: flex; align-items: center; justify-content: center; gap: 10px;
  z-index: 25; pointer-events: none;
}}
.sub-word {{
  font-size: 33px; font-weight: 800; color: #1A1918; line-height: 1.15;
  transition: none; white-space: nowrap;
}}
.sub-word.cur {{ color: #C86D51; transform: scale(1.04); }}
.sub-word.pill {{
  background: #1E1D1B; color: #FFFFFF; padding: 6px 14px; border-radius: 11px;
  box-shadow: 0 6px 14px rgba(30,29,27,0.22); transform: scale(1.04);
}}
</style>
</head>
<body>
<div id="viewport">
  <div class="grid-bg"></div>
  <div class="ambient-orb" id="ambient-orb"></div>

  <div class="top-chrome" id="top-chrome">
    <svg class="top-prism" viewBox="0 0 60 36" fill="none">
      <path d="M10 30 L30 6 L50 30" stroke="#1A1918" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>
      <path d="M5 30 L55 30" stroke="#1A1918" stroke-width="2.4" stroke-linecap="round"/>
      <path d="M30 6 L30 30" stroke="#C86D51" stroke-width="2.4" stroke-linecap="round"/>
    </svg>
    <div class="top-brand">{brand_spaced}</div>
  </div>

  <div class="chapter-pill" id="chapter-pill">
    <div class="ch-num" id="ch-num">1</div>
    <div class="ch-lbl" id="ch-lbl">L'essentiel</div>
  </div>

  {"".join(scene_divs)}

  <div class="subtitle-bar" id="subtitle-bar"></div>
</div>

<script src="{html.escape(gsap_uri)}"></script>
<script>
const SCENES = {json.dumps(anim_specs, ensure_ascii=False)};
const SUB_MAP = {json.dumps(sub_data, ensure_ascii=False)};
const TOTAL_DUR = {total_dur};

const master = gsap.timeline({{ paused: true }});
gsap.to('#ambient-orb', {{ x: 45, y: 35, scale: 1.12, duration: TOTAL_DUR, ease: 'sine.inOut' }});

SCENES.forEach((sc, idx) => {{
  const sEl = document.getElementById('scene-' + sc.id);
  const t0 = sc.start;
  const dur = sc.dur;

  if (idx === 0) {{
    gsap.set(sEl, {{ opacity: 1, y: 0, scale: 1 }});
  }} else {{
    master.fromTo(
      sEl,
      {{ opacity: 0, y: 26, scale: 0.98 }},
      {{ opacity: 1, y: 0, scale: 1, duration: 0.24, ease: 'power3.out' }},
      t0
    );
  }}

  if (idx < SCENES.length - 1) {{
    const exitAt = Math.max(t0 + 0.3, t0 + dur - 0.18);
    master.to(
      sEl,
      {{ opacity: 0, y: -22, scale: 0.975, duration: 0.18, ease: 'power2.in' }},
      exitAt
    );
  }}

  if (sc.isOutro) {{
    master.to('#top-chrome, #chapter-pill', {{ opacity: 0, y: -12, duration: 0.22 }}, t0);
    master.fromTo('#' + sc.id + '-brand', {{ opacity: 0, y: 18 }}, {{ opacity: 1, y: 0, duration: 0.36, ease: 'power3.out' }}, t0 + 0.04);
    master.to('#' + sc.id + ' .prism-draw', {{ strokeDashoffset: 0, duration: 0.55, stagger: 0.08, ease: 'power2.out' }}, t0 + 0.06);
    master.fromTo('#' + sc.id + '-save', {{ opacity: 0, y: 16, scale: 0.92 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.30, ease: 'back.out(1.4)' }}, t0 + 0.22);
    master.fromTo('#' + sc.id + '-subwrap', {{ opacity: 0, y: 16, scale: 0.92 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.30, ease: 'back.out(1.4)' }}, t0 + 0.34);
    master.fromTo('#' + sc.id + '-meta', {{ opacity: 0, y: 14 }}, {{ opacity: 1, y: 0, duration: 0.32, ease: 'power2.out' }}, t0 + 0.48);

    const cur = document.getElementById(sc.id + '-cursor');
    if (cur) {{
      master.fromTo(cur, {{ opacity: 0, left: 460, top: 340 }}, {{ opacity: 1, left: 365, top: 278, duration: 0.38, ease: 'power3.out' }}, t0 + 0.42);
      master.to(cur, {{ scale: 0.82, duration: 0.09, ease: 'power2.in' }}, t0 + 0.72);
      master.to('#' + sc.id + '-sub', {{ scale: 0.94, duration: 0.09, ease: 'power2.in' }}, t0 + 0.72);
      master.to(cur, {{ scale: 1, duration: 0.14, ease: 'back.out(2)' }}, t0 + 0.81);
      master.to('#' + sc.id + '-sub', {{ scale: 1.03, duration: 0.18, ease: 'back.out(1.8)' }}, t0 + 0.81);
      master.to('#' + sc.id + '-burst', {{ opacity: 0.85, scale: 1.14, duration: 0.22, ease: 'power2.out' }}, t0 + 0.74);
      master.to('#' + sc.id + '-burst', {{ opacity: 0, scale: 1.26, duration: 0.25 }}, t0 + 0.96);
    }}
    return;
  }}

  master.fromTo(sEl.querySelector('.scene-title'), {{ opacity: 0, y: 16 }}, {{ opacity: 1, y: 0, duration: 0.26, ease: 'power3.out' }}, t0 + 0.03);

  if (sc.rail) {{
    master.fromTo('#' + sc.rail, {{ scaleY: 0 }}, {{ scaleY: 1, duration: Math.min(1.4, dur * 0.55), ease: 'power2.out' }}, t0 + 0.18);
  }}

  if (sc.cardEl) {{
    master.fromTo('#' + sc.cardEl, {{ opacity: 0, y: 24, scale: 0.95 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.34, ease: 'back.out(1.3)' }}, t0 + 0.12);
  }}

  if (sc.search) {{
    const sb = document.getElementById(sc.search.el);
    const st = document.getElementById(sc.search.textEl);
    const rip = document.getElementById(sc.search.ripple);
    const cur = document.getElementById(sc.search.cursor);
    const q = sc.search.query || '';
    const typEnd = sc.search.tEnd || 1.2;
    master.fromTo(sb, {{ opacity: 0, y: 18, scale: 0.95 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.26, ease: 'power3.out' }}, t0 + 0.05);
    const prog = {{ n: 0 }};
    master.to(prog, {{
      n: q.length,
      duration: Math.max(0.35, typEnd - 0.12),
      ease: 'none',
      onUpdate: () => {{ st.textContent = q.slice(0, Math.round(prog.n)); }}
    }}, t0 + 0.10);
    master.fromTo(cur, {{ opacity: 0, left: 480, top: 140 }}, {{ opacity: 1, left: 320, top: 44, duration: 0.32, ease: 'power3.out' }}, t0 + Math.max(0.25, typEnd - 0.28));
    master.to(cur, {{ scale: 0.80, duration: 0.08 }}, t0 + typEnd + 0.02);
    master.to(sb, {{ scale: 0.98, duration: 0.08 }}, t0 + typEnd + 0.02);
    master.to(cur, {{ scale: 1, opacity: 0, duration: 0.22 }}, t0 + typEnd + 0.12);
    master.to(sb, {{ scale: 1, duration: 0.18, ease: 'back.out(1.8)' }}, t0 + typEnd + 0.10);
    master.fromTo(rip, {{ scale: 0, opacity: 0.85 }}, {{ scale: 10, opacity: 0, duration: 0.42, ease: 'power2.out' }}, t0 + typEnd + 0.05);
  }}

  (sc.items || []).forEach((it) => {{
    const el = document.getElementById(it.el);
    if (!el && it.kind !== 'bar') return;
    const at = t0 + it.t;
    if (it.kind === 'pop') {{
      master.fromTo(el, {{ opacity: 0, y: 18, scale: 0.86 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.34, ease: 'back.out(1.5)' }}, at);
    }} else if (it.kind === 'card' || it.kind === 'card_hl') {{
      master.fromTo(el, {{ opacity: 0, y: 24, scale: 0.94 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.32, ease: 'back.out(1.35)' }}, at);
      if (it.kind === 'card_hl') {{
        master.to(el, {{ borderColor: it.color, scale: 1.022, duration: 0.16, ease: 'power2.out' }}, at + 0.04);
        master.to(el, {{ borderColor: 'rgba(255,255,255,0.8)', scale: 1, duration: 0.35, ease: 'power2.out' }}, at + 0.45);
      }}
    }} else if (it.kind === 'shake_card') {{
      master.fromTo(el, {{ opacity: 0, y: 24, scale: 0.94 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.32, ease: 'back.out(1.3)' }}, at);
      master.to(el, {{ x: -6, duration: 0.05 }}, at + 0.06);
      master.to(el, {{ x: 6, duration: 0.06 }}, at + 0.11);
      master.to(el, {{ x: -3, duration: 0.05 }}, at + 0.17);
      master.to(el, {{ x: 0, duration: 0.06 }}, at + 0.22);
    }} else if (it.kind === 'level') {{
      master.fromTo(el, {{ opacity: 0, x: -18, scale: 0.96 }}, {{ opacity: 1, x: 0, scale: 1, duration: 0.30, ease: 'back.out(1.3)' }}, at);
      const barEl = document.getElementById(it.bar);
      if (barEl) {{
        master.to(barEl, {{ scaleX: it.frac, duration: 0.44, ease: 'power3.out' }}, at + 0.08);
      }}
    }} else if (it.kind === 'check') {{
      master.fromTo(el, {{ opacity: 0, y: 22, scale: 0.94 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.30, ease: 'back.out(1.35)' }}, at);
      const pEl = document.getElementById(it.path);
      if (pEl) {{
        master.to(pEl, {{ strokeDashoffset: 0, duration: 0.30, ease: 'power2.out' }}, at + 0.10);
      }}
    }} else if (it.kind === 'bar') {{
      const bEl = document.getElementById(it.el);
      if (bEl) {{
        master.to(bEl, {{ scaleX: it.frac, duration: 0.48, ease: 'power3.out' }}, at);
      }}
    }} else if (it.kind === 'row') {{
      master.fromTo(el, {{ opacity: 0, x: -12 }}, {{ opacity: 1, x: 0, duration: 0.24, ease: 'power2.out' }}, at);
    }}
  }});
}});

window.__master = master;
let lastCh = '';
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
  if (!curSc.isOutro) {{
    const chKey = curSc.chNum + '|' + curSc.chLabel;
    if (chKey !== lastCh) {{
      lastCh = chKey;
      document.getElementById('ch-num').textContent = curSc.chNum || '1';
      document.getElementById('ch-lbl').textContent = curSc.chLabel || '';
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
        const cls = idx === activeIdx ? (w.pill ? 'sub-word pill' : 'sub-word cur') : 'sub-word';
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
    html_path = work_dir / "concept.html"
    html_path.write_text(html_doc, encoding="utf-8")
    return html_path, scene_events
