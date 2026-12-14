"""HTML5/CSS3/GSAP template generator for 'chibi' (@gregoire.la Blueprint + Chibi) videos."""

from __future__ import annotations

import html
import json
import pathlib
import re
from typing import Any

from automation.html_utils import capture_webpage_screenshot
from automation.media_assets import fetch_brand_logo
from automation.schema import SceneSpec, VideoStoryboard

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
CHIBI_ASSETS_DIR = REPO_ROOT / "assets" / "chibi"

_SVG_PDF = """<svg width="42" height="42" viewBox="0 0 36 36" fill="none"><rect x="5" y="3" width="26" height="30" rx="6" fill="#FEE2E2" stroke="#EF4444" stroke-width="2"/><path d="M11 13H25M11 18H25M11 23H19" stroke="#DC2626" stroke-width="2.4" stroke-linecap="round"/></svg>"""
_SVG_XLS = """<svg width="42" height="42" viewBox="0 0 36 36" fill="none"><rect x="4" y="4" width="28" height="28" rx="6" fill="#DCFCE7" stroke="#22C55E" stroke-width="2"/><path d="M4 13H32M4 22H32M15 4V32" stroke="#16A34A" stroke-width="2.2"/></svg>"""
_SVG_PPT = """<svg width="42" height="42" viewBox="0 0 36 36" fill="none"><rect x="4" y="5" width="28" height="22" rx="5" fill="#FFEDD5" stroke="#F97316" stroke-width="2"/><path d="M18 27V32M12 32H24" stroke="#EA580C" stroke-width="2.4" stroke-linecap="round"/><path d="M11 19L16 14L20 17L25 11" stroke="#EA580C" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>"""
_SVG_DOC = """<svg width="24" height="24" viewBox="0 0 24 24" fill="none"><rect x="4" y="2" width="16" height="20" rx="4" fill="#DBEAFE" stroke="#2563EB" stroke-width="2"/><path d="M8 8H16M8 12H16M8 16H13" stroke="#1D4ED8" stroke-width="2" stroke-linecap="round"/></svg>"""
_SVG_MIC = """<svg width="24" height="24" viewBox="0 0 24 24" fill="none"><rect x="3" y="3" width="18" height="18" rx="5" fill="#EDE9FE" stroke="#7C3AED" stroke-width="2"/><path d="M7 13V11M10 16V8M14 15V9M17 13V11" stroke="#6D28D9" stroke-width="2.2" stroke-linecap="round"/></svg>"""


def _uri(path: pathlib.Path | None) -> str:
    if path and path.is_file():
        return path.resolve().as_uri()
    return ""


def _collect_asset_uris(ctx: dict[str, Any], key: str) -> list[str]:
    uris: list[str] = []
    for item in ctx.get(key) or []:
        if not isinstance(item, dict):
            continue
        p_str = str(item.get("path") or "").strip()
        u = _uri(pathlib.Path(p_str)) if p_str else ""
        if u:
            uris.append(u)
    return uris


def _pick_asset_uri(
    index_val: Any,
    uris: list[str],
    cursor: list[int] | None = None,
    fallback: str = "",
) -> str:
    if uris:
        try:
            idx_int = int(index_val)
            if 1 <= idx_int <= len(uris):
                return uris[idx_int - 1]
        except (TypeError, ValueError):
            pass
        if cursor is not None:
            chosen = uris[cursor[0] % len(uris)]
            cursor[0] += 1
            return chosen
    return fallback


def _parse_chibi_units(
    display: str,
    words: list[tuple[str, float, float]],
    sc_end: float,
    word_overrides: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    """Map {pill} units onto WordBoundary/Piper word timings with zero reflow."""
    overrides = word_overrides or {}
    pattern = re.compile(r"\{([^}]+)\}([.,:;!?…]*)|([^\t\n\r ]+)")
    raw_units: list[dict[str, Any]] = []
    for m in pattern.finditer(display or ""):
        if m.group(1) is not None:
            txt = m.group(1).strip()
            pct = m.group(2) or ""
            is_p = True
        else:
            txt = m.group(3)
            pct = ""
            is_p = False
        if txt in (":", "!", "?", "—", "-"):
            n_sp = 0
        elif txt in overrides:
            n_sp = int(overrides[txt])
        else:
            n_sp = max(1, len([w for w in re.split(r"[\s']+", txt.strip(".,:;!?…")) if w]))
        raw_units.append({"text": txt, "punct": pct, "pill": is_p, "n_spoken": n_sp})

    if not raw_units:
        return []

    tot_sp = max(1, sum(u["n_spoken"] for u in raw_units))
    n_rb = len(words)
    if n_rb == 0:
        step = max(0.18, (sc_end - 0.1) / len(raw_units))
        return [
            {
                "text": u["text"],
                "punct": u["punct"],
                "pill": u["pill"],
                "a": round(0.05 + i * step, 4),
                "b": round(0.05 + (i + 1) * step, 4),
            }
            for i, u in enumerate(raw_units)
        ]

    timed: list[dict[str, Any]] = []
    cursor = 0
    for u in raw_units:
        nsp = u["n_spoken"]
        if nsp == 0:
            prev_end = timed[-1]["b"] if timed else float(words[0][1])
            timed.append({
                "text": u["text"],
                "punct": u["punct"],
                "pill": u["pill"],
                "a": round(prev_end, 4),
                "b": round(prev_end + 0.05, 4),
            })
            continue
        i0 = min(n_rb - 1, int(round(cursor * n_rb / tot_sp)))
        i1 = min(n_rb - 1, max(i0, int(round((cursor + nsp) * n_rb / tot_sp)) - 1))
        ta = float(words[i0][1])
        tb = float(words[i1][2])
        timed.append({
            "text": u["text"],
            "punct": u["punct"],
            "pill": u["pill"],
            "a": round(ta, 4),
            "b": round(max(ta + 0.05, tb), 4),
        })
        cursor += nsp
    return timed


def _group_beats(units: list[dict[str, Any]], sc_start: float, sc_end: float) -> list[dict[str, Any]]:
    weak_fr = {
        "à", "de", "du", "des", "le", "la", "les", "un", "une",
        "ton", "ta", "tes", "ce", "et", "ou", "en", "sur", "pour", "par", "sans", "plus",
    }
    raw: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    for idx_u, u in enumerate(units):
        cur.append(u)
        char_len = sum(len(x["text"]) + len(x["punct"]) + 1 for x in cur)
        word_cnt = sum(len(x["text"].split()) for x in cur)
        clean_last = u["text"].strip(".,:;!?…").lower()
        punct = u["punct"] or (u["text"][-1] if u["text"][-1:] in ".,:;!?…" else "")
        rem = len(units) - (idx_u + 1)
        if rem == 0:
            break
        if punct in (".", "!", "?", ":") and word_cnt >= 3 and rem >= 2:
            raw.append(cur)
            cur = []
        elif punct == "," and word_cnt >= 4 and rem >= 3 and not u["pill"]:
            raw.append(cur)
            cur = []
        elif (word_cnt >= 7 or char_len >= 34) and clean_last not in weak_fr and not u["pill"] and rem >= 2:
            raw.append(cur)
            cur = []
        elif word_cnt >= 9 and clean_last not in weak_fr and rem >= 2:
            raw.append(cur)
            cur = []
    if cur:
        if raw and sum(len(x["text"].split()) for x in cur) <= 2:
            raw[-1].extend(cur)
        else:
            raw.append(cur)

    beats: list[dict[str, Any]] = []
    for idx, bu in enumerate(raw):
        b_start = sc_start + float(bu[0]["a"])
        b_end = (sc_start + float(raw[idx + 1][0]["a"])) if idx + 1 < len(raw) else sc_end
        beats.append({
            "start": round(b_start, 4),
            "end": round(max(b_start + 0.1, b_end), 4),
            "units": [
                {
                    "text": x["text"],
                    "punct": x["punct"],
                    "pill": x["pill"],
                    "a": round(sc_start + float(x["a"]), 4),
                    "b": round(sc_start + float(x["b"]), 4),
                }
                for x in bu
            ],
        })
    return beats


def _extract_url_from_text(txt: str) -> str:
    m = re.search(r"https?://[^\s<>\"]+", txt or "")
    if m:
        return m.group(0).rstrip(".,);")
    m_gh = re.search(r"\b([a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+)\b", txt or "")
    if m_gh and "/" in m_gh.group(1):
        cand = m_gh.group(1)
        if not cand.lower().startswith(("9/16", "16/9", "1/4", "2/4", "3/4", "4/4")):
            return f"https://github.com/{cand}"
    return ""


def build_chibi_html(
    storyboard: VideoStoryboard,
    brand: dict[str, Any],
    timeline: list[dict[str, Any]],
    word_timings_by_scene: dict[str, list[tuple[str, float, float]]],
    work_dir: pathlib.Path,
) -> tuple[pathlib.Path, dict[str, list[tuple[float, str, float]]]]:
    """Build GSAP HTML + synchronized SFX schedule for 'chibi' (@gregoire.la Blueprint style)."""
    media_dir = work_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)

    font_inter = _uri(REPO_ROOT / "fonts" / "Inter[opsz,wght].ttf")
    gsap_uri = _uri(REPO_ROOT / "assets" / "vendor" / "gsap.min.js")
    if not gsap_uri:
        raise FileNotFoundError("assets/vendor/gsap.min.js introuvable pour le rendu Chibi.")

    chibi_uris = {
        name: _uri(CHIBI_ASSETS_DIR / f"chibi_{name}.png")
        for name in ("present", "stop", "magnifier", "shock", "wink", "point")
    }
    avatar_thumb = _uri(CHIBI_ASSETS_DIR / "chibi_avatar_thumb.png")

    logo_claude = _uri(fetch_brand_logo("anthropic", media_dir / "logo_anthropic.png"))
    logo_openai = _uri(fetch_brand_logo("openai", media_dir / "logo_openai.png"))

    ctx = storyboard.context_assets or {}
    user_media = str(ctx.get("user_media_path") or "").strip()
    user_media_uri = _uri(pathlib.Path(user_media)) if user_media else ""
    screenshot_uris = _collect_asset_uris(ctx, "user_screenshots")
    if not screenshot_uris and user_media_uri:
        screenshot_uris = [user_media_uri]
    icon_uris = _collect_asset_uris(ctx, "user_icons")
    shot_cursor = [0]

    handle = str(brand.get("handle") or "@actutech.ia").lstrip("@")
    default_poses = ["present", "stop", "present", "magnifier", "shock", "wink", "point"]

    scene_events: dict[str, list[tuple[float, str, float]]] = {}
    beats_html_list: list[str] = []
    beats_js_meta: list[dict[str, Any]] = []
    scenes_html: list[str] = []
    scenes_js_data: list[dict[str, Any]] = []
    js_bind_blocks: list[str] = []

    rail_labels = None
    for sc in storyboard.scenes:
        if isinstance(sc.data.get("rail_labels"), list) and len(sc.data["rail_labels"]) >= 3:
            rail_labels = [str(x)[:16] for x in sc.data["rail_labels"][:3]]
            break
    if not rail_labels:
        rail_labels = ["l'outil", "la démo", "ton script"]

    b_counter = 0
    n_scenes = len(timeline)

    for idx, entry in enumerate(timeline):
        sid = entry["id"]
        sc: SceneSpec = entry["scene"]
        sc_start = float(entry["start"])
        sc_dur = float(entry["D"])
        sc_end = sc_start + sc_dur
        vt = float(entry["vt"])
        words_raw = word_timings_by_scene.get(sid, [])
        words_local = [(wt, max(0.02, wa), max(0.07, wb)) for wt, wa, wb in words_raw]
        evs: list[tuple[float, str, float]] = []
        if idx > 0:
            evs.append((0.02, "swoosh", 0.28))

        overrides = sc.data.get("word_span_overrides") if isinstance(sc.data.get("word_span_overrides"), dict) else {}
        units = _parse_chibi_units(sc.display, words_local, sc_dur, overrides)
        beats = _group_beats(units, sc_start, sc_end)
        for bt in beats:
            bid = f"bt-{b_counter}"
            b_counter += 1
            unit_spans: list[str] = []
            u_meta: list[dict[str, Any]] = []
            for u_i, u in enumerate(bt["units"]):
                uid = f"{bid}-u{u_i}"
                safe_txt = html.escape(u["text"])
                safe_pct = html.escape(u["punct"])
                if u["pill"]:
                    pct_html = f'<span class="out-punct" id="{uid}-p">{safe_pct}</span>' if safe_pct else ""
                    unit_spans.append(
                        f'<span class="unit-wrap">'
                        f'<span class="sub-word is-pill" id="{uid}">'
                        f'<span class="pill-bg" id="{uid}-bg"></span>'
                        f'<span class="w-txt">{safe_txt}</span></span>{pct_html}</span>'
                    )
                    evs.append((max(0.04, u["a"] - sc_start), "ui_pop", 0.38))
                else:
                    unit_spans.append(f'<span class="sub-word" id="{uid}"><span class="w-txt">{safe_txt}</span></span>')
                u_meta.append({"id": uid, "a": u["a"], "pill": u["pill"], "hasPunct": bool(safe_pct)})

            beats_html_list.append(f'<div class="beat-box" id="{bid}">{" ".join(unit_spans)}</div>')
            beats_js_meta.append({"id": bid, "start": bt["start"], "end": bt["end"], "units": u_meta})

        # Determine chibi pose & rail step
        pose = str(sc.data.get("chibi_pose") or "").strip().lower()
        if idx == 0 and not pose:
            pose = ""
        elif idx > 0 and pose not in chibi_uris:
            pose = "point" if idx == n_scenes - 1 else default_poses[(idx - 1) % len(default_poses)]
        rail = int(sc.data.get("rail_step") or 0)
        if rail == 0 and idx >= 3 and idx < n_scenes - 1:
            rail = min(3, 1 + ((idx - 3) * 3) // max(1, n_scenes - 4))

        scenes_js_data.append({
            "id": sid,
            "start": round(sc_start, 4),
            "end": round(sc_end, 4),
            "chibi": pose or None,
            "rail": rail,
        })

        # Render distinct blueprint scene UI per SceneType
        st = sc.type
        d = sc.data or {}
        title_str = " ".join(seg[0] for row in sc.title_lines for seg in row).strip() or sc.kicker or storyboard.topic

        if idx == 0 or st == "hook":
            hook_q = html.escape(str(d.get("hook_question") or title_str)[:44])
            hero_pill = html.escape(str(d.get("badge_text") or "Découvre l'outil")[:22])
            left_title = html.escape(str(d.get("left_title") or "document-brut.pdf")[:24])
            left_sub = html.escape(str(d.get("left_sub") or "120 pages • brut")[:26])
            right_title = html.escape(str(d.get("right_title") or "FORMAT PROPRE")[:22])
            right_lines = d.get("right_lines") or ["# Bilan 2026", "| Étape | Résultat |", "✓ Structure pure"]
            r_html = "<br/>".join(html.escape(str(x)[:28]) for x in right_lines[:4])
            old_num = int(re.sub(r"\D", "", str(d.get("old_value") or "84000")) or "84000")
            new_num = int(re.sub(r"\D", "", str(d.get("new_value") or "8200")) or "8200")
            cnt_lbl = html.escape(str(d.get("counter_label") or "POIDS TRAITÉ PAR L'IA")[:28].upper())
            b_tag = html.escape(str(d.get("brand_tag") or f"{brand.get('brand_name', 'Actu Tech').split('/')[0].strip()} • Gratuit")[:24])

            scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div style="position:absolute; top:112px; width:720px; text-align:center;">
      <div style="font-size:34px; font-weight:800; letter-spacing:-0.02em; margin-bottom:14px;">{hook_q}</div>
      <div class="hero-indigo-pill" id="{sid}-pill">{hero_pill}</div>
    </div>
    <div class="white-card" id="{sid}-left" style="position:absolute; top:340px; left:46px; width:265px; padding:16px;">
      <div style="display:flex; gap:6px; margin-bottom:14px;"><span class="dot-r"></span><span class="dot-y"></span><span class="dot-g"></span></div>
      <div style="display:flex; justify-content:center; margin-bottom:12px;">{_SVG_PDF}</div>
      <div style="text-align:center; font-size:20px; font-weight:800;">{left_title}</div>
      <div style="text-align:center; font-size:16px; color:#78766F; margin-top:4px;">{left_sub}</div>
    </div>
    <div id="{sid}-gear" style="position:absolute; top:436px; left:332px; width:56px; height:56px; display:flex; align-items:center; justify-content:center; font-size:44px; color:#E06D3B; font-weight:900;">✸</div>
    <div class="dark-win" id="{sid}-right" style="position:absolute; top:340px; right:46px; width:282px;">
      <div style="background:#5959D4; padding:10px 16px; font-size:15px; font-weight:800; letter-spacing:0.04em;">{right_title}</div>
      <div style="padding:18px; font-family:monospace; font-size:15px; line-height:1.55; color:#D1FAE5;">{r_html}</div>
    </div>
    <div class="white-card" id="{sid}-counter-card" style="position:absolute; top:622px; left:78px; width:564px; padding:22px 26px; display:flex; align-items:center; justify-content:space-between;">
      <div>
        <div style="font-size:14px; font-weight:700; color:#8C8980; letter-spacing:0.06em;">{cnt_lbl}</div>
        <div style="display:flex; align-items:baseline; gap:14px; margin-top:6px;">
          <span id="{sid}-old-wrap" style="font-size:25px; font-weight:700; color:#9CA3AF; position:relative; opacity:0;">{old_num:,}<span id="{sid}-strike" style="position:absolute; left:-4px; right:-4px; top:52%; height:3.5px; background:#EF4444; transform:scaleX(0); transform-origin:left;"></span></span>
          <span id="{sid}-live-tok" style="font-size:46px; font-weight:900; color:#DC2626; font-variant-numeric:tabular-nums;">{old_num:,}</span>
        </div>
      </div>
      <div class="tilt-badge-black">{b_tag}</div>
    </div>
  </section>""")
            evs.extend([(0.16, "ui_pop", 0.40), (1.75, "ding", 0.45)])
            for ci in range(5):
                evs.append((1.05 + ci * 0.11, "keytick", 0.25))
            js_bind_blocks.append(f"""
  (function() {{
    const s = {sc_start:.4f}, e = {sc_end:.4f};
    master.fromTo('#{sid}-pill', {{ scale: 0.5, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.34, ease: 'back.out(2.0)' }}, s + 0.12);
    master.fromTo('#{sid}-left', {{ y: 34, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.32, ease: 'power3.out' }}, s + 0.28);
    master.fromTo('#{sid}-gear', {{ rotation: 0, scale: 0 }}, {{ rotation: 360, scale: 1, duration: 1.5, ease: 'power2.out' }}, s + 0.44);
    master.fromTo('#{sid}-right', {{ x: 34, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.35, ease: 'back.out(1.4)' }}, s + 0.62);
    master.fromTo('#{sid}-counter-card', {{ y: 30, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.32, ease: 'back.out(1.4)' }}, s + 0.90);
    master.to('#{sid}-old-wrap', {{ opacity: 1, duration: 0.20 }}, s + 1.72);
    master.to('#{sid}-strike', {{ scaleX: 1, duration: 0.24, ease: 'power2.out' }}, s + 1.76);
    onSeekCallbacks.push(t => {{
      if (t >= s && t < e) {{
        const cp = Math.min(1, Math.max(0, (t - (s + 1.05)) / 0.72));
        const val = {old_num} - ({old_num} - {new_num}) * (1 - Math.pow(1 - cp, 2.5));
        const el = document.getElementById('{sid}-live-tok');
        if (el) {{
          el.textContent = fmtFrInt(val);
          el.style.color = (cp >= 0.98) ? '#16A34A' : (cp > 0.05 ? '#EA580C' : '#DC2626');
        }}
      }}
    }});
  }})();""")

        elif st in ("cards4", "levels"):
            items = d.get("items") or [
                {"title": "Contrats PDF"}, {"title": "Tableaux Excel"}, {"title": "Présentations"}
            ]
            c_titles = [html.escape(str((it.get("title") or it.get("label") or f"Élément {i+1}") if isinstance(it, dict) else it)[:18]) for i, it in enumerate(items[:3])]
            while len(c_titles) < 3:
                c_titles.append("Fichiers bruts")
            svgs = [_SVG_PDF, _SVG_XLS, _SVG_PPT]
            card_icons_html: list[str] = []
            for ci in range(3):
                raw_item = items[ci] if ci < len(items) and isinstance(items[ci], dict) else {}
                custom_ic = _pick_asset_uri(
                    raw_item.get("user_icon_index"),
                    icon_uris,
                    cursor=[ci] if icon_uris else None,
                )
                if custom_ic:
                    card_icons_html.append(
                        f'<img src="{html.escape(custom_ic)}" style="width:46px;height:46px;object-fit:contain;border-radius:10px;" alt=""/>'
                    )
                else:
                    card_icons_html.append(svgs[ci])
            targets = d.get("targets") or ["Claude", "ChatGPT"]
            t1 = html.escape(str(targets[0])[:14])
            t2 = html.escape(str(targets[1] if len(targets) > 1 else "Agent IA")[:14])
            metric_lbl = html.escape(str(d.get("metric_label") or "charge système")[:20])
            warn_lbl = html.escape(str(d.get("warn_text") or "▲ contexte saturé !")[:26])

            scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div style="position:absolute; top:66px; left:46px; right:46px; display:flex; gap:16px;">
      <div class="white-card" style="width:210px; padding:16px 20px;">
        <div style="font-size:16px; font-weight:600; color:#78766F;">éléments</div>
        <div id="{sid}-fcount" style="font-size:40px; font-weight:900; margin-top:4px;">1</div>
      </div>
      <div class="white-card" style="flex:1; padding:16px 22px;">
        <div style="display:flex; justify-content:space-between; font-size:17px; font-weight:700;">
          <span>{metric_lbl}</span>
          <span id="{sid}-pct" style="color:#DC2626; font-weight:900;">24 %</span>
        </div>
        <div style="width:100%; height:14px; background:#ECEAE4; border-radius:99px; margin-top:14px; overflow:hidden;">
          <div id="{sid}-bar" style="width:24%; height:100%; background:#DC2626; border-radius:99px;"></div>
        </div>
      </div>
    </div>
    <div id="{sid}-warn" style="position:absolute; top:186px; right:54px; font-size:17px; font-weight:800; color:#DC2626; opacity:0;">{warn_lbl}</div>
    <svg style="position:absolute; top:220px; left:0; width:720px; height:360px; pointer-events:none;" viewBox="0 0 720 360" fill="none">
      <path id="{sid}-p1" d="M145 128 C145 215, 290 215, 290 275" stroke="#5959D4" stroke-width="3.2" stroke-dasharray="260" stroke-dashoffset="260"/>
      <path id="{sid}-p2" d="M360 128 L360 275" stroke="#5959D4" stroke-width="3.2" stroke-dasharray="200" stroke-dashoffset="200"/>
      <path id="{sid}-p3" d="M575 128 C575 215, 430 215, 430 275" stroke="#5959D4" stroke-width="3.2" stroke-dasharray="260" stroke-dashoffset="260"/>
    </svg>
    <div style="position:absolute; top:226px; left:52px; right:52px; display:flex; justify-content:space-between;">
      <div class="white-card" id="{sid}-c1" style="width:184px; padding:16px; display:flex; flex-direction:column; align-items:center; gap:8px;">{card_icons_html[0]}<div style="font-size:18px; font-weight:800; text-align:center;">{c_titles[0]}</div></div>
      <div class="white-card" id="{sid}-c2" style="width:184px; padding:16px; display:flex; flex-direction:column; align-items:center; gap:8px;">{card_icons_html[1]}<div style="font-size:18px; font-weight:800; text-align:center;">{c_titles[1]}</div></div>
      <div class="white-card" id="{sid}-c3" style="width:184px; padding:16px; display:flex; flex-direction:column; align-items:center; gap:8px;">{card_icons_html[2]}<div style="font-size:18px; font-weight:800; text-align:center;">{c_titles[2]}</div></div>
    </div>
    <div style="position:absolute; top:468px; left:155px; width:410px; display:flex; justify-content:center; gap:20px;">
      <div class="white-card" style="padding:13px 22px; display:flex; align-items:center; gap:12px;">
        {f'<img src="{logo_claude}" style="width:30px;height:30px;" alt=""/>' if logo_claude else '<span style="color:#5959D4;font-weight:900;">◆</span>'}<span style="font-size:20px; font-weight:800;">{t1}</span>
      </div>
      <div class="white-card" style="padding:13px 22px; display:flex; align-items:center; gap:12px;">
        {f'<img src="{logo_openai}" style="width:30px;height:30px;" alt=""/>' if logo_openai else '<span style="color:#16A34A;font-weight:900;">●</span>'}<span style="font-size:20px; font-weight:800;">{t2}</span>
      </div>
    </div>
  </section>""")
            evs.extend([(0.30, "ui_click", 0.36), (1.60, "ui_pop", 0.36)])
            js_bind_blocks.append(f"""
  (function() {{
    const s = {sc_start:.4f}, e = {sc_end:.4f};
    master.fromTo(['#{sid}-c1', '#{sid}-c2', '#{sid}-c3'], {{ y: 26, opacity: 0 }}, {{ y: 0, opacity: 1, stagger: 0.12, duration: 0.28, ease: 'back.out(1.6)' }}, s + 0.14);
    master.to(['#{sid}-p1', '#{sid}-p2', '#{sid}-p3'], {{ strokeDashoffset: 0, stagger: 0.10, duration: 0.42, ease: 'power2.out' }}, s + 0.46);
    master.to('#{sid}-bar', {{ width: '94%', duration: 1.35, ease: 'power2.inOut' }}, s + 0.72);
    master.to('#{sid}-warn', {{ opacity: 1, duration: 0.22 }}, s + 1.80);
    onSeekCallbacks.push(t => {{
      if (t >= s && t < e) {{
        const p = Math.min(1, Math.max(0, (t - (s + 0.72)) / 1.35));
        const pctEl = document.getElementById('{sid}-pct');
        const cntEl = document.getElementById('{sid}-fcount');
        if (pctEl) pctEl.textContent = Math.round(24 + 70 * p) + ' %';
        if (cntEl) cntEl.textContent = String(1 + Math.min(2, Math.floor(p * 3)));
      }}
    }});
  }})();""")

        elif st == "limitation":
            struck = html.escape(str(d.get("struck_label") or "Solution payante • 29 €/mois")[:34])
            before_t = html.escape(str(d.get("before_title") or "BRUT")[:18])
            after_t = html.escape(str(d.get("after_title") or "RÉSULTAT PUR ✓")[:20])
            proc_lbl = html.escape(str(d.get("processor_label") or "Filtre local")[:18])
            proc_sub = html.escape(str(d.get("processor_sub") or "0 € • PC")[:16])
            btag = html.escape(str(d.get("badge_text") or "Zéro copier-coller • 100 % local")[:38])
            scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div style="position:absolute; top:84px; width:720px; text-align:center;">
      <div class="white-card" id="{sid}-paid" style="display:inline-block; position:relative; padding:13px 30px; font-size:23px; font-weight:800; color:#57534E;">
        {struck}
        <span id="{sid}-strike" style="position:absolute; left:14px; right:14px; top:51%; height:4.2px; background:#EF4444; border-radius:4px; transform:scaleX(0); transform-origin:left;"></span>
      </div>
    </div>
    <div style="position:absolute; top:208px; left:38px; width:644px; height:250px; display:flex; align-items:center; justify-content:space-between;">
      <svg style="position:absolute; inset:0; width:644px; height:250px; pointer-events:none; z-index:0;" viewBox="0 0 644 250" fill="none">
        <line id="{sid}-wi" x1="196" y1="125" x2="262" y2="125" stroke="#EF4444" stroke-width="3.5" stroke-dasharray="7 7"/>
        <line id="{sid}-wo" x1="382" y1="125" x2="444" y2="125" stroke="#16A34A" stroke-width="3.5" stroke-dasharray="7 7"/>
        <path d="M432 117L444 125L432 133" stroke="#16A34A" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
      <div class="white-card" id="{sid}-messy" style="width:196px; padding:18px; border:1.5px solid #FECACA; position:relative; z-index:2;">
        <div style="font-size:13px; font-weight:800; color:#DC2626; margin-bottom:8px;">{before_t}</div>
        <div style="font-family:monospace; font-size:13px; color:#9CA3AF; line-height:1.45;">%PDF-1.7 /Obj<br/>&lt;xml&gt;@#$982<br/>col1;;col2??</div>
      </div>
      <div class="white-card" id="{sid}-fun" style="width:136px; padding:16px 12px; border:1.8px solid rgba(89,89,212,0.28); display:flex; flex-direction:column; align-items:center; gap:10px; position:relative; z-index:3;">
        <div style="width:52px; height:52px; border-radius:15px; background:#5959D4; display:flex; align-items:center; justify-content:center;">
          <svg width="26" height="26" viewBox="0 0 24 24" fill="none"><path d="M4 5H20L14 12V18L10 20V12L4 5Z" stroke="#FFFFFF" stroke-width="2.2" stroke-linejoin="round"/></svg>
        </div>
        <div style="font-size:15px; font-weight:900;">{proc_lbl}</div>
        <span style="background:#EEF2FF; color:#5959D4; font-size:13px; font-weight:800; padding:3px 11px; border-radius:99px;">{proc_sub}</span>
      </div>
      <div class="white-card" id="{sid}-clean" style="width:206px; padding:18px; border:1.8px solid #86EFAC; position:relative; z-index:2;">
        <div style="font-size:13px; font-weight:800; color:#16A34A; margin-bottom:8px;">{after_t}</div>
        <div style="display:grid; grid-template-columns:1fr 1fr; gap:6px; font-size:14px; font-weight:700;">
          <div style="background:#F0FDF4; padding:5px 8px; border-radius:6px;">Bloc A</div>
          <div style="background:#F0FDF4; padding:5px 8px; border-radius:6px; color:#16A34A;">Propre</div>
          <div style="background:#F0FDF4; padding:5px 8px; border-radius:6px;">Bloc B</div>
          <div style="background:#F0FDF4; padding:5px 8px; border-radius:6px; color:#16A34A;">Rapide</div>
        </div>
      </div>
    </div>
    <div style="position:absolute; top:492px; width:720px; text-align:center;">
      <div class="tilt-badge-green" id="{sid}-btag">{btag}</div>
    </div>
  </section>""")
            evs.extend([(0.36, "marker", 0.48), (1.20, "ding", 0.40)])
            js_bind_blocks.append(f"""
  (function() {{
    const s = {sc_start:.4f}, e = {sc_end:.4f};
    master.fromTo('#{sid}-paid', {{ y: -18, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.28 }}, s + 0.06);
    master.to('#{sid}-strike', {{ scaleX: 1, duration: 0.34, ease: 'power2.out' }}, s + 0.36);
    master.fromTo('#{sid}-messy', {{ x: -26, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.28 }}, s + 0.50);
    master.fromTo('#{sid}-fun', {{ scale: 0.72, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.32, ease: 'back.out(1.8)' }}, s + 0.78);
    master.fromTo('#{sid}-clean', {{ x: 26, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.32, ease: 'back.out(1.6)' }}, s + 1.12);
    master.fromTo('#{sid}-btag', {{ scale: 0.6, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.28, ease: 'back.out(1.9)' }}, s + 1.45);
    onSeekCallbacks.push(t => {{
      if (t >= s && t < e) {{
        const off = -((t * 48) % 28);
        document.getElementById('{sid}-wi')?.setAttribute('stroke-dashoffset', String(off));
        document.getElementById('{sid}-wo')?.setAttribute('stroke-dashoffset', String(off));
      }}
    }});
  }})();""")

        elif st == "window":
            target_url = str(d.get("url") or "").strip() or _extract_url_from_text(storyboard.topic)
            shot_uri = _pick_asset_uri(d.get("screenshot_index"), screenshot_uris, cursor=shot_cursor)
            if not shot_uri and target_url:
                shot_path = capture_webpage_screenshot(target_url, media_dir / f"{sid}_web.png", 1272, 700)
                shot_uri = _uri(shot_path)
            url_label = html.escape((target_url.replace("https://", "").replace("http://", "") or "github.com/outil-open-source")[:42])
            badge_w = html.escape(str(d.get("badge_text") or "Open source • Gratuit • 100 % local")[:40])
            if shot_uri:
                inner_win = f'<img src="{html.escape(shot_uri)}" style="width:636px; height:350px; object-fit:cover; display:block;" alt=""/>'
            else:
                repo_t = html.escape(str(d.get("repo_title") or storyboard.topic)[:32])
                inner_win = f"""
                <div style="padding:36px 40px; display:flex; justify-content:space-between; align-items:flex-start;">
                  <div>
                    <div style="font-size:32px; font-weight:900; color:#111827;">{repo_t}</div>
                    <div style="font-size:19px; color:#4B5563; margin-top:12px;">Projet Open Source • Installation en 1 ligne</div>
                    <div style="display:flex; gap:10px; margin-top:24px;">
                      <span style="background:#DBEAFE; color:#1D4ED8; padding:6px 14px; border-radius:99px; font-weight:700; font-size:15px;">python</span>
                      <span style="background:#DBEAFE; color:#1D4ED8; padding:6px 14px; border-radius:99px; font-weight:700; font-size:15px;">open-source</span>
                    </div>
                  </div>
                  <div style="border:2px solid #E5E7EB; border-radius:12px; padding:10px 20px; font-size:20px; font-weight:800;">★ Star • Gratuit</div>
                </div>"""
            scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div class="white-card" id="{sid}-win" style="position:absolute; top:146px; left:42px; width:636px; overflow:hidden;">
      <div class="mac-bar"><span class="dot-r"></span><span class="dot-y"></span><span class="dot-g"></span><span class="mac-url">{url_label}</span></div>
      <div style="position:relative; width:636px; height:350px; overflow:hidden; background:#FFFFFF;">
        <div id="{sid}-inner" style="position:relative; width:636px; height:350px; transform-origin:55% 22%;">
          {inner_win}
          <svg style="position:absolute; inset:0; width:636px; height:350px; pointer-events:none;" viewBox="0 0 636 350" fill="none">
            <rect id="{sid}-hl" x="48" y="25" width="0" height="36" rx="8" fill="#5959D4" fill-opacity="0.18"/>
            <ellipse id="{sid}-circle" cx="556" cy="43" rx="56" ry="23" stroke="#EF4444" stroke-width="4" stroke-linecap="round" stroke-dasharray="260" stroke-dashoffset="260" transform="rotate(-2 556 43)"/>
          </svg>
        </div>
      </div>
    </div>
    <div style="position:absolute; top:554px; width:720px; text-align:center;">
      <div class="tilt-badge-green" id="{sid}-badge">{badge_w}</div>
    </div>
  </section>""")
            evs.extend([(0.25, "ui_click", 0.38), (1.15, "marker", 0.50)])
            js_bind_blocks.append(f"""
  (function() {{
    const s = {sc_start:.4f};
    master.fromTo('#{sid}-win', {{ y: 32, scale: 0.96, opacity: 0 }}, {{ y: 0, scale: 1, opacity: 1, duration: 0.32, ease: 'power3.out' }}, s + 0.06);
    master.to('#{sid}-hl', {{ width: 176, duration: 0.36, ease: 'power2.out' }}, s + 0.44);
    master.to('#{sid}-inner', {{ scale: 1.04, duration: 2.2, ease: 'power1.out' }}, s + 0.50);
    master.to('#{sid}-circle', {{ strokeDashoffset: 0, duration: 0.48, ease: 'power2.inOut' }}, s + 1.15);
    master.fromTo('#{sid}-badge', {{ scale: 0.6, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.30, ease: 'back.out(2.0)' }}, s + 1.60);
  }})();""")

        elif st == "terminal":
            cmd_str = str(d.get("command") or "pip install markitdown && markitdown fichier.pdf").strip()[:48]
            out_str = html.escape(str(d.get("output") or "✓ Terminé en 0.4s • prêt pour ton IA")[:52])
            chips = d.get("chips") or ["PDF", "Excel", "Word", "Audio"]
            chip_icons = [
                f'<img src="{html.escape(icon_uris[ci % len(icon_uris)])}" style="width:22px;height:22px;object-fit:contain;border-radius:4px;" alt=""/>'
                if icon_uris
                else (
                    '<span style="width:12px;height:12px;border-radius:3px;background:#EF4444;display:inline-block;"></span>'
                    if ci == 0
                    else (
                        '<span style="width:12px;height:12px;border-radius:3px;background:#16A34A;display:inline-block;"></span>'
                        if ci == 1
                        else (_SVG_DOC if ci == 2 else _SVG_MIC)
                    )
                )
                for ci in range(4)
            ]
            scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div class="dark-win" id="{sid}-term" style="position:absolute; top:156px; left:44px; width:632px;">
      <div class="mac-bar"><span class="dot-r"></span><span class="dot-y"></span><span class="dot-g"></span><span class="mac-url">~ — zsh</span></div>
      <div style="padding:24px 26px; font-family:'Consolas', 'Courier New', monospace; font-size:20px; line-height:1.65;">
        <div style="color:#9CA3AF; font-size:17px;"># 1 seule commande dans ton terminal</div>
        <div style="margin-top:8px;"><span style="color:#22C55E; font-weight:800;">❯</span> <span id="{sid}-cmd" style="color:#F9FAFB; font-weight:700;"></span><span id="{sid}-caret" style="display:inline-block; width:11px; height:22px; background:#5959D4; vertical-align:middle; margin-left:3px;"></span></div>
        <div id="{sid}-out" style="margin-top:14px; color:#34D399; font-size:18px; opacity:0;">{out_str}</div>
      </div>
    </div>
    <div style="position:absolute; top:456px; left:40px; right:40px; display:flex; justify-content:center; gap:12px;" id="{sid}-chips">
      <div class="white-card chip-vec">{chip_icons[0]}{html.escape(str(chips[0])[:10])}</div>
      <div class="white-card chip-vec">{chip_icons[1]}{html.escape(str(chips[1] if len(chips)>1 else 'CSV')[:10])}</div>
      <div class="white-card chip-vec">{chip_icons[2]}{html.escape(str(chips[2] if len(chips)>2 else 'Doc')[:10])}</div>
      <div class="white-card chip-vec">{chip_icons[3]}{html.escape(str(chips[3] if len(chips)>3 else 'Audio')[:10])}</div>
    </div>
  </section>""")
            for ti in range(12):
                evs.append((round(0.38 + ti * 0.11, 3), "keytick", 0.35))
            evs.append((2.05, "ding", 0.44))
            cmd_json = json.dumps(cmd_str, ensure_ascii=False)
            js_bind_blocks.append(f"""
  (function() {{
    const s = {sc_start:.4f}, e = {sc_end:.4f}, cmd = {cmd_json};
    master.fromTo('#{sid}-term', {{ y: 30, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.30, ease: 'power3.out' }}, s + 0.06);
    master.fromTo('#{sid}-chips .white-card', {{ scale: 0.72, opacity: 0 }}, {{ scale: 1, opacity: 1, stagger: 0.09, duration: 0.26, ease: 'back.out(1.8)' }}, s + 0.28);
    master.to('#{sid}-out', {{ opacity: 1, duration: 0.24 }}, s + 2.02);
    onSeekCallbacks.push(t => {{
      if (t >= s && t < e) {{
        const tp = Math.min(1, Math.max(0, (t - (s + 0.38)) / 1.48));
        const ce = document.getElementById('{sid}-cmd');
        const ca = document.getElementById('{sid}-caret');
        if (ce) ce.textContent = cmd.slice(0, Math.floor(tp * cmd.length));
        if (ca) ca.style.opacity = (Math.floor(t * 4) % 2 === 0) ? '1' : '0.2';
      }}
    }});
  }})();""")

        elif st in ("grid", "checklist"):
            code_lines = d.get("code_lines") or [
                "from outil import Convertisseur",
                "app = Convertisseur()",
                'res = app.run("dossier/")',
            ]
            code_html = "<br/>".join(html.escape(str(x)[:48]) for x in code_lines[:3])
            badge_g = html.escape(str(d.get("badge_text") or "50 fichiers ✓ • 1 seul script")[:36])
            cells = "".join(
                f'<div class="gcell" id="{sid}-gc-{i}"><span class="gnum">{i+1}</span><span class="gchk">✓</span></div>'
                for i in range(50)
            )
            scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div class="dark-win" id="{sid}-code" style="position:absolute; top:144px; left:58px; width:604px; padding:16px 22px; font-family:'Consolas', monospace; font-size:17px; line-height:1.5; color:#E5E7EB;">{code_html}</div>
    <div style="position:absolute; top:280px; left:58px; width:604px;"><div class="grid50">{cells}</div></div>
    <div style="position:absolute; top:576px; width:720px; text-align:center;"><div class="tilt-badge-green" id="{sid}-badge">{badge_g}</div></div>
  </section>""")
            for gi in range(7):
                evs.append((round(0.66 + gi * 0.16, 3), "keytick", 0.28))
            evs.append((1.90, "ding", 0.46))
            js_bind_blocks.append(f"""
  (function() {{
    const s = {sc_start:.4f}, e = {sc_end:.4f};
    master.fromTo('#{sid}-code', {{ y: -20, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.28 }}, s + 0.06);
    master.fromTo('#{sid}-badge', {{ scale: 0.6, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.30, ease: 'back.out(2.0)' }}, s + 1.88);
    onSeekCallbacks.push(t => {{
      if (t >= s && t < e) {{
        const gp = Math.min(1, Math.max(0, (t - (s + 0.66)) / 1.24));
        const nDone = Math.floor(gp * 50);
        for (let i = 0; i < 50; i++) {{
          const c = document.getElementById('{sid}-gc-' + i);
          if (c) c.className = (i < nDone) ? 'gcell done' : 'gcell';
        }}
      }}
    }});
  }})();""")

        elif st == "outro" or idx == n_scenes - 1:
            cta_kw = str(d.get("cta_keyword") or "DOC").strip().upper()[:14]
            dm1 = html.escape(str(d.get("dm1") or "Hey, voici le lien exact et la doc !")[:48])
            dm2 = html.escape(str(d.get("dm2") or "Et la commande prête à copier-coller.")[:48])
            thumb_html = f'<img src="{avatar_thumb}" style="width:50px; height:50px; border-radius:50%; border:2px solid #E2E0D8; object-fit:cover;" alt=""/>' if avatar_thumb else ""
            scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div class="white-card" id="{sid}-bar" style="position:absolute; top:132px; left:52px; width:616px; height:84px; border-radius:99px; padding:0 16px 0 18px; display:flex; align-items:center; justify-content:space-between;">
      <div style="display:flex; align-items:center; gap:14px;">{thumb_html}<span id="{sid}-typed" style="font-size:26px; font-weight:800; color:#161615;"></span></div>
      <div style="position:relative;">
        <div id="{sid}-btn" style="background:#5959D4; color:#FFFFFF; font-size:20px; font-weight:800; padding:13px 26px; border-radius:99px; min-width:128px; text-align:center;">Publier</div>
        <div id="{sid}-ripple" style="position:absolute; inset:-6px; border:3px solid #16A34A; border-radius:99px; opacity:0; transform:scale(0.8);"></div>
      </div>
    </div>
    <svg id="{sid}-cursor" style="position:absolute; left:470px; top:275px; width:38px; height:38px; z-index:40; opacity:0; filter:drop-shadow(0 5px 10px rgba(0,0,0,0.22));" viewBox="0 0 32 32" fill="none">
      <path d="M6 3L26 15L16 18L12 28L6 3Z" fill="#18181A" stroke="#FFFFFF" stroke-width="2.3" stroke-linejoin="round"/>
    </svg>
    <div class="dark-win" id="{sid}-dm1" style="position:absolute; top:254px; left:52px; width:616px; padding:18px 22px; display:flex; align-items:center; gap:16px; opacity:0;">
      {thumb_html}<div><div style="font-size:15px; color:#A1A1AA; font-weight:600;">{html.escape(handle)} • maintenant</div><div style="font-size:20px; font-weight:800; color:#FFFFFF; margin-top:2px;">{dm1}</div></div>
    </div>
    <div class="dark-win" id="{sid}-dm2" style="position:absolute; top:370px; left:52px; width:616px; padding:18px 22px; display:flex; align-items:center; gap:16px; opacity:0;">
      {thumb_html}<div><div style="font-size:15px; color:#A1A1AA; font-weight:600;">{html.escape(handle)} • maintenant</div><div style="font-size:20px; font-weight:800; color:#FFFFFF; margin-top:2px;">{dm2}</div></div>
    </div>
  </section>""")
            evs.extend([(0.36, "keytick", 0.45), (1.34, "ui_click", 0.50), (1.78, "ui_pop", 0.44), (2.25, "ding", 0.44)])
            cta_json = json.dumps(cta_kw, ensure_ascii=False)
            js_bind_blocks.append(f"""
  (function() {{
    const s = {sc_start:.4f}, ctaStr = {cta_json};
    master.fromTo('#{sid}-bar', {{ scale: 0.92, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.30, ease: 'back.out(1.6)' }}, s + 0.06);
    master.fromTo('#{sid}-cursor', {{ left: 455, top: 285, opacity: 0 }}, {{ left: 584, top: 175, opacity: 1, duration: 0.45, ease: 'power3.out' }}, s + 0.86);
    master.to('#{sid}-cursor', {{ scale: 0.82, duration: 0.08, yoyo: true, repeat: 1 }}, s + 1.34);
    master.to('#{sid}-btn', {{ scale: 0.91, duration: 0.08, yoyo: true, repeat: 1 }}, s + 1.34);
    master.fromTo('#{sid}-ripple', {{ opacity: 0.85, scale: 0.88 }}, {{ opacity: 0, scale: 1.35, duration: 0.38, ease: 'power2.out' }}, s + 1.36);
    master.to('#{sid}-cursor', {{ opacity: 0, top: 215, duration: 0.25 }}, s + 1.62);
    master.fromTo('#{sid}-dm1', {{ y: -22, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.30, ease: 'back.out(1.5)' }}, s + 1.78);
    master.fromTo('#{sid}-dm2', {{ y: -22, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.30, ease: 'back.out(1.5)' }}, s + 2.26);
    onSeekCallbacks.push(t => {{
      if (t >= s) {{
        const cp = Math.min(1, Math.max(0, (t - (s + 0.34)) / 0.55));
        const nc = Math.floor(cp * ctaStr.length);
        const clicked = t >= (s + 1.38);
        const typedEl = document.getElementById('{sid}-typed');
        const btnEl = document.getElementById('{sid}-btn');
        if (typedEl) {{
          typedEl.textContent = nc > 0 ? ctaStr.slice(0, nc) : 'Ajouter un commentaire...';
          typedEl.style.color = clicked ? '#6B7280' : (nc > 0 ? '#161615' : '#9C9990');
        }}
        if (btnEl) {{
          btnEl.textContent = clicked ? '✓ Envoyé' : 'Publier';
          btnEl.style.background = clicked ? '#16A34A' : '#5959D4';
        }}
      }}
    }});
  }})();""")

        else:
            # big_stat / versus / ranking_bars / fallback benchmark table
            tbl_title = html.escape(str(d.get("table_title") or d.get("card_label") or title_str)[:42])
            r1_lbl = html.escape(str(d.get("left_title") or "Méthode classique")[:24])
            r1_val = html.escape(str(d.get("left_value") or "80 000")[:14])
            r1_ctx = html.escape(str(d.get("left_sub") or "92 % saturé")[:18])
            r2_lbl = html.escape(str(d.get("right_title") or "Avec l'outil")[:24])
            r2_val = html.escape(str(d.get("right_value") or "8 000")[:14])
            r2_ctx = html.escape(str(d.get("right_sub") or "-90 % ✓")[:18])
            scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div class="white-card" id="{sid}-doc" style="position:absolute; top:154px; left:42px; width:636px; overflow:hidden;">
      <div class="mac-bar"><span class="dot-r"></span><span class="dot-y"></span><span class="dot-g"></span><span class="mac-url">docs • comparatif réel</span></div>
      <div style="padding:24px 28px; position:relative;">
        <div style="font-size:23px; font-weight:900; margin-bottom:16px;">{tbl_title}</div>
        <table style="width:100%; border-collapse:collapse; font-size:19px;">
          <thead><tr style="border-bottom:2px solid #E7E5E0; text-align:left; color:#78766F; font-size:15px;">
            <th style="padding-bottom:10px;">MÉTHODE</th><th style="padding-bottom:10px;">MESURE</th><th style="padding-bottom:10px;">GAIN</th>
          </tr></thead>
          <tbody>
            <tr style="border-bottom:1px solid #F0EEE9;">
              <td style="padding:18px 0; font-weight:700;">{r1_lbl}</td>
              <td style="padding:18px 0; font-weight:800; color:#DC2626;">
                <span style="position:relative; display:inline-block; padding:3px 12px;">{r1_val}
                  <svg style="position:absolute; left:-10px; top:-8px; width:calc(100% + 20px); height:calc(100% + 16px); pointer-events:none; overflow:visible;" viewBox="0 0 130 52" preserveAspectRatio="none" fill="none">
                    <ellipse id="{sid}-circle" cx="65" cy="26" rx="61" ry="22" stroke="#EF4444" stroke-width="4" stroke-linecap="round" stroke-dasharray="280" stroke-dashoffset="280" transform="rotate(-2 65 26)"/>
                  </svg>
                </span>
              </td>
              <td style="padding:18px 0; color:#DC2626; font-weight:700;">{r1_ctx}</td>
            </tr>
            <tr>
              <td style="padding:18px 0; font-weight:900;">{r2_lbl}</td>
              <td colspan="2" style="padding:18px 0;">
                <span style="position:relative; display:inline-flex; align-items:center; gap:44px; padding:4px 14px; margin-left:-14px;">
                  <span id="{sid}-hl" style="position:absolute; left:0; top:0; bottom:0; width:0%; background:rgba(22,163,74,0.18); border-radius:10px;"></span>
                  <span style="position:relative; font-weight:900; color:#16A34A; font-size:24px;">{r2_val}</span>
                  <span style="position:relative; font-weight:900; color:#16A34A; font-size:20px;">{r2_ctx}</span>
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>""")
            evs.extend([(0.78, "marker", 0.50), (1.60, "ding", 0.44)])
            js_bind_blocks.append(f"""
  (function() {{
    const s = {sc_start:.4f};
    master.fromTo('#{sid}-doc', {{ y: 30, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.30, ease: 'power3.out' }}, s + 0.06);
    master.to('#{sid}-circle', {{ strokeDashoffset: 0, duration: 0.46, ease: 'power2.inOut' }}, s + 0.78);
    master.to('#{sid}-hl', {{ width: '100%', duration: 0.42, ease: 'power2.out' }}, s + 1.58);
  }})();""")

        scene_events[sid] = evs

    chibi_imgs_html = "".join(
        f'<img src="{html.escape(uri)}" class="chibi-pose" id="chibi-{name}" alt="" />'
        for name, uri in chibi_uris.items() if uri
    )

    html_doc = f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8" />
<style>
  @font-face {{ font-family: 'InterVar'; src: url('{font_inter}') format('truetype'); font-weight: 100 900; }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{ width: 720px; height: 1280px; overflow: hidden; background: #F3F1ED; font-family: 'InterVar', sans-serif; color: #161615; }}
  #canvas {{
    position: relative; width: 720px; height: 1280px; overflow: hidden;
    background-color: #F3F1ED;
    background-image: linear-gradient(to right, #E8E6E2 1px, transparent 1px), linear-gradient(to bottom, #E8E6E2 1px, transparent 1px);
    background-size: 40px 40px;
  }}
  .bp-arcs {{ position: absolute; inset: 0; width: 720px; height: 1280px; pointer-events: none; z-index: 1; }}
  #top-rail {{ position: absolute; top: 54px; left: 66px; width: 588px; height: 66px; z-index: 20; opacity: 0; }}
  .rail-line-bg {{ position: absolute; top: 13px; left: 74px; width: 440px; height: 2.5px; background: #D7D5CE; }}
  .rail-line-fill {{ position: absolute; top: 13px; left: 74px; width: 0px; height: 2.5px; background: #5D5AD2; }}
  .rail-nodes {{ display: flex; justify-content: space-between; position: relative; width: 100%; }}
  .rail-node {{ display: flex; flex-direction: column; align-items: center; width: 148px; }}
  .rail-dot {{ width: 22px; height: 22px; border-radius: 50%; background: #F3F1ED; border: 2.5px solid #CECCC4; }}
  .rail-dot.active {{ background: #5D5AD2; border-color: #5D5AD2; box-shadow: 0 0 0 6px rgba(93,90,210,0.18); }}
  .rail-lbl {{ margin-top: 9px; font-size: 19px; font-weight: 600; color: #9C9990; white-space: nowrap; }}
  .rail-lbl.active {{ color: #5D5AD2; font-weight: 800; }}
  .scene {{ position: absolute; inset: 0; z-index: 10; opacity: 0; pointer-events: none; }}
  .white-card {{ background: #FFFFFF; border-radius: 18px; border: 1px solid rgba(22,22,21,0.07); box-shadow: 0 14px 34px rgba(22,22,21,0.08); }}
  .dark-win {{ background: #1B1B1D; color: #F5F5F3; border-radius: 18px; box-shadow: 0 18px 40px rgba(0,0,0,0.22); overflow: hidden; }}
  .mac-bar {{ display: flex; align-items: center; padding: 11px 16px; gap: 8px; border-bottom: 1px solid rgba(0,0,0,0.06); background: #FFFFFF; }}
  .dark-win .mac-bar {{ border-bottom: 1px solid rgba(255,255,255,0.08); background: #232326; }}
  .dot-r {{ width: 11px; height: 11px; border-radius: 50%; background: #FF5F56; }}
  .dot-y {{ width: 11px; height: 11px; border-radius: 50%; background: #FFBD2E; }}
  .dot-g {{ width: 11px; height: 11px; border-radius: 50%; background: #27C93F; }}
  .mac-url {{ margin-left: 10px; font-size: 15px; font-weight: 600; color: #78766F; background: #F4F3EF; padding: 3px 14px; border-radius: 8px; }}
  .dark-win .mac-url {{ background: transparent; color: #9CA3AF; margin: 0 auto; }}
  .tilt-badge-black {{ display: inline-block; background: #18181A; color: #FFF; font-size: 20px; font-weight: 800; padding: 8px 18px; border-radius: 12px; transform: rotate(-2.5deg); }}
  .tilt-badge-green {{ display: inline-block; background: #16A34A; color: #FFF; font-size: 21px; font-weight: 800; padding: 8px 20px; border-radius: 12px; transform: rotate(-1.8deg); box-shadow: 0 8px 20px rgba(22,163,74,0.25); }}
  .hero-indigo-pill {{ display: inline-block; background: #5959D4; color: #FFF; font-size: 40px; font-weight: 800; padding: 10px 28px 12px; border-radius: 16px; transform: rotate(-2.2deg); box-shadow: 0 7px 0 #3E3DA8; }}
  #sub-band {{ position: absolute; left: 32px; width: 656px; top: 880px; text-align: center; z-index: 30; font-size: 38px; font-weight: 800; line-height: 1.44; letter-spacing: -0.024em; }}
  .beat-box {{ display: none; width: 100%; }}
  .beat-box.active {{ display: block; }}
  .unit-wrap {{ display: inline-block; white-space: nowrap; margin: 0 2px; }}
  .sub-word {{ position: relative; display: inline-block; margin: 0 4px; padding: 2px 3px; color: #B4B1A9; }}
  .sub-word.is-pill {{ margin: 0 10px 0 9px; padding: 2px 5px; white-space: nowrap; }}
  .out-punct {{ display: inline-block; color: #B4B1A9; margin-left: -13px; margin-right: 17px; font-weight: 800; position: relative; z-index: 3; }}
  .out-punct.pill-adj {{ color: #161615; margin-left: 2px; margin-right: 2px; }}
  .sub-word .w-txt {{ position: relative; z-index: 2; }}
  .sub-word.spoken {{ color: #161615; }}
  .sub-word.pill-on {{ color: #FFFFFF !important; }}
  .pill-bg {{ position: absolute; inset: -2px -10px -4px -10px; background: #5959D4; border-radius: 12px; box-shadow: 0 5px 0 #3D3CA6; z-index: 1; opacity: 0; transform: rotate(-2.1deg) scale(0.45); }}
  #chibi-stage {{ position: absolute; left: 0; bottom: 0; width: 720px; height: 480px; z-index: 25; pointer-events: none; transform: translateY(500px); }}
  #lavender-box {{ position: absolute; left: 68px; bottom: 0; width: 584px; height: 225px; background: #B5B8C1; border-radius: 6px 6px 0 0; }}
  #chibi-breathe-wrap {{ position: absolute; inset: 0; transform-origin: 50% 100%; }}
  .chibi-pose {{ position: absolute; left: 50%; bottom: 0; transform: translateX(-50%); height: 435px; width: auto; opacity: 0; }}
  .grid50 {{ display: grid; grid-template-columns: repeat(10, 1fr); gap: 8px; width: 604px; margin: 0 auto; }}
  .gcell {{ height: 46px; background: #FFF; border: 1.8px solid #DCDAD3; border-radius: 9px; display: flex; align-items: center; justify-content: center; font-size: 15px; font-weight: 700; color: #8C8980; }}
  .gcell .gchk {{ display: none; font-size: 20px; font-weight: 900; color: #16A34A; }}
  .gcell.done {{ background: #ECFDF3; border-color: #22C55E; }}
  .gcell.done .gnum {{ display: none; }}
  .gcell.done .gchk {{ display: inline; }}
  .chip-vec {{ padding: 11px 18px; font-size: 18px; font-weight: 800; display: flex; align-items: center; gap: 9px; }}
</style>
</head>
<body>
<div id="canvas">
  <svg class="bp-arcs" viewBox="0 0 720 1280" fill="none">
    <circle cx="-120" cy="620" r="640" stroke="#DCD9D2" stroke-width="1.5"/>
    <circle cx="840" cy="340" r="590" stroke="#DCD9D2" stroke-width="1.5"/>
  </svg>
  <div id="top-rail">
    <div class="rail-line-bg"></div><div class="rail-line-fill" id="rail-fill"></div>
    <div class="rail-nodes">
      <div class="rail-node"><div class="rail-dot" id="rdot-1"></div><div class="rail-lbl" id="rlbl-1">{html.escape(rail_labels[0])}</div></div>
      <div class="rail-node"><div class="rail-dot" id="rdot-2"></div><div class="rail-lbl" id="rlbl-2">{html.escape(rail_labels[1])}</div></div>
      <div class="rail-node"><div class="rail-dot" id="rdot-3"></div><div class="rail-lbl" id="rlbl-3">{html.escape(rail_labels[2])}</div></div>
    </div>
  </div>
  {"".join(scenes_html)}
  <div id="sub-band">{"".join(beats_html_list)}</div>
  <div id="chibi-stage"><div id="lavender-box"></div><div id="chibi-breathe-wrap">{chibi_imgs_html}</div></div>
</div>
<script src="{gsap_uri}"></script>
<script>
  const SCENES = {json.dumps(scenes_js_data, ensure_ascii=False)};
  const BEATS = {json.dumps(beats_js_meta, ensure_ascii=False)};
  const onSeekCallbacks = [];
  function fmtFrInt(n) {{ return String(Math.round(n)).replace(/\\B(?=(\\d{{3}})+(?!\\d))/g, ' '); }}
  gsap.ticker.remove(gsap.updateRoot);
  const master = gsap.timeline({{ paused: true }});

  SCENES.forEach((sc, idx) => {{
    const el = document.querySelector('#scene-' + sc.id);
    if (idx === 0) master.set(el, {{ opacity: 1, y: 0 }}, 0);
    else master.fromTo(el, {{ opacity: 0, y: 16 }}, {{ opacity: 1, y: 0, duration: 0.18, ease: 'power2.out' }}, sc.start);
    if (idx < SCENES.length - 1) master.to(el, {{ opacity: 0, y: -12, duration: 0.15, ease: 'power2.in' }}, Math.max(sc.start + 0.3, sc.end - 0.15));

    if (sc.chibi) {{
      master.to('#chibi-stage', {{ y: 0, duration: 0.34, ease: 'back.out(1.18)' }}, sc.start);
      master.set('.chibi-pose', {{ opacity: 0 }}, sc.start);
      master.set('#chibi-' + sc.chibi, {{ opacity: 1 }}, sc.start);
      master.to('#sub-band', {{ top: 676, duration: 0.24, ease: 'power2.out' }}, sc.start);
    }} else {{
      master.to('#chibi-stage', {{ y: 500, duration: 0.30, ease: 'power2.in' }}, sc.start);
      master.to('#sub-band', {{ top: 880, duration: 0.24, ease: 'power2.out' }}, sc.start);
    }}
    if (sc.rail > 0) {{
      master.to('#top-rail', {{ opacity: 1, duration: 0.24 }}, sc.start);
      const fillW = sc.rail === 1 ? 0 : (sc.rail === 2 ? 220 : 440);
      master.to('#rail-fill', {{ width: fillW, duration: 0.35, ease: 'power2.out' }}, sc.start);
    }} else {{
      master.to('#top-rail', {{ opacity: 0, duration: 0.20 }}, sc.start);
    }}
  }});

  BEATS.forEach(bt => bt.units.forEach(u => {{
    if (u.pill) {{
      master.fromTo('#' + u.id + '-bg', {{ opacity: 0, scale: 0.38, rotation: -6 }}, {{ opacity: 1, scale: 1.0, rotation: -2.1, duration: 0.22, ease: 'back.out(2.5)' }}, u.a);
    }}
  }}));

  {"".join(js_bind_blocks)}

  const breatheEl = document.getElementById('chibi-breathe-wrap');
  window.__seek = function(t) {{
    gsap.updateRoot(t);
    master.time(t);
    if (breatheEl) {{
      const bobY = Math.sin(t * 3.6) * 3.8;
      const swayR = Math.sin(t * 2.1) * 0.75;
      breatheEl.style.transform = `translateY(${{bobY.toFixed(2)}}px) rotate(${{swayR.toFixed(2)}}deg)`;
    }}
    const curSc = SCENES.find(s => t >= s.start && t < s.end) || SCENES[SCENES.length - 1];
    for (let r = 1; r <= 3; r++) {{
      const d = document.getElementById('rdot-' + r);
      const l = document.getElementById('rlbl-' + r);
      if (d) d.className = (curSc.rail >= r) ? 'rail-dot active' : 'rail-dot';
      if (l) l.className = (curSc.rail === r) ? 'rail-lbl active' : 'rail-lbl';
    }}
    for (const cb of onSeekCallbacks) cb(t);
    for (const bt of BEATS) {{
      const bEl = document.getElementById(bt.id);
      const isAct = (t >= bt.start && t < bt.end);
      if (bEl) bEl.className = isAct ? 'beat-box active' : 'beat-box';
      if (isAct) {{
        for (const u of bt.units) {{
          const uEl = document.getElementById(u.id);
          const spoken = t >= (u.a - 0.015);
          if (u.pill) {{
            if (uEl) uEl.className = spoken ? 'sub-word is-pill spoken pill-on' : 'sub-word is-pill';
            if (u.hasPunct) {{
              const pEl = document.getElementById(u.id + '-p');
              if (pEl) pEl.className = spoken ? 'out-punct pill-adj' : 'out-punct';
            }}
          }} else if (uEl) {{
            uEl.className = spoken ? 'sub-word spoken' : 'sub-word';
          }}
        }}
      }}
    }}
  }};
  window.__seek(0);
</script>
</body>
</html>"""

    out_html = work_dir / "composition_chibi.html"
    out_html.write_text(html_doc, encoding="utf-8")
    return out_html, scene_events
