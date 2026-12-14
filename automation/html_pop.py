"""HTML5/CSS3/GSAP template generator for 'pop' (Neo-Brutalist + Mascot) videos."""

from __future__ import annotations

import html
import json
import pathlib
from typing import Any

from automation.html_utils import (
    _safe_float,
    _smart_truncate,
    _snap_to_word,
    collect_clean_icon_uris,
    collect_screenshot_uris,
    extract_cta_keyword,
    format_stat_value,
    pick_asset_uri,
)
from automation.schema import SceneSpec, VideoStoryboard

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

_POP_COLORS: dict[str, str] = {
    "yellow": "#FFD43B",
    "green": "#51CF66",
    "peach": "#FFA94D",
    "blue": "#74C0FC",
    "white": "#FFFFFF",
    "orange": "#FF922B",
    "red": "#FF6B6B",
    "gray": "#E9ECEF",
}


def _uri(path: pathlib.Path | None) -> str:
    if path and path.is_file():
        return path.resolve().as_uri()
    return ""


def _mascot_svg(expr: str = "wink", badge: str = "IA") -> str:
    eyes = {
        "wink": '<circle cx="44" cy="48" r="5" fill="#181818"/><path d="M62 48 Q68 42 74 48" stroke="#181818" stroke-width="4" stroke-linecap="round"/>',
        "happy": '<path d="M38 48 Q44 41 50 48" stroke="#181818" stroke-width="4" stroke-linecap="round"/><path d="M62 48 Q68 41 74 48" stroke="#181818" stroke-width="4" stroke-linecap="round"/>',
        "worry": '<circle cx="44" cy="48" r="5" fill="#181818"/><circle cx="68" cy="48" r="5" fill="#181818"/><path d="M36 39 L49 43 M76 39 L63 43" stroke="#181818" stroke-width="3.2" stroke-linecap="round"/>',
    }.get(expr, '<circle cx="44" cy="48" r="5.5" fill="#181818"/><circle cx="68" cy="48" r="5.5" fill="#181818"/>')
    mouth = '<path d="M46 66 Q56 60 66 66" stroke="#181818" stroke-width="3.8" stroke-linecap="round"/>' if expr == "worry" else '<path d="M44 62 Q56 74 68 62" stroke="#181818" stroke-width="4" stroke-linecap="round"/>'
    b_txt = html.escape(str(badge or "IA")[:3].upper())
    return f"""<svg width="112" height="112" viewBox="0 0 112 112" fill="none">
      <rect x="14" y="16" width="84" height="82" rx="22" fill="#FFD43B" stroke="#181818" stroke-width="4.5"/>
      <rect x="18" y="20" width="76" height="74" rx="18" fill="#FFF3BF"/>
      {eyes}{mouth}
      <rect x="66" y="6" width="38" height="24" rx="10" fill="#FF6B6B" stroke="#181818" stroke-width="3.5"/>
      <text x="85" y="22" text-anchor="middle" fill="#FFF" font-size="13" font-weight="900" font-family="InterVar,sans-serif">{b_txt}</text>
    </svg>"""


def _build_sub_chunks(words: list[tuple[str, float, float]], sc_start: float) -> list[dict[str, Any]]:
    raw_chunks: list[list[tuple[str, float, float]]] = []
    cur: list[tuple[str, float, float]] = []
    for w in words:
        cur.append(w)
        txt = " ".join(x[0] for x in cur)
        if len(cur) >= 3 or len(txt) >= 22 or w[0].endswith((",", ".", ":", "!", "?", "…")):
            raw_chunks.append(cur)
            cur = []
    if cur:
        raw_chunks.append(cur)
    return [
        {
            "start": round(sc_start + float(ch[0][1]), 4),
            "words": [
                {"t": w[0], "a": round(sc_start + float(w[1]), 4), "b": round(sc_start + float(w[2]), 4)}
                for w in ch
            ],
        }
        for ch in raw_chunks
    ]


def build_pop_html(
    storyboard: VideoStoryboard,
    brand: dict[str, Any],
    timeline: list[dict[str, Any]],
    word_timings_by_scene: dict[str, list[tuple[str, float, float]]],
    work_dir: pathlib.Path,
) -> tuple[pathlib.Path, dict[str, list[tuple[float, str, float]]]]:
    """Build GSAP HTML composition for neo-brutalist 'pop' (video-explicatif-tiktok style)."""
    font_inter = _uri(REPO_ROOT / "fonts" / "Inter[opsz,wght].ttf")
    gsap_uri = _uri(REPO_ROOT / "assets" / "vendor" / "gsap.min.js")
    if not gsap_uri:
        raise FileNotFoundError("assets/vendor/gsap.min.js introuvable pour le rendu Pop.")

    media_dir = work_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    ctx = storyboard.context_assets or {}
    screenshot_uris = collect_screenshot_uris(ctx)
    icon_uris = collect_clean_icon_uris(ctx, media_dir)
    user_media_uri = screenshot_uris[0] if screenshot_uris else ""

    scene_divs: list[str] = []
    scene_events: dict[str, list[tuple[float, str, float]]] = {}
    js_blocks: list[str] = []
    sub_map: dict[str, list[dict[str, Any]]] = {}

    for idx, entry in enumerate(timeline):
        sid = entry["id"]
        sc: SceneSpec = entry["scene"]
        sc_start = float(entry["start"])
        sc_dur = float(entry["D"])
        words = word_timings_by_scene.get(sid, [])
        sub_map[sid] = _build_sub_chunks(words, sc_start)
        evs: list[tuple[float, str, float]] = []
        if idx > 0:
            evs.append((0.02, "whoosh", 0.34))

        d = sc.data or {}
        st = sc.type
        kicker = html.escape(_smart_truncate(sc.kicker or storyboard.topic, 26).upper())
        t_lines = sc.title_lines or [[(storyboard.topic[:18].upper(), "ink")]]
        title_html = "".join(
            '<div class="pop-tline">'
            + " ".join(f'<span class="pt-{seg[1]}">{html.escape(seg[0])}</span>' for seg in row)
            + "</div>"
            for row in t_lines[:2]
        )
        expr = str(d.get("mascot_expr") or ("worry" if st == "limitation" else "wink"))
        m_lbl = str(d.get("mascot_label") or "IA")

        if st == "outro":
            cta_kw = extract_cta_keyword(d, sc.display)
            l1 = html.escape(str(d.get("line1") or sc.kicker or brand.get("brand_name", "ACTU TECH").split("/")[0].strip().upper()))
            l2 = html.escape(str(d.get("line2") or d.get("dm1") or "ABONNE-TOI"))
            cta = html.escape(str(d.get("cta") or (f"Commente {cta_kw}" if cta_kw else "ABONNE-TOI")))
            scene_divs.append(f"""
  <section class="scene scene-red" id="scene-{sid}">
    <div style="margin-top:210px; text-align:center;">
      <div class="pop-mascot" id="{sid}-masc">{_mascot_svg("happy", m_lbl)}</div>
      <div class="pop-hero-w" id="{sid}-l1">{l1}</div>
      <div class="pop-hero-y" id="{sid}-l2">{l2}</div>
      <div class="pop-cta" id="{sid}-cta">{cta} ★</div>
    </div>
  </section>""")
            evs.extend([(0.15, "chime", 0.55), (0.60, "ui_pop", 0.48)])
            js_blocks.append(f"""
    master.fromTo('#{sid}-masc', {{ scale: 0.4, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.36, ease: 'back.out(2.2)' }}, {sc_start:.4f} + 0.08);
    master.fromTo(['#{sid}-l1', '#{sid}-l2'], {{ y: 24, opacity: 0 }}, {{ y: 0, opacity: 1, stagger: 0.14, duration: 0.30 }}, {sc_start:.4f} + 0.16);
    master.fromTo('#{sid}-cta', {{ scale: 0.6, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.32, ease: 'back.out(2.0)' }}, {sc_start:.4f} + 0.50);""")
            scene_events[sid] = evs
            continue

        body_html = ""
        if st == "hook":
            badge = html.escape(str(d.get("badge_text") or sc.kicker or "À SAVOIR !")[:20])
            hook_shot = pick_asset_uri(d.get("screenshot_index"), screenshot_uris, fallback=user_media_uri)
            hook_ic = pick_asset_uri(d.get("left_icon_index") or d.get("icon_index"), icon_uris)
            if hook_shot:
                media_box = f'<div class="pop-card" style="padding:10px; background:#FFF; margin-top:22px;"><img src="{html.escape(hook_shot)}" style="width:100%; max-height:300px; object-fit:cover; border-radius:10px;" alt=""/></div>'
            elif hook_ic:
                media_box = f'<div class="pop-card" style="background:#FFD43B; margin-top:24px; padding:24px; display:flex; align-items:center; justify-content:center; gap:18px;"><img src="{html.escape(hook_ic)}" style="width:82px;height:82px;object-fit:contain;" alt=""/><span style="font-size:26px; font-weight:900;">{html.escape(_smart_truncate(str(d.get("hook_question") or storyboard.topic), 36))}</span></div>'
            else:
                media_box = f'<div class="pop-card" style="background:#FFD43B; margin-top:24px; padding:26px; text-align:center; font-size:28px; font-weight:900;">⚡ {html.escape(_smart_truncate(str(d.get("hook_question") or storyboard.topic), 42))}</div>'
            body_html = f"""
      <div style="display:flex; justify-content:space-between; align-items:center; margin-top:16px;">
        <div class="pop-badge" style="background:#FF6B6B; color:#FFF;">{badge}</div>
        <div class="pop-mascot" id="{sid}-masc">{_mascot_svg(expr, m_lbl)}</div>
      </div>
      {media_box}"""
            evs.append((0.18, "ui_pop", 0.46))

        elif st == "window" or (d.get("screenshot_index") is not None and screenshot_uris):
            panels = d.get("panels") if isinstance(d.get("panels"), list) and d.get("panels") else None
            p0 = panels[0] if panels and isinstance(panels[0], dict) else d
            shot_u = pick_asset_uri(p0.get("screenshot_index"), screenshot_uris)
            ic_u = pick_asset_uri(p0.get("icon_index"), icon_uris)
            win_t = html.escape(_smart_truncate(str(p0.get("title") or d.get("window_title") or sc.kicker or storyboard.topic), 32))
            badge_w = html.escape(_smart_truncate(str(p0.get("badge_text") or d.get("badge_text") or ""), 28))
            ic_chip = f'<img src="{html.escape(ic_u)}" style="width:42px;height:42px;object-fit:contain;" alt=""/>' if ic_u else ""
            if shot_u:
                inner_w = f'<img src="{html.escape(shot_u)}" style="width:100%; height:340px; object-fit:cover; border-radius:10px; display:block; transform:scale(1.04);" alt=""/>'
            else:
                p_sub = html.escape(_smart_truncate(str(p0.get("subtitle") or sc.display), 64))
                inner_w = f'<div style="padding:30px 20px; display:flex; align-items:center; gap:20px; background:#FFF3BF; border-radius:10px;">{f"<img src={chr(34)}{html.escape(ic_u)}{chr(34)} style={chr(34)}width:92px;height:92px;object-fit:contain;{chr(34)} alt={chr(34)}{chr(34)}/>" if ic_u else ""}<div><div style="font-size:28px;font-weight:900;">{win_t}</div><div style="font-size:19px;font-weight:700;margin-top:8px;">{p_sub}</div></div></div>'
            body_html = f"""
      <div class="pop-card" id="{sid}-c0" style="background:#FFF; margin-top:20px; padding:12px;">
        <div style="display:flex; align-items:center; gap:10px; padding:4px 8px 10px;">{ic_chip}<span style="font-size:22px; font-weight:900;">{win_t}</span></div>
        <div style="overflow:hidden; border-radius:10px;">{inner_w}</div>
      </div>
      {f'<div style="margin-top:18px; text-align:center;"><span class="pop-badge" style="background:#51CF66; color:#181818; font-size:22px;">{badge_w}</span></div>' if badge_w else ''}"""
            evs.append((0.24, "ui_pop", 0.46))

        elif st == "big_stat":
            val = html.escape(format_stat_value(d, sc.kicker or "0"))
            lbl = html.escape(str(d.get("card_label") or sc.kicker or "IMPACT MESURÉ")[:32])
            stat_ic = pick_asset_uri(d.get("icon_index"), icon_uris)
            body_html = f"""
      <div class="pop-card" id="{sid}-c0" style="background:#FFD43B; margin-top:24px; padding:30px 26px; text-align:center;">
        {f'<div style="margin-bottom:10px;"><img src="{html.escape(stat_ic)}" style="width:74px;height:74px;object-fit:contain;" alt=""/></div>' if stat_ic else ''}
        <div style="font-size:82px; font-weight:900; line-height:1;">{val}</div>
        <div style="font-size:24px; font-weight:900; margin-top:14px;">{lbl}</div>
      </div>"""
            evs.append((0.30, "ding", 0.50))

        elif st == "versus":
            lt = html.escape(str(d.get("left_title") or "Avant")[:18])
            lv = html.escape(f"{d.get('left_value','')}{d.get('left_unit','')}"[:14])
            rt = html.escape(str(d.get("right_title") or "Après")[:18])
            rv = html.escape(f"{d.get('right_value','')}{d.get('right_unit','')}"[:14])
            body_html = f"""
      <div style="display:flex; gap:16px; margin-top:26px; align-items:stretch;">
        <div class="pop-card" id="{sid}-c0" style="flex:1; background:#FFF; padding:26px 18px; text-align:center;">
          <div style="font-size:20px; font-weight:800;">{lt}</div><div style="font-size:44px; font-weight:900; color:#FF6B6B; margin-top:12px;">{lv}</div>
        </div>
        <div class="pop-vs">VS</div>
        <div class="pop-card" id="{sid}-c1" style="flex:1; background:#51CF66; padding:26px 18px; text-align:center;">
          <div style="font-size:20px; font-weight:800;">{rt}</div><div style="font-size:44px; font-weight:900; margin-top:12px;">{rv}</div>
        </div>
      </div>"""
            evs.extend([(0.24, "ui_pop", 0.44), (0.65, "ui_pop", 0.44)])

        elif st in ("checklist", "limitation"):
            rows = d.get("rows") or d.get("pills") or [
                r for r in (d.get("struck_label"), d.get("card_title"), d.get("card_sub"), d.get("good_label"), d.get("bad_label")) if r
            ] or [sc.display]
            r_html = "".join(
                f'<div class="pop-row" id="{sid}-c{i}"><span>{"⚠️" if st=="limitation" and i==0 else "✅"}</span><span>{html.escape(_smart_truncate(str(r), 48))}</span></div>'
                for i, r in enumerate(rows[:4])
            )
            bg_c = "#FFA94D" if st == "limitation" else "#51CF66"
            body_html = f'<div class="pop-card" style="background:{bg_c}; margin-top:22px; padding:22px; display:flex; flex-direction:column; gap:14px;">{r_html}</div>'
            evs.append((0.30, "ui_click", 0.42))

        elif st in ("ranking_bars", "levels"):
            items = d.get("rows") or d.get("items") or [{"label": sc.kicker or "Étape 1", "fraction": 0.9}, {"label": "Étape 2", "fraction": 0.65}]
            bars_html = ""
            cols_l = ["#51CF66", "#FFD43B", "#74C0FC", "#FF6B6B"]
            for i, it in enumerate(items[:4]):
                lbl = html.escape(str(it.get("label") or it.get("title") or f"Niveau {i+1}")[:22])
                pct = int(max(15, min(100, (_safe_float(it.get("fraction"), 0.7) or 0.7) * 100)))
                bars_html += f'<div class="pop-card" id="{sid}-c{i}" style="background:#FFF; padding:14px 18px;"><div style="font-size:19px; font-weight:800; margin-bottom:8px;">{lbl}</div><div style="height:18px; background:#E9ECEF; border:3px solid #181818; border-radius:8px; overflow:hidden;"><div style="width:{pct}%; height:100%; background:{cols_l[i%4]};"></div></div></div>'
            body_html = f'<div style="display:flex; flex-direction:column; gap:14px; margin-top:20px;">{bars_html}</div>'
            evs.append((0.28, "ui_pop", 0.42))

        else:
            # cards4 / callout (use user icons if present; fallback neutral)
            flow_indices = d.get("flow_icons") if isinstance(d.get("flow_icons"), list) else []
            items = d.get("items")
            if not items and flow_indices:
                items = [{"title": str(d.get("flow_left_label") or "Tes outils"), "user_icon_index": flow_indices[0], "color": "yellow"}, {"title": str(d.get("flow_result") or d.get("badge_text") or sc.kicker or "Résultat"), "color": "green"}]
            if not items:
                cand = [{"title": str(x), "color": c} for x, c in ((d.get("line1"), "yellow"), (d.get("line2"), "green"), (d.get("flow_center"), "blue"), (d.get("flow_result"), "green")) if x]
                items = cand or [{"title": sc.kicker or storyboard.topic, "color": "yellow"}]
            c_html = ""
            pop_pal = ["#FFD43B", "#51CF66", "#74C0FC", "#FFA94D"]
            for i, it in enumerate(items[:4]):
                if isinstance(it, dict):
                    t = html.escape(_smart_truncate(str(it.get("title") or it.get("label") or "Info"), 28))
                    s_sub = html.escape(_smart_truncate(str(it.get("subtitle") or it.get("sub") or ""), 44))
                    bg = _POP_COLORS.get(str(it.get("color") or ""), pop_pal[i % len(pop_pal)])
                    u_ic_idx = it.get("user_icon_index") if it.get("user_icon_index") is not None else it.get("icon_index")
                    if u_ic_idx is None and i == 0 and d.get("icon_index") is not None:
                        u_ic_idx = d.get("icon_index")
                    ic_u = pick_asset_uri(u_ic_idx, icon_uris)
                else:
                    t, s_sub, bg, ic_u = html.escape(str(it)[:28]), "", pop_pal[i % len(pop_pal)], ""
                ic_tag = f'<img src="{html.escape(ic_u)}" style="width:50px;height:50px;object-fit:contain;flex-shrink:0;" alt=""/>' if ic_u else ""
                c_html += (
                    f'<div class="pop-card" id="{sid}-c{i}" style="background:{bg}; padding:14px 18px; display:flex; align-items:center; gap:14px;">'
                    f'{ic_tag}<div style="min-width:0;"><div style="font-size:22px; font-weight:900;">{t}</div>'
                    f'{f"<div style=margin-top:4px;font-size:17px;font-weight:700;>{s_sub}</div>" if s_sub else ""}</div></div>'
                )
            body_html = f'<div style="display:flex; flex-direction:column; gap:14px; margin-top:20px;">{c_html}</div>'
            evs.append((0.26, "ui_pop", 0.42))

        scene_divs.append(f"""
  <section class="scene" id="scene-{sid}">
    <div style="padding:74px 42px 0;">
      <div class="pop-kicker">{kicker}</div>
      {title_html}
      {body_html}
    </div>
  </section>""")
        t_pop = _snap_to_word(0.22, words)
        js_blocks.append(f"""
    master.fromTo('#scene-{sid} .pop-card, #scene-{sid} .pop-row', {{ y: 28, scale: 0.9, opacity: 0 }}, {{ y: 0, scale: 1, opacity: 1, stagger: 0.11, duration: 0.28, ease: 'back.out(1.9)' }}, {(sc_start + t_pop):.4f});""")
        scene_events[sid] = evs

    html_doc = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"/>
<style>
  @font-face {{ font-family: 'InterVar'; src: url('{font_inter}') format('truetype'); font-weight: 100 900; }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{ width: 720px; height: 1280px; overflow: hidden; background: #F4F0E6; font-family: 'InterVar', sans-serif; color: #181818; }}
  #canvas {{
    position: relative; width: 720px; height: 1280px; overflow: hidden;
    background-color: #F4F0E6;
    background-image: linear-gradient(to right, rgba(24,24,24,0.06) 1.5px, transparent 1.5px), linear-gradient(to bottom, rgba(24,24,24,0.06) 1.5px, transparent 1.5px);
    background-size: 48px 48px;
  }}
  .scene {{ position: absolute; inset: 0; opacity: 0; }}
  .scene-red {{ background: #FF6B6B; color: #FFFFFF; }}
  .pop-kicker {{ display: inline-block; background: #181818; color: #FFD43B; font-size: 16px; font-weight: 900; padding: 6px 14px; border-radius: 8px; margin-bottom: 14px; letter-spacing: 0.05em; }}
  .pop-tline {{ font-size: 46px; font-weight: 900; line-height: 1.08; letter-spacing: -0.02em; }}
  .pt-red {{ color: #E03131; }}
  .pt-ink {{ color: #181818; }}
  .pop-card {{ border: 4px solid #181818; border-radius: 18px; box-shadow: 7px 7px 0 #181818; }}
  .pop-row {{ background: #FFF; border: 3.5px solid #181818; border-radius: 14px; padding: 14px 16px; font-size: 20px; font-weight: 800; display: flex; gap: 12px; align-items: center; }}
  .pop-badge {{ display: inline-block; border: 4px solid #181818; box-shadow: 5px 5px 0 #181818; border-radius: 14px; padding: 10px 20px; font-size: 26px; font-weight: 900; transform: rotate(-3deg); }}
  .pop-vs {{ align-self: center; background: #181818; color: #FFD43B; font-size: 22px; font-weight: 900; padding: 10px 14px; border-radius: 99px; }}
  .pop-hero-w {{ font-size: 56px; font-weight: 900; color: #FFF; text-shadow: 4px 4px 0 #181818; margin-top: 24px; }}
  .pop-hero-y {{ font-size: 44px; font-weight: 900; color: #FFD43B; text-shadow: 4px 4px 0 #181818; margin-top: 8px; }}
  .pop-cta {{ display: inline-block; margin-top: 40px; background: #FFD43B; color: #181818; border: 4px solid #181818; box-shadow: 7px 7px 0 #181818; border-radius: 18px; padding: 16px 34px; font-size: 32px; font-weight: 900; }}
  #subs {{ position: absolute; left: 34px; right: 34px; bottom: 130px; text-align: center; z-index: 30; }}
  .sub-pill {{ display: inline-block; background: #181818; color: #FFF; border-radius: 14px; padding: 10px 18px; font-size: 34px; font-weight: 900; box-shadow: 5px 5px 0 rgba(0,0,0,0.22); }}
  .sw-on {{ color: #FFD43B; }}
</style></head>
<body>
<div id="canvas">{"".join(scene_divs)}<div id="subs"></div></div>
<script src="{gsap_uri}"></script>
<script>
  const TIMELINE = {json.dumps([{"id": e["id"], "start": e["start"], "end": e["start"] + e["D"]} for e in timeline])};
  const SUBS = {json.dumps(sub_map, ensure_ascii=False)};
  gsap.ticker.remove(gsap.updateRoot);
  const master = gsap.timeline({{ paused: true }});
  TIMELINE.forEach((sc, idx) => {{
    const el = document.querySelector('#scene-' + sc.id);
    if (idx === 0) master.set(el, {{ opacity: 1 }}, 0);
    else master.fromTo(el, {{ opacity: 0, y: 18 }}, {{ opacity: 1, y: 0, duration: 0.16 }}, sc.start);
    if (idx < TIMELINE.length - 1) master.to(el, {{ opacity: 0, duration: 0.12 }}, Math.max(sc.start + 0.2, sc.end - 0.12));
  }});
  {"".join(js_blocks)}
  const subsEl = document.getElementById('subs');
  window.__seek = function(t) {{
    gsap.updateRoot(t);
    master.time(t);
    const cur = TIMELINE.find(s => t >= s.start && t < s.end) || TIMELINE[TIMELINE.length - 1];
    const chs = SUBS[cur.id] || [];
    let active = null;
    for (const c of chs) if (t >= c.start - 0.04) active = c;
    if (!active) {{ subsEl.innerHTML = ''; return; }}
    subsEl.innerHTML = '<div class="sub-pill">' + active.words.map(w => {{
      const hit = (t >= w.a - 0.02 && t <= w.b + 0.08);
      return `<span class="${{hit ? 'sw-on' : ''}}">${{w.t}}</span>`;
    }}).join(' ') + '</div>';
  }};
  window.__seek(0);
</script>
</body></html>"""

    out_html = work_dir / "composition_pop.html"
    out_html.write_text(html_doc, encoding="utf-8")
    return out_html, scene_events
