"""HTML5/CSS3/GSAP template generator for 'saas' (Apple/Linear Obsidian + Cobalt + Daylight Motion Design)."""

from __future__ import annotations

import html
import json
import pathlib
import re
from typing import Any

from automation.html_utils import (
    _smart_truncate,
    capture_webpage_screenshot,
    collect_clean_icon_uris,
    collect_screenshot_uris,
    extract_cta_keyword,
    format_stat_value,
    pick_asset_uri,
)
from automation.schema import SceneSpec, VideoStoryboard

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _uri(path: pathlib.Path | None) -> str:
    if path and path.is_file():
        return path.resolve().as_uri()
    return ""


def _build_sub_chunks(words: list[tuple[str, float, float]], sc_start: float) -> list[dict[str, Any]]:
    chunks: list[list[tuple[str, float, float]]] = []
    cur: list[tuple[str, float, float]] = []
    for w in words:
        cur.append(w)
        if len(cur) >= 4 or w[0].endswith((",", ".", ":", "!", "?")):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    return [
        {
            "start": round(sc_start + float(ch[0][1]), 4),
            "words": [
                {"t": w[0], "a": round(sc_start + float(w[1]), 4), "b": round(sc_start + float(w[2]), 4)}
                for w in ch
            ],
        }
        for ch in chunks
    ]


def build_saas_html(
    storyboard: VideoStoryboard,
    brand: dict[str, Any],
    timeline: list[dict[str, Any]],
    word_timings_by_scene: dict[str, list[tuple[str, float, float]]],
    work_dir: pathlib.Path,
) -> tuple[pathlib.Path, dict[str, list[tuple[float, str, float]]]]:
    """Build Apple/Linear glassmorphic SaaS motion design HTML in 16:9 (1280x720) or 9:16 (720x1280)."""
    media_dir = work_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    is_land = storyboard.aspect_ratio == "16:9"
    W, H = (1280, 720) if is_land else (720, 1280)

    font_inter = _uri(REPO_ROOT / "fonts" / "Inter[opsz,wght].ttf")
    gsap_uri = _uri(REPO_ROOT / "assets" / "vendor" / "gsap.min.js")
    if not gsap_uri:
        raise FileNotFoundError("assets/vendor/gsap.min.js introuvable pour le rendu SaaS.")

    ctx = storyboard.context_assets or {}
    ss_list = collect_screenshot_uris(ctx)
    icon_uris = collect_clean_icon_uris(ctx, media_dir)
    shot_uri = ss_list[0] if ss_list else ""
    if not shot_uri:
        m_url = re.search(r"https?://[^\s<>\"]+", storyboard.topic or "")
        if m_url:
            p_web = capture_webpage_screenshot(m_url.group(0), media_dir / "saas_web.png", 1200, 680)
            shot_uri = _uri(p_web)

    envs = ["env-dark", "env-cobalt", "env-daylight", "env-dark", "env-cobalt"]
    scene_divs: list[str] = []
    scene_events: dict[str, list[tuple[float, str, float]]] = {}
    js_blocks: list[str] = []
    sub_map: dict[str, list[dict[str, Any]]] = {}

    n_scenes = len(timeline)
    for idx, entry in enumerate(timeline):
        sid = entry["id"]
        sc: SceneSpec = entry["scene"]
        sc_start = float(entry["start"])
        sc_dur = float(entry["D"])
        words = word_timings_by_scene.get(sid, [])
        sub_map[sid] = _build_sub_chunks(words, sc_start)
        evs: list[tuple[float, str, float]] = [(0.02, "whoosh", 0.34)] if idx > 0 else []

        d = sc.data or {}
        st = sc.type
        env_cls = envs[idx % len(envs)]
        if idx == n_scenes - 1:
            env_cls = "env-cobalt"
        kicker = html.escape(_smart_truncate(sc.kicker or storyboard.topic, 30).upper())
        t_txt = html.escape(_smart_truncate(" ".join(seg[0] for row in sc.title_lines for seg in row) or storyboard.topic, 38))

        raw_panels = d.get("panels") if isinstance(d.get("panels"), list) and d.get("panels") else None

        if st == "toggle":
            off_lbl = html.escape(str(d.get("off_label") or d.get("left_title") or "Avant")[:28])
            on_lbl = html.escape(str(d.get("on_label") or d.get("right_title") or "Après")[:28])
            scene_divs.append(f"""
  <section class="scene {env_cls}" id="scene-{sid}">
    <div class="orb orb1"></div><div class="orb orb2"></div>
    <div class="center-col">
      <div class="saas-kicker">{kicker}</div>
      <div class="saas-title">{t_txt}</div>
      <div class="glass-card toggle-card" id="{sid}-card">
        <span style="font-size:22px; opacity:0.75;">{off_lbl}</span>
        <div class="ios-switch" id="{sid}-sw"><div class="ios-knob" id="{sid}-kn"></div></div>
        <span style="font-size:24px; font-weight:800; color:#34D399;">{on_lbl}</span>
      </div>
    </div>
  </section>""")
            evs.append((0.75, "ui_click", 0.52))
            js_blocks.append(f"""
    master.fromTo('#{sid}-card', {{ scale: 0.9, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.32 }}, {sc_start:.4f} + 0.08);
    master.to('#{sid}-sw', {{ background: '#22C55E', duration: 0.22 }}, {sc_start:.4f} + 0.72);
    master.to('#{sid}-kn', {{ x: 42, duration: 0.22, ease: 'back.out(1.8)' }}, {sc_start:.4f} + 0.72);""")

        elif st == "window" or (d.get("screenshot_index") is not None and ss_list) or (idx == 0 and shot_uri and not d.get("right_icon_indices")):
            panels = raw_panels[:2] if raw_panels else [{
                "title": d.get("window_title") or t_txt,
                "screenshot_index": d.get("screenshot_index"),
                "icon_index": d.get("icon_index"),
                "badge_text": d.get("badge_text") or "",
                "subtitle": d.get("subtitle") or "",
            }]
            p_blocks: list[str] = []
            max_w = "760px" if is_land else "620px"
            max_h = "320px" if is_land else "400px"
            for pi, ps in enumerate(panels):
                if not isinstance(ps, dict):
                    continue
                chosen_shot = pick_asset_uri(ps.get("screenshot_index"), ss_list, fallback=(shot_uri if (idx == 0 and len(panels) == 1) else ""))
                ic_u = pick_asset_uri(ps.get("icon_index"), icon_uris)
                p_title = html.escape(_smart_truncate(str(ps.get("title") or t_txt), 34))
                ic_chip = f'<img src="{html.escape(ic_u)}" style="width:28px;height:28px;object-fit:contain;" alt=""/>' if ic_u else ""
                if chosen_shot:
                    inner = (
                        f'<div style="position:relative;border-radius:14px;overflow:hidden;">'
                        f'<img src="{html.escape(chosen_shot)}" style="width:100%; height:{max_h}; object-fit:cover; display:block; transform:scale(1.04);" alt=""/>'
                        f'<div style="position:absolute;left:14px;bottom:14px;background:rgba(15,23,42,0.86);color:#FFF;padding:7px 14px;border-radius:12px;display:flex;align-items:center;gap:8px;font-weight:800;font-size:17px;">{ic_chip}{p_title}</div>'
                        f'</div>'
                    )
                else:
                    p_sub = html.escape(_smart_truncate(str(ps.get("subtitle") or sc.display), 66))
                    inner = (
                        f'<div style="height:{max_h};display:flex;align-items:center;justify-content:center;gap:22px;padding:24px;">'
                        f'{f"<img src={chr(34)}{html.escape(ic_u)}{chr(34)} style={chr(34)}width:92px;height:92px;object-fit:contain;{chr(34)} alt={chr(34)}{chr(34)}/>" if ic_u else ""}'
                        f'<div style="text-align:left;"><div style="font-size:28px;font-weight:900;">{p_title}</div><div style="font-size:18px;opacity:0.8;margin-top:8px;">{p_sub}</div></div></div>'
                    )
                op_i = "1" if pi == 0 else "0"
                p_blocks.append(f'<div id="{sid}-wp{pi}" style="{"position:relative;" if pi==0 else "position:absolute;inset:12px;"}opacity:{op_i};">{inner}</div>')

            scene_divs.append(f"""
  <section class="scene {env_cls}" id="scene-{sid}">
    <div class="orb orb1"></div><div class="orb orb2"></div>
    <div class="center-col">
      <div class="saas-kicker">{kicker}</div>
      <div class="saas-title">{t_txt}<span class="laser-line" id="{sid}-laser"></span></div>
      <div class="glass-card" id="{sid}-shot" style="position:relative; margin-top:22px; padding:12px; width:{max_w};">
        {"".join(p_blocks)}
      </div>
    </div>
  </section>""")
            evs.append((0.35, "ui_pop", 0.44))
            js_blocks.append(f"""
    master.to('#{sid}-laser', {{ scaleX: 1, duration: 0.45, ease: 'power2.out' }}, {sc_start:.4f} + 0.24);
    master.fromTo('#{sid}-shot', {{ y: 28, scale: 0.94, opacity: 0 }}, {{ y: 0, scale: 1, opacity: 1, duration: 0.40, ease: 'power3.out' }}, {sc_start:.4f} + 0.28);""")
            if len(panels) > 1:
                split_t = round(sc_start + sc_dur * 0.48, 4)
                evs.append((round(sc_dur * 0.48, 3), "ui_pop", 0.42))
                js_blocks.append(f"""
    master.to('#{sid}-wp0', {{ opacity: 0, duration: 0.22 }}, {split_t:.4f} - 0.06);
    master.fromTo('#{sid}-wp1', {{ opacity: 0, scale: 0.96 }}, {{ opacity: 1, scale: 1, duration: 0.30, ease: 'back.out(1.4)' }}, {split_t:.4f});""")

        elif st == "big_stat":
            val_s = html.escape(format_stat_value(d, sc.kicker or "0"))
            lbl = html.escape(_smart_truncate(str(d.get("card_label") or sc.kicker or t_txt), 38))
            stat_ic = pick_asset_uri(d.get("icon_index"), icon_uris)
            scene_divs.append(f"""
  <section class="scene {env_cls}" id="scene-{sid}">
    <div class="orb orb1"></div><div class="orb orb2"></div>
    <div class="center-col">
      <div class="saas-kicker">{kicker}</div>
      <div class="glass-card" id="{sid}-card" style="padding:36px 40px; margin-top:16px; display:flex; flex-direction:column; align-items:center; gap:14px;">
        {f'<img src="{html.escape(stat_ic)}" style="width:74px;height:74px;object-fit:contain;" alt=""/>' if stat_ic else ''}
        <div style="font-size:{'78px' if is_land else '68px'}; font-weight:900; color:#34D399; line-height:1;">{val_s}</div>
        <div style="font-size:24px; font-weight:800;">{lbl}</div>
      </div>
    </div>
  </section>""")
            evs.append((0.26, "ding", 0.46))
            js_blocks.append(f"master.fromTo('#{sid}-card', {{ scale: 0.88, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.36, ease: 'back.out(1.6)' }}, {sc_start:.4f} + 0.12);")

        elif st in ("checklist", "limitation"):
            rows = d.get("rows") or d.get("pills") or [
                r for r in (d.get("struck_label"), d.get("card_title"), d.get("card_sub"), d.get("good_label"), d.get("bad_label")) if r
            ] or [sc.display]
            ic_u = pick_asset_uri(d.get("icon_index"), icon_uris)
            ic_hdr = f'<img src="{html.escape(ic_u)}" style="width:48px;height:48px;object-fit:contain;margin-bottom:10px;" alt=""/>' if ic_u else ""
            sym = "⚠️" if st == "limitation" else "✓"
            r_html = "".join(
                f'<div class="glass-card feat-card" style="padding:16px 22px;display:flex;align-items:center;gap:14px;"><span style="font-size:22px;font-weight:900;color:{"#F87171" if st=="limitation" else "#34D399"};">{sym}</span><span style="font-size:22px;font-weight:800;">{html.escape(_smart_truncate(str(r), 48))}</span></div>'
                for r in rows[:4]
            )
            scene_divs.append(f"""
  <section class="scene {env_cls}" id="scene-{sid}">
    <div class="orb orb1"></div><div class="orb orb2"></div>
    <div class="center-col">
      {ic_hdr}
      <div class="saas-kicker">{kicker}</div>
      <div class="saas-title">{t_txt}<span class="laser-line" id="{sid}-laser"></span></div>
      <div style="margin-top:22px; width:100%; display:flex; flex-direction:column; gap:12px;">{r_html}</div>
    </div>
  </section>""")
            evs.append((0.26, "ui_pop", 0.42))
            js_blocks.append(f"""
    master.to('#{sid}-laser', {{ scaleX: 1, duration: 0.40, ease: 'power2.out' }}, {sc_start:.4f} + 0.18);
    master.fromTo('#scene-{sid} .feat-card', {{ y: 20, opacity: 0 }}, {{ y: 0, opacity: 1, stagger: 0.14, duration: 0.30 }}, {sc_start:.4f} + 0.20);""")

        elif st == "outro" or idx == n_scenes - 1:
            cta_kw = extract_cta_keyword(d, sc.display)
            cta = html.escape(str(d.get("cta") or (f"Commente {cta_kw} →" if cta_kw else "Découvrir maintenant →"))[:28])
            scene_divs.append(f"""
  <section class="scene env-cobalt" id="scene-{sid}">
    <div class="orb orb1"></div><div class="orb orb2"></div>
    <div class="center-col">
      <div class="saas-kicker">{html.escape(brand.get('brand_name', 'ACTU TECH').split('/')[0].strip().upper())}</div>
      <div class="saas-title" style="font-size:{'64px' if is_land else '54px'};">{t_txt}</div>
      <div class="saas-cta" id="{sid}-cta">{cta}</div>
    </div>
  </section>""")
            evs.append((0.18, "chime", 0.50))
            js_blocks.append(f"master.fromTo('#{sid}-cta', {{ scale: 0.72, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.34, ease: 'back.out(1.8)' }}, {sc_start:.4f} + 0.16);")

        else:
            items = d.get("items") or d.get("rows")
            if not items and isinstance(d.get("right_icon_indices"), list) and d["right_icon_indices"]:
                items = [{"title": str(d.get("left_title") or "Avant"), "subtitle": str(d.get("left_badge") or ""), "user_icon_index": d.get("left_icon_index") or d.get("icon_index")}, {"title": str(d.get("right_title") or "Après"), "subtitle": str(d.get("right_badge") or ""), "user_icon_index": d["right_icon_indices"][0]}]
            if not items and isinstance(d.get("flow_icons"), list) and d["flow_icons"]:
                items = [{"title": str(d.get("flow_left_label") or "Outils"), "user_icon_index": d["flow_icons"][0]}, {"title": str(d.get("flow_center") or "Studio"), "subtitle": str(d.get("flow_result") or "")}]
            if not items:
                cand = [{"title": str(x)} for x in (d.get("line1"), d.get("line2"), d.get("card_title")) if x]
                items = cand or [{"title": sc.kicker or t_txt, "subtitle": _smart_truncate(sc.display, 44)}]
            cards_h = ""
            for ci, it in enumerate(items[:4]):
                if isinstance(it, dict):
                    ct = html.escape(_smart_truncate(str(it.get("title") or it.get("label") or sc.kicker or "Point"), 24))
                    cs = html.escape(_smart_truncate(str(it.get("subtitle") or it.get("sub") or ""), 38))
                    u_ic_idx = it.get("user_icon_index") if it.get("user_icon_index") is not None else it.get("icon_index")
                    ic_u = pick_asset_uri(u_ic_idx, icon_uris)
                else:
                    ct, cs, ic_u = html.escape(str(it)[:24]), "", ""
                ic_box = f'<img src="{html.escape(ic_u)}" style="width:46px;height:46px;object-fit:contain;flex-shrink:0;" alt=""/>' if ic_u else ""
                cards_h += f'<div class="glass-card feat-card" id="{sid}-c{ci}" style="display:flex;align-items:center;gap:14px;">{ic_box}<div style="min-width:0;"><div style="font-size:22px; font-weight:800;">{ct}</div>{f"<div style=margin-top:5px;font-size:16px;opacity:0.78;>{cs}</div>" if cs else ""}</div></div>'
            cards_layout_style = "grid-template-columns:1fr 1fr;display:grid;" if len(items[:4]) == 4 and not is_land else ""
            scene_divs.append(f"""
  <section class="scene {env_cls}" id="scene-{sid}">
    <div class="orb orb1"></div><div class="orb orb2"></div>
    <div class="center-col">
      <div class="saas-kicker">{kicker}</div>
      <div class="saas-title">{t_txt}<span class="laser-line" id="{sid}-laser"></span></div>
      <div class="cards-wrap" style="{cards_layout_style}">{cards_h}</div>
    </div>
  </section>""")
            evs.append((0.25, "ui_pop", 0.42))
            js_blocks.append(f"""
    master.to('#{sid}-laser', {{ scaleX: 1, duration: 0.40, ease: 'power2.out' }}, {sc_start:.4f} + 0.20);
    master.fromTo('#scene-{sid} .feat-card', {{ y: 24, opacity: 0 }}, {{ y: 0, opacity: 1, stagger: 0.12, duration: 0.32, ease: 'power3.out' }}, {sc_start:.4f} + 0.22);""")

        scene_events[sid] = evs

    html_doc = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"/>
<style>
  @font-face {{ font-family: 'InterVar'; src: url('{font_inter}') format('truetype'); font-weight: 100 900; }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{ width: {W}px; height: {H}px; overflow: hidden; background: #090B12; font-family: 'InterVar', sans-serif; color: #FFFFFF; }}
  #canvas {{ position: relative; width: {W}px; height: {H}px; overflow: hidden; }}
  .scene {{ position: absolute; inset: 0; opacity: 0; display: flex; align-items: center; justify-content: center; overflow: hidden; }}
  .env-dark {{ background: radial-gradient(circle at 25% 20%, #1E293B 0%, #090B12 72%); color: #FFFFFF; }}
  .env-cobalt {{ background: radial-gradient(circle at 75% 25%, #3B82F6 0%, #1644E8 65%, #0F2AA8 100%); color: #FFFFFF; }}
  .env-daylight {{ background: radial-gradient(circle at 50% 20%, #FFFFFF 0%, #E8EEF9 100%); color: #0F172A; }}
  .orb {{ position: absolute; border-radius: 50%; pointer-events: none; filter: blur(4px); }}
  .orb1 {{ width: 220px; height: 220px; top: -50px; right: -40px; background: radial-gradient(circle at 30% 30%, rgba(147,197,253,0.65), rgba(37,99,235,0.18)); }}
  .orb2 {{ width: 180px; height: 180px; bottom: -40px; left: -30px; background: radial-gradient(circle at 30% 30%, rgba(167,139,250,0.45), rgba(91,33,182,0.10)); }}
  .center-col {{ position: relative; z-index: 5; width: {'960px' if is_land else '636px'}; text-align: center; display: flex; flex-direction: column; align-items: center; margin-top: {'-24px' if is_land else '-60px'}; }}
  .saas-kicker {{ font-size: 16px; font-weight: 800; letter-spacing: 0.14em; opacity: 0.72; margin-bottom: 12px; }}
  .saas-title {{ position: relative; display: inline-block; font-size: {'54px' if is_land else '46px'}; font-weight: 900; line-height: 1.08; letter-spacing: -0.03em; padding-bottom: 10px; }}
  .laser-line {{ position: absolute; left: 10%; right: 10%; bottom: 0; height: 4px; background: linear-gradient(90deg, #60A5FA, #34D399); border-radius: 99px; transform: scaleX(0); transform-origin: left; }}
  .glass-card {{ background: rgba(255,255,255,0.10); border: 1.5px solid rgba(255,255,255,0.22); border-radius: 22px; backdrop-filter: blur(18px); box-shadow: 0 24px 50px rgba(0,0,0,0.24); }}
  .env-daylight .glass-card {{ background: rgba(255,255,255,0.86); border-color: rgba(15,23,42,0.10); box-shadow: 0 20px 44px rgba(15,23,42,0.10); }}
  .cards-wrap {{ margin-top: 28px; width: 100%; display: {'grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr))' if is_land else 'flex; flex-direction: column'}; gap: 16px; }}
  .feat-card {{ padding: 24px 22px; text-align: left; }}
  .toggle-card {{ margin-top: 28px; padding: 22px 30px; display: flex; align-items: center; gap: 22px; }}
  .ios-switch {{ width: 88px; height: 46px; background: rgba(255,255,255,0.24); border-radius: 99px; padding: 4px; position: relative; }}
  .ios-knob {{ width: 38px; height: 38px; border-radius: 50%; background: #FFF; box-shadow: 0 4px 10px rgba(0,0,0,0.25); }}
  .saas-cta {{ margin-top: 32px; background: #FFF; color: #1644E8; padding: 16px 34px; border-radius: 99px; font-size: 26px; font-weight: 900; box-shadow: 0 18px 36px rgba(0,0,0,0.24); }}
  #subs {{ position: absolute; left: 48px; right: 48px; bottom: {'34px' if is_land else '120px'}; text-align: center; z-index: 30; }}
  .sub-pill {{ display: inline-block; background: rgba(15,23,42,0.78); color: #FFF; padding: 10px 22px; border-radius: 14px; font-size: {'28px' if is_land else '32px'}; font-weight: 800; }}
  .sw-on {{ color: #60A5FA; }}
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
    else master.fromTo(el, {{ opacity: 0, scale: 0.98 }}, {{ opacity: 1, scale: 1, duration: 0.18 }}, sc.start);
    if (idx < TIMELINE.length - 1) master.to(el, {{ opacity: 0, duration: 0.14 }}, Math.max(sc.start + 0.2, sc.end - 0.14));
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

    out_html = work_dir / "composition_saas.html"
    out_html.write_text(html_doc, encoding="utf-8")
    return out_html, scene_events
