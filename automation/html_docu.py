"""HTML5/CSS3/GSAP template generator for 'docu' (Editorial Documentary 1080/720x1280 style)."""

from __future__ import annotations

import html
import json
import pathlib
import re
from typing import Any

from PIL import Image

from automation.html_utils import _prepare_news_media, _smart_truncate
from automation.schema import SceneSpec, VideoStoryboard

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _uri(path: pathlib.Path | None) -> str:
    if path and path.is_file():
        return path.resolve().as_uri()
    return ""


def _parse_docu_sub_tokens(display: str) -> list[tuple[str, bool]]:
    """Split display text keeping [bracketed] tokens highlighted in yellow."""
    tokens: list[tuple[str, bool]] = []
    for m in re.finditer(r"\[([^\]]+)\]|([^\s\[]+)", display or ""):
        if m.group(1) is not None:
            for w in m.group(1).split():
                tokens.append((w, True))
        else:
            raw = m.group(2)
            clean_check = raw.strip(".,:;!?…")
            is_hi = len(clean_check) >= 8 or clean_check.isupper()
            tokens.append((raw, is_hi))
    return tokens


def _build_docu_chunks(
    display: str,
    words: list[tuple[str, float, float]],
    sc_start: float,
) -> list[dict[str, Any]]:
    tokens = _parse_docu_sub_tokens(display)
    if not tokens:
        return []
    n_tok = len(tokens)
    n_w = max(1, len(words))
    timed: list[dict[str, Any]] = []
    for i, (tok, hi) in enumerate(tokens):
        if words:
            wi = min(len(words) - 1, int(round(i * (len(words) - 1) / max(1, n_tok - 1)))) if n_tok > 1 else 0
            a = sc_start + float(words[wi][1])
            b = sc_start + float(words[wi][2])
        else:
            a = sc_start + 0.1 + i * 0.28
            b = a + 0.25
        timed.append({"t": tok, "hi": hi, "a": round(a, 4), "b": round(b, 4)})

    chunks: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    for item in timed:
        cur.append(item)
        if len(cur) >= 4 or item["t"].endswith((",", ".", ":", "!", "?")):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    return [{"start": ch[0]["a"], "words": ch} for ch in chunks]


def build_docu_html(
    storyboard: VideoStoryboard,
    brand: dict[str, Any],
    timeline: list[dict[str, Any]],
    word_timings_by_scene: dict[str, list[tuple[str, float, float]]],
    work_dir: pathlib.Path,
) -> tuple[pathlib.Path, dict[str, list[tuple[float, str, float]]]]:
    """Build editorial documentary HTML ('docu' style: black/red/cream/yellow/forest + 1/4-4/4 + DOCUMENTAIRE)."""
    media_dir = work_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)

    font_oswald = _uri(REPO_ROOT / "fonts" / "Oswald[wght].ttf")
    font_inter = _uri(REPO_ROOT / "fonts" / "Inter[opsz,wght].ttf")
    gsap_uri = _uri(REPO_ROOT / "assets" / "vendor" / "gsap.min.js")
    if not gsap_uri:
        raise FileNotFoundError("assets/vendor/gsap.min.js introuvable pour le rendu Docu.")

    loaded_media = _prepare_news_media(storyboard, work_dir)
    media_uris: dict[str, str] = {}
    for sid_m, arr in loaded_media.items():
        p = media_dir / f"docu_{sid_m}.jpg"
        Image.fromarray(arr).save(p, format="JPEG", quality=90)
        media_uris[sid_m] = _uri(p)

    themes = ["theme-black", "theme-cream", "theme-red", "theme-forest", "theme-cream"]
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
        sub_map[sid] = _build_docu_chunks(sc.display, words, sc_start)
        evs: list[tuple[float, str, float]] = [(0.02, "whoosh", 0.35)] if idx > 0 else []

        d = sc.data or {}
        st = sc.type
        kicker = html.escape(_smart_truncate(sc.kicker or "DOSSIER SPÉCIAL", 28).upper())
        t_lines = sc.title_lines or [[(storyboard.topic[:20].upper(), "white")]]
        title_txt = " ".join(seg[0] for row in t_lines[:2] for seg in row)
        img_u = media_uris.get(sid, "")

        if idx == n_scenes - 1 or st == "outro":
            main_t = html.escape(str(d.get("poster_title") or "DOCUMENTAIRE").upper())
            sub_t = html.escape(_smart_truncate(str(d.get("tagline") or storyboard.topic), 46).upper())
            scene_divs.append(f"""
  <section class="scene theme-yellow" id="scene-{sid}">
    <div style="height:100%; display:flex; flex-direction:column; align-items:center; justify-content:center; padding:44px; text-align:center;">
      <div class="doc-kicker-inv">{html.escape(brand.get('brand_name', 'ACTU TECH').split('/')[0].strip().upper())}</div>
      <div class="doc-3d-poster" id="{sid}-post">{main_t}</div>
      <div style="margin-top:26px; font-size:24px; font-weight:800; color:#0C0C0C;">{sub_t}</div>
    </div>
  </section>""")
            evs.append((0.15, "chime", 0.56))
            js_blocks.append(f"master.fromTo('#{sid}-post', {{ scale: 0.72, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.42, ease: 'back.out(1.7)' }}, {sc_start:.4f} + 0.08);")

        elif st == "chapters":
            items = d.get("items") or [
                {"title": "Origine du projet"},
                {"title": "Architecture clé"},
                {"title": "Impact réel"},
                {"title": "Perspectives 2026"},
            ]
            cards = ""
            for ci, it in enumerate(items[:4], 1):
                lbl = html.escape(_smart_truncate(str(it.get("title") if isinstance(it, dict) else it), 34))
                cards += f'<div class="chap-card" id="{sid}-ch{ci}"><span class="chap-num">{ci}/4</span><span>{lbl}</span></div>'
            scene_divs.append(f"""
  <section class="scene theme-black" id="scene-{sid}">
    <div style="padding:84px 44px 0;">
      <div class="doc-kicker">À VENIR • 1/4 → 4/4</div>
      <div class="doc-3d-title" style="color:#F5C400;">{html.escape(_smart_truncate(title_txt, 26).upper())}</div>
      <div style="display:flex; flex-direction:column; gap:14px; margin-top:28px;">{cards}</div>
    </div>
  </section>""")
            evs.extend([(0.20, "ui_click", 0.40), (0.85, "ui_click", 0.40), (1.50, "ui_click", 0.40)])
            js_blocks.append(f"master.fromTo('#scene-{sid} .chap-card', {{ x: -30, opacity: 0 }}, {{ x: 0, opacity: 1, stagger: 0.28, duration: 0.28, ease: 'power2.out' }}, {sc_start:.4f} + 0.14);")

        elif st == "rewind":
            yr_from = html.escape(str(d.get("from_year") or "2026"))
            yr_to = html.escape(str(d.get("to_year") or "2021"))
            scene_divs.append(f"""
  <section class="scene theme-black" id="scene-{sid}">
    <div class="scanlines"></div>
    <div style="height:100%; display:flex; flex-direction:column; align-items:center; justify-content:center; padding:44px; text-align:center;">
      <div style="font-size:32px; font-weight:900; color:#D62828; letter-spacing:0.08em;">◀◀ RETOUR EN ARRIÈRE</div>
      <div class="doc-3d-title" id="{sid}-yr" style="font-size:128px; color:#F5C400; margin-top:24px;">{yr_from} → {yr_to}</div>
      <div style="margin-top:22px; font-size:24px; color:#F5EFE0; font-weight:700;">{html.escape(_smart_truncate(title_txt, 40))}</div>
    </div>
  </section>""")
            evs.append((0.12, "whoosh", 0.52))
            js_blocks.append(f"master.fromTo('#{sid}-yr', {{ scale: 1.25, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.36, ease: 'power3.out' }}, {sc_start:.4f} + 0.10);")

        else:
            th = "theme-black" if idx == 0 else themes[idx % len(themes)]
            t_col = "#F5C400" if th == "theme-black" else ("#FFFFFF" if th in ("theme-red", "theme-forest") else "#0C0C0C")
            bg_img_html = (
                f'<img src="{html.escape(img_u)}" class="doc-bg-img" alt=""/>' if img_u else ""
            )
            card_inner = ""
            if st == "big_stat":
                val = html.escape(f"{d.get('stat_prefix','')}{d.get('stat_value','95')}{d.get('stat_suffix',' %')}")
                lbl = html.escape(str(d.get("card_label") or "")[:36])
                card_inner = f'<div class="doc-box" id="{sid}-box"><div style="font-size:96px; font-weight:900; color:#F5C400; line-height:1;">{val}</div><div style="font-size:24px; font-weight:800; margin-top:10px;">{lbl}</div></div>'
            elif st in ("cards4", "checklist", "limitation", "levels"):
                items = d.get("items") or [{"title": r} for r in (d.get("rows") or [d.get("good_label") or "Fait vérifié", d.get("bad_label") or "Point de vigilance"])]
                rows_h = "".join(
                    f'<div class="doc-bullet">▸ {html.escape(_smart_truncate(str(it.get("title") or it.get("label") if isinstance(it, dict) else it), 42))}</div>'
                    for it in items[:4]
                )
                card_inner = f'<div class="doc-box" id="{sid}-box">{rows_h}</div>'
            elif idx == 0 and img_u:
                card_inner = f'<div class="doc-photo-frame" id="{sid}-box"><img src="{html.escape(img_u)}" style="width:100%; height:360px; object-fit:cover; display:block;" alt=""/></div>'

            scene_divs.append(f"""
  <section class="scene {th}" id="scene-{sid}">
    {bg_img_html if idx > 0 else ""}
    <div style="position:relative; z-index:4; padding:78px 42px 0;">
      <div class="doc-kicker">{kicker}</div>
      <div class="doc-3d-title" style="color:{t_col};">{html.escape(_smart_truncate(title_txt, 30).upper())}</div>
      {card_inner}
    </div>
  </section>""")
            evs.append((0.20, "impact", 0.40))
            js_blocks.append(f"master.fromTo('#{sid}-box', {{ y: 26, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.34, ease: 'power3.out' }}, {sc_start:.4f} + 0.14);")

        scene_events[sid] = evs

    html_doc = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"/>
<style>
  @font-face {{ font-family: 'OswaldVar'; src: url('{font_oswald}') format('truetype'); font-weight: 200 700; }}
  @font-face {{ font-family: 'InterVar'; src: url('{font_inter}') format('truetype'); font-weight: 100 900; }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{ width: 720px; height: 1280px; overflow: hidden; background: #0C0C0C; font-family: 'InterVar', sans-serif; }}
  #canvas {{ position: relative; width: 720px; height: 1280px; overflow: hidden; }}
  .scene {{ position: absolute; inset: 0; opacity: 0; overflow: hidden; }}
  .theme-black {{ background: #0C0C0C; color: #F5EFE0; }}
  .theme-cream {{ background: #F5EFE0; color: #0C0C0C; }}
  .theme-red {{ background: #D62828; color: #FFFFFF; }}
  .theme-forest {{ background: #1B4332; color: #F5EFE0; }}
  .theme-yellow {{ background: #F5C400; color: #0C0C0C; }}
  .doc-bg-img {{ position: absolute; inset: 0; width: 720px; height: 1280px; object-fit: cover; opacity: 0.16; filter: grayscale(70%) contrast(1.25); z-index: 1; }}
  .doc-kicker {{ display: inline-block; background: #D62828; color: #FFF; font-family: 'OswaldVar', sans-serif; font-size: 21px; font-weight: 700; padding: 5px 14px; letter-spacing: 0.08em; margin-bottom: 14px; }}
  .doc-kicker-inv {{ display: inline-block; background: #0C0C0C; color: #F5C400; font-family: 'OswaldVar', sans-serif; font-size: 24px; font-weight: 700; padding: 6px 18px; letter-spacing: 0.1em; margin-bottom: 20px; }}
  .doc-3d-title {{ font-family: 'OswaldVar', sans-serif; font-size: 64px; font-weight: 700; line-height: 0.98; letter-spacing: 0.01em; text-shadow: 4px 5px 0 rgba(0,0,0,0.45); }}
  .doc-3d-poster {{ font-family: 'OswaldVar', sans-serif; font-size: 92px; font-weight: 700; color: #0C0C0C; letter-spacing: 0.02em; text-shadow: 6px 6px 0 #D62828; }}
  .doc-box {{ margin-top: 28px; background: rgba(12,12,12,0.90); color: #F5EFE0; border-left: 8px solid #F5C400; padding: 26px 24px; box-shadow: 0 18px 40px rgba(0,0,0,0.32); }}
  .doc-photo-frame {{ margin-top: 26px; border: 6px solid #F5EFE0; box-shadow: 8px 8px 0 #D62828; overflow: hidden; }}
  .doc-bullet {{ font-size: 23px; font-weight: 700; padding: 10px 0; border-bottom: 1px solid rgba(245,239,224,0.16); }}
  .chap-card {{ display: flex; align-items: center; gap: 16px; background: #1A1A1A; border: 2px solid #F5C400; padding: 16px 20px; font-size: 22px; font-weight: 800; color: #F5EFE0; }}
  .chap-num {{ background: #F5C400; color: #0C0C0C; padding: 4px 12px; font-family: 'OswaldVar', sans-serif; font-size: 22px; font-weight: 700; }}
  .scanlines {{ position: absolute; inset: 0; background: repeating-linear-gradient(0deg, rgba(255,255,255,0.06) 0px, rgba(255,255,255,0.06) 2px, transparent 2px, transparent 6px); pointer-events: none; }}
  #subs {{ position: absolute; left: 36px; right: 36px; bottom: 135px; text-align: center; z-index: 30; }}
  .doc-sub-box {{ display: inline-block; background: #0C0C0C; color: #FFFFFF; padding: 11px 18px; border-radius: 6px; font-size: 32px; font-weight: 800; line-height: 1.38; box-shadow: 0 10px 24px rgba(0,0,0,0.45); }}
  .doc-hi {{ background: #F5C400; color: #0C0C0C; padding: 1px 8px; border-radius: 4px; display: inline-block; }}
  .doc-act {{ color: #F5C400; }}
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
    else master.fromTo(el, {{ opacity: 0 }}, {{ opacity: 1, duration: 0.14 }}, sc.start);
    if (idx < TIMELINE.length - 1) master.to(el, {{ opacity: 0, duration: 0.10 }}, Math.max(sc.start + 0.2, sc.end - 0.10));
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
    subsEl.innerHTML = '<div class="doc-sub-box">' + active.words.map(w => {{
      const act = (t >= w.a - 0.02 && t <= w.b + 0.08);
      if (w.hi) return `<span class="doc-hi">${{w.t}}</span>`;
      return `<span class="${{act ? 'doc-act' : ''}}">${{w.t}}</span>`;
    }}).join(' ') + '</div>';
  }};
  window.__seek(0);
</script>
</body></html>"""

    out_html = work_dir / "composition_docu.html"
    out_html.write_text(html_doc, encoding="utf-8")
    return out_html, scene_events
