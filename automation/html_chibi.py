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

_SVG_LAYER = """<svg width="42" height="42" viewBox="0 0 36 36" fill="none"><rect x="4" y="6" width="28" height="24" rx="6" fill="#EEF2FF" stroke="#5959D4" stroke-width="2.2"/><path d="M10 15L18 11L26 15L18 19L10 15Z" fill="#5959D4" fill-opacity="0.22" stroke="#5959D4" stroke-width="2" stroke-linejoin="round"/><path d="M10 21L18 25L26 21" stroke="#5959D4" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>"""
_SVG_SPARK = """<svg width="42" height="42" viewBox="0 0 36 36" fill="none"><rect x="4" y="4" width="28" height="28" rx="6" fill="#FEF3C7" stroke="#F59E0B" stroke-width="2.2"/><path d="M19 8L12 19H18L17 28L24 17H18L19 8Z" fill="#F59E0B" stroke="#D97706" stroke-width="1.8" stroke-linejoin="round"/></svg>"""
_SVG_SHIELD = """<svg width="42" height="42" viewBox="0 0 36 36" fill="none"><path d="M18 4L29 8.5V16.5C29 23.8 24.3 29.4 18 32C11.7 29.4 7 23.8 7 16.5V8.5L18 4Z" fill="#DCFCE7" stroke="#16A34A" stroke-width="2.2" stroke-linejoin="round"/><path d="M13 18L16.5 21.5L23.5 14.5" stroke="#16A34A" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/></svg>"""
_SVG_WIN = """<svg width="42" height="42" viewBox="0 0 36 36" fill="none"><rect x="4" y="5" width="28" height="26" rx="6" fill="#DBEAFE" stroke="#2563EB" stroke-width="2.2"/><path d="M4 13H32" stroke="#2563EB" stroke-width="2"/><path d="M14 19L11 22L14 25M22 19L25 22L22 25" stroke="#1D4ED8" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>"""
_SVG_LOCK = """<svg width="42" height="42" viewBox="0 0 36 36" fill="none"><rect x="7" y="16" width="22" height="15" rx="4" fill="#FEE2E2" stroke="#EF4444" stroke-width="2.2"/><path d="M12 16V12C12 8.7 14.7 6 18 6C21.3 6 24 8.7 24 12V16" stroke="#DC2626" stroke-width="2.4" stroke-linecap="round"/><circle cx="18" cy="23.5" r="2.2" fill="#DC2626"/></svg>"""
_SVG_NEUTRAL_ICONS = (_SVG_LAYER, _SVG_SPARK, _SVG_SHIELD, _SVG_WIN)

_SVG_PDF = """<svg width="42" height="42" viewBox="0 0 36 36" fill="none"><rect x="5" y="3" width="26" height="30" rx="6" fill="#FEE2E2" stroke="#EF4444" stroke-width="2"/><path d="M11 13H25M11 18H25M11 23H19" stroke="#DC2626" stroke-width="2.4" stroke-linecap="round"/></svg>"""
_SVG_DOC = """<svg width="24" height="24" viewBox="0 0 24 24" fill="none"><rect x="4" y="2" width="16" height="20" rx="4" fill="#DBEAFE" stroke="#2563EB" stroke-width="2"/><path d="M8 8H16M8 12H16M8 16H13" stroke="#1D4ED8" stroke-width="2" stroke-linecap="round"/></svg>"""
_SVG_MIC = """<svg width="24" height="24" viewBox="0 0 24 24" fill="none"><rect x="3" y="3" width="18" height="18" rx="5" fill="#EDE9FE" stroke="#7C3AED" stroke-width="2"/><path d="M7 13V11M10 16V8M14 15V9M17 13V11" stroke="#6D28D9" stroke-width="2.2" stroke-linecap="round"/></svg>"""

_KNOWN_TARGET_LOGOS = {
    "claude": "anthropic",
    "anthropic": "anthropic",
    "chatgpt": "openai",
    "openai": "openai",
    "adobe": "adobe",
    "photoshop": "adobephotoshop",
    "premiere": "adobepremierepro",
    "illustrator": "adobeillustrator",
    "figma": "figma",
    "github": "github",
    "notion": "notion",
    "python": "python",
    "docker": "docker",
    "blender": "blender",
    "inkscape": "inkscape",
    "davinci": "davinciresolve",
}


def _uri(path: pathlib.Path | None) -> str:
    if path and path.is_file():
        return path.resolve().as_uri()
    return ""


def _crop_square_rgba(im: Any) -> Any:
    """Crop RGBA image to its non-transparent bbox with ~8% square margin."""
    from PIL import Image

    alpha = im.getchannel("A")
    bbox = alpha.point(lambda p: 255 if p > 18 else 0).getbbox()
    if not bbox:
        return im
    cropped = im.crop(bbox)
    cw, ch = cropped.size
    side = max(cw, ch)
    pad = max(8, int(round(side * 0.08)))
    canvas_side = side + 2 * pad
    out = Image.new("RGBA", (canvas_side, canvas_side), (0, 0, 0, 0))
    out.paste(cropped, ((canvas_side - cw) // 2, (canvas_side - ch) // 2), cropped)
    return out


def _prepare_clean_icon(src_path: pathlib.Path, out_dir: pathlib.Path, idx: int) -> pathlib.Path:
    """Remove solid black or white corner backgrounds from JPEG/PNG icons into crisp RGBA PNGs."""
    if not src_path.is_file():
        return src_path
    try:
        from collections import deque
        import numpy as np
        from PIL import Image, ImageFilter

        with Image.open(src_path) as raw:
            im = raw.convert("RGBA")
        w, h = im.size
        if w < 16 or h < 16:
            return src_path

        out_path = out_dir / f"icon_clean_{idx:02d}.png"
        alpha_arr = np.asarray(im.getchannel("A"))
        if int(alpha_arr.min()) < 240:
            _crop_square_rgba(im).save(out_path, format="PNG")
            return out_path

        rgb = np.asarray(im.convert("RGB"), dtype=np.int16)
        corners = np.array([rgb[0, 0], rgb[0, w - 1], rgb[h - 1, 0], rgb[h - 1, w - 1]])
        spread = int((corners.max(axis=0) - corners.min(axis=0)).max())
        mean_bg = corners.mean(axis=0)
        is_dark_bg = bool(mean_bg.max() <= 34)
        is_light_bg = bool(mean_bg.min() >= 230)
        if spread > 28 or not (is_dark_bg or is_light_bg):
            return src_path

        # Downsample for fast O(N) corner-connected BFS, then refine at full resolution
        max_dim = 220
        scale = min(1.0, max_dim / max(w, h))
        sw, sh = max(16, int(round(w * scale))), max(16, int(round(h * scale)))
        rgb_small = np.asarray(im.convert("RGB").resize((sw, sh), Image.Resampling.BILINEAR), dtype=np.int16)
        dist_small = np.abs(rgb_small - mean_bg[None, None, :]).max(axis=2) <= 44
        cand = dist_small.tolist()
        vis = [[False] * sw for _ in range(sh)]
        q: deque[tuple[int, int]] = deque()
        for py, px in ((0, 0), (0, sw - 1), (sh - 1, 0), (sh - 1, sw - 1)):
            if cand[py][px] and not vis[py][px]:
                vis[py][px] = True
                q.append((py, px))
        while q:
            cy, cx = q.popleft()
            if cy > 0 and cand[cy - 1][cx] and not vis[cy - 1][cx]:
                vis[cy - 1][cx] = True
                q.append((cy - 1, cx))
            if cy + 1 < sh and cand[cy + 1][cx] and not vis[cy + 1][cx]:
                vis[cy + 1][cx] = True
                q.append((cy + 1, cx))
            if cx > 0 and cand[cy][cx - 1] and not vis[cy][cx - 1]:
                vis[cy][cx - 1] = True
                q.append((cy, cx - 1))
            if cx + 1 < sw and cand[cy][cx + 1] and not vis[cy][cx + 1]:
                vis[cy][cx + 1] = True
                q.append((cy, cx + 1))

        vis_small = Image.fromarray(np.asarray(vis, dtype=np.uint8) * 255, mode="L")
        vis_full = np.asarray(vis_small.resize((w, h), Image.Resampling.BILINEAR)) > 96
        dist_full = np.abs(rgb - mean_bg[None, None, :]).max(axis=2) <= 42
        bg_mask = vis_full & dist_full

        new_alpha = np.where(bg_mask, 0, 255).astype(np.uint8)
        alpha_img = Image.fromarray(new_alpha, mode="L").filter(ImageFilter.GaussianBlur(radius=0.7))
        im.putalpha(alpha_img)
        _crop_square_rgba(im).save(out_path, format="PNG")
        return out_path
    except Exception:
        return src_path


def _parse_int_opt(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return int(round(val))
    digits = re.sub(r"[^\d-]", "", str(val).strip())
    if not digits or digits == "-":
        return None
    try:
        return int(digits)
    except ValueError:
        return None


def _extract_cta_keyword(d: dict[str, Any], display: str) -> str:
    explicit = str(d.get("cta_keyword") or "").strip()
    if explicit:
        return explicit.upper()[:16]
    m = re.search(
        r"commente[rz]?\s+(?:le\s+mot\s+)?[«\"']?\{?([A-Za-z0-9À-ÿ_-]{2,16})\}?",
        display or "",
        re.IGNORECASE,
    )
    if m:
        return m.group(1).strip().upper()[:16]
    return "INFO"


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

    ctx = storyboard.context_assets or {}
    user_media = str(ctx.get("user_media_path") or "").strip()
    user_media_uri = _uri(pathlib.Path(user_media)) if user_media else ""
    screenshot_uris = _collect_asset_uris(ctx, "user_screenshots")
    if not screenshot_uris and user_media_uri:
        screenshot_uris = [user_media_uri]
    icon_uris: list[str] = []
    for i_idx, item in enumerate(ctx.get("user_icons") or [], 1):
        if not isinstance(item, dict):
            continue
        p_str = str(item.get("path") or "").strip()
        if not p_str:
            continue
        clean_p = _prepare_clean_icon(pathlib.Path(p_str), media_dir, i_idx)
        u = _uri(clean_p)
        if u:
            icon_uris.append(u)
    shot_cursor = [0]
    target_logo_cache: dict[str, str] = {}

    def _icon_img(uri_val: str, size: int = 58, fallback_svg: str = _SVG_NEUTRAL_ICONS[0]) -> str:
        if uri_val:
            return f'<img src="{html.escape(uri_val)}" style="width:{size}px;height:{size}px;object-fit:contain;" alt=""/>'
        return fallback_svg

    def _target_logo_uri(label: str) -> str:
        low = label.lower()
        for kw, slug in _KNOWN_TARGET_LOGOS.items():
            if kw in low:
                if slug not in target_logo_cache:
                    p = fetch_brand_logo(slug, media_dir / f"logo_{slug}.png")
                    target_logo_cache[slug] = _uri(p) if p else ""
                return target_logo_cache[slug]
        return ""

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
        rail_labels = ["Étape 1", "Étape 2", "Étape 3"]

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
            hook_q = html.escape(str(d.get("hook_question") or title_str)[:48])
            hero_pill = html.escape(str(d.get("badge_text") or sc.kicker or "La solution")[:24])
            left_title_raw = str(d.get("left_title") or sc.kicker or "Avant")
            left_title = html.escape(left_title_raw[:26])
            left_sub = html.escape(str(d.get("left_sub") or "")[:30])
            left_badge = html.escape(str(d.get("left_badge") or "")[:22])
            left_ic_uri = _pick_asset_uri(d.get("left_icon_index") or d.get("icon_index"), icon_uris)
            left_svg_fb = _SVG_PDF if "pdf" in left_title_raw.lower() else _SVG_LOCK
            left_ic_html = _icon_img(left_ic_uri, 72, left_svg_fb)

            right_title = html.escape(str(d.get("right_title") or "4 OUTILS GRATUITS")[:24])
            right_badge = html.escape(str(d.get("right_badge") or "")[:22])
            r_indices = d.get("right_icon_indices") if isinstance(d.get("right_icon_indices"), list) else []
            r_uris = [
                _pick_asset_uri(ri, icon_uris)
                for ri in r_indices[:4]
                if _pick_asset_uri(ri, icon_uris)
            ]
            if r_uris:
                cols_css = "1fr 1fr" if len(r_uris) >= 3 else f"repeat({len(r_uris)}, 1fr)"
                ic_cells = "".join(
                    f'<div style="background:#F7F6F2;border-radius:12px;padding:10px;display:flex;align-items:center;justify-content:center;">'
                    f'<img src="{html.escape(u)}" style="width:52px;height:52px;object-fit:contain;" alt=""/></div>'
                    for u in r_uris
                )
                r_badge_html = (
                    f'<div style="margin-top:10px;text-align:center;"><span style="background:#DCFCE7;color:#15803D;font-size:16px;font-weight:900;padding:4px 14px;border-radius:99px;">{right_badge}</span></div>'
                    if right_badge else ""
                )
                right_card_html = f"""
    <div class="white-card" id="{sid}-right" style="position:absolute; top:324px; right:46px; width:282px; overflow:hidden; border:1.8px solid rgba(22,163,74,0.28);">
      <div style="background:#16A34A; color:#FFFFFF; padding:9px 16px; font-size:15px; font-weight:800; letter-spacing:0.04em; text-align:center;">{right_title}</div>
      <div style="padding:14px 16px;">
        <div style="display:grid; grid-template-columns:{cols_css}; gap:10px;">{ic_cells}</div>
        {r_badge_html}
      </div>
    </div>"""
            else:
                right_lines = d.get("right_lines") or ["✓ Gratuit", "✓ Open source", "✓ Sans limite"]
                r_html = "<br/>".join(html.escape(str(x)[:28]) for x in right_lines[:4])
                right_card_html = f"""
    <div class="dark-win" id="{sid}-right" style="position:absolute; top:324px; right:46px; width:282px;">
      <div style="background:#5959D4; padding:10px 16px; font-size:15px; font-weight:800; letter-spacing:0.04em;">{right_title}</div>
      <div style="padding:18px; font-family:monospace; font-size:16px; line-height:1.58; color:#D1FAE5;">{r_html}</div>
    </div>"""

            old_num = _parse_int_opt(d.get("old_value"))
            new_num = _parse_int_opt(d.get("new_value"))
            val_suffix = html.escape(str(d.get("value_suffix") or "")[:14])
            cnt_lbl = html.escape(str(d.get("counter_label") or ("ÉCONOMIE PAR MOIS" if old_num is not None else "SYNTHÈSE"))[:28].upper())
            b_tag = html.escape(str(d.get("brand_tag") or f"{brand.get('brand_name', 'Actu Tech').split('/')[0].strip()} • Gratuit")[:26])
            left_sub_html = f'<div style="text-align:center; font-size:16px; color:#78766F; margin-top:4px;">{left_sub}</div>' if left_sub else ""
            left_badge_html = (
                f'<div style="text-align:center; margin-top:10px;"><span style="background:#FEE2E2; color:#DC2626; font-size:16px; font-weight:900; padding:4px 14px; border-radius:99px;">{left_badge}</span></div>'
                if left_badge else ""
            )

            counter_top = 562 if pose else 622
            if old_num is not None and new_num is not None:
                bottom_card_html = f"""
    <div class="white-card" id="{sid}-counter-card" style="position:absolute; top:{counter_top}px; left:68px; width:584px; padding:20px 26px; display:flex; align-items:center; justify-content:space-between;">
      <div>
        <div style="font-size:14px; font-weight:700; color:#8C8980; letter-spacing:0.06em;">{cnt_lbl}</div>
        <div style="display:flex; align-items:baseline; gap:14px; margin-top:6px;">
          <span id="{sid}-old-wrap" style="font-size:25px; font-weight:700; color:#9CA3AF; position:relative; opacity:0;">{old_num:,}{val_suffix}<span id="{sid}-strike" style="position:absolute; left:-4px; right:-4px; top:52%; height:3.5px; background:#EF4444; transform:scaleX(0); transform-origin:left;"></span></span>
          <span id="{sid}-live-tok" style="font-size:44px; font-weight:900; color:#DC2626; font-variant-numeric:tabular-nums;">{old_num:,}{val_suffix}</span>
        </div>
      </div>
      <div class="tilt-badge-black">{b_tag}</div>
    </div>"""
                counter_js = f"""
    master.fromTo('#{sid}-counter-card', {{ y: 30, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.32, ease: 'back.out(1.4)' }}, s + 0.90);
    master.to('#{sid}-old-wrap', {{ opacity: 1, duration: 0.20 }}, s + 1.68);
    master.to('#{sid}-strike', {{ scaleX: 1, duration: 0.24, ease: 'power2.out' }}, s + 1.72);
    onSeekCallbacks.push(t => {{
      if (t >= s && t < e) {{
        const cp = Math.min(1, Math.max(0, (t - (s + 1.00)) / 0.72));
        const val = {old_num} - ({old_num} - {new_num}) * (1 - Math.pow(1 - cp, 2.5));
        const el = document.getElementById('{sid}-live-tok');
        if (el) {{
          el.textContent = fmtFrInt(val) + {json.dumps(val_suffix, ensure_ascii=False)};
          el.style.color = (cp >= 0.98) ? '#16A34A' : (cp > 0.05 ? '#EA580C' : '#DC2626');
        }}
      }}
    }});"""
                evs.extend([(0.16, "ui_pop", 0.40), (1.72, "ding", 0.45)])
                for ci in range(5):
                    evs.append((1.00 + ci * 0.11, "keytick", 0.25))
            else:
                bottom_val = html.escape(
                    str(d.get("bottom_value") or d.get("right_badge") or d.get("badge_text") or title_str)[:30]
                )
                bottom_card_html = f"""
    <div class="white-card" id="{sid}-counter-card" style="position:absolute; top:{counter_top}px; left:68px; width:584px; padding:20px 26px; display:flex; align-items:center; justify-content:space-between;">
      <div>
        <div style="font-size:13px; font-weight:700; color:#8C8980; letter-spacing:0.06em;">{cnt_lbl}</div>
        <div style="font-size:28px; font-weight:900; color:#16A34A; margin-top:4px;">{bottom_val}</div>
      </div>
      <div class="tilt-badge-black">{b_tag}</div>
    </div>"""
                counter_js = f"""
    master.fromTo('#{sid}-counter-card', {{ y: 30, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.32, ease: 'back.out(1.4)' }}, s + 0.90);"""
                evs.extend([(0.16, "ui_pop", 0.40), (0.95, "ding", 0.42)])

            scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div style="position:absolute; top:102px; width:720px; text-align:center; padding:0 36px;">
      <div style="font-size:33px; font-weight:800; letter-spacing:-0.02em; margin-bottom:14px;">{hook_q}</div>
      <div class="hero-indigo-pill" id="{sid}-pill">{hero_pill}</div>
    </div>
    <div class="white-card" id="{sid}-left" style="position:absolute; top:324px; left:46px; width:265px; padding:18px 16px;">
      <div style="display:flex; gap:6px; margin-bottom:10px;"><span class="dot-r"></span><span class="dot-y"></span><span class="dot-g"></span></div>
      <div style="display:flex; justify-content:center; margin-bottom:10px;">{left_ic_html}</div>
      <div style="text-align:center; font-size:21px; font-weight:800;">{left_title}</div>
      {left_sub_html}
      {left_badge_html}
    </div>
    <div id="{sid}-gear" style="position:absolute; top:424px; left:332px; width:56px; height:56px; display:flex; align-items:center; justify-content:center; font-size:40px; color:#5959D4; font-weight:900;">➔</div>
    {right_card_html}
    {bottom_card_html}
  </section>""")
            js_bind_blocks.append(f"""
  (function() {{
    const s = {sc_start:.4f}, e = {sc_end:.4f};
    master.fromTo('#{sid}-pill', {{ scale: 0.5, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.34, ease: 'back.out(2.0)' }}, s + 0.12);
    master.fromTo('#{sid}-left', {{ y: 34, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.32, ease: 'power3.out' }}, s + 0.28);
    master.fromTo('#{sid}-gear', {{ x: -12, scale: 0.5, opacity: 0 }}, {{ x: 0, scale: 1, opacity: 1, duration: 0.36, ease: 'back.out(1.8)' }}, s + 0.46);
    master.fromTo('#{sid}-right', {{ x: 34, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.35, ease: 'back.out(1.4)' }}, s + 0.62);
    {counter_js}
  }})();""")

        elif st in ("cards4", "levels"):
            raw_items = d.get("items") or []
            if not isinstance(raw_items, list) or not raw_items:
                raw_items = [{"title": sc.kicker or title_str[:18]}, {"title": "Alternative libre"}, {"title": "100 % gratuit"}]
            items = raw_items[:4]
            n_cards = len(items)
            card_icons_html: list[str] = []
            c_titles: list[str] = []
            c_subs: list[str] = []
            for ci, raw_it in enumerate(items):
                it = raw_it if isinstance(raw_it, dict) else {"title": str(raw_it)}
                c_titles.append(html.escape(str(it.get("title") or it.get("label") or f"Outil {ci+1}")[:20]))
                c_subs.append(html.escape(str(it.get("subtitle") or it.get("sub") or "")[:28]))
                ic_idx_val = it.get("user_icon_index") if it.get("user_icon_index") is not None else it.get("icon_index")
                custom_ic = _pick_asset_uri(
                    ic_idx_val,
                    icon_uris,
                    cursor=[ci] if (icon_uris and ic_idx_val is not None) else None,
                )
                card_icons_html.append(_icon_img(custom_ic, 60 if n_cards == 4 else 56, _SVG_NEUTRAL_ICONS[ci % len(_SVG_NEUTRAL_ICONS)]))

            targets = d.get("targets") if isinstance(d.get("targets"), list) and d.get("targets") else []
            has_meter = bool(d.get("metric_label"))
            targets_html = ""
            if targets:
                t_pills: list[str] = []
                for t_raw in targets[:2]:
                    tl = str(t_raw)[:16]
                    t_logo = _target_logo_uri(tl)
                    ic_tag = (
                        f'<img src="{html.escape(t_logo)}" style="width:28px;height:28px;object-fit:contain;" alt=""/>'
                        if t_logo
                        else '<span style="color:#5959D4;font-weight:900;">◆</span>'
                    )
                    t_pills.append(
                        f'<div class="white-card" style="padding:12px 20px; display:flex; align-items:center; gap:10px;">{ic_tag}<span style="font-size:19px; font-weight:800;">{html.escape(tl)}</span></div>'
                    )
                t_top = 468 if has_meter else 566
                targets_html = f'<div style="position:absolute; top:{t_top}px; left:110px; width:500px; display:flex; justify-content:center; gap:18px;">{"".join(t_pills)}</div>'

            badge_c = html.escape(str(d.get("badge_text") or "")[:38])
            badge_c_html = (
                f'<div style="position:absolute; top:572px; width:720px; text-align:center;"><div class="tilt-badge-green" id="{sid}-badge">{badge_c}</div></div>'
                if (badge_c and not targets and not has_meter)
                else ""
            )

            if has_meter:
                metric_lbl = html.escape(str(d.get("metric_label"))[:22])
                warn_lbl = html.escape(str(d.get("warn_text") or "▲ attention !")[:28])
                cards_row = "".join(
                    f'<div class="white-card" id="{sid}-c{ci}" style="width:186px; padding:16px; display:flex; flex-direction:column; align-items:center; gap:8px;">'
                    f'{card_icons_html[ci]}<div style="font-size:18px; font-weight:800; text-align:center;">{c_titles[ci]}</div>'
                    + (f'<div style="font-size:14px; color:#78766F; text-align:center;">{c_subs[ci]}</div>' if c_subs[ci] else "")
                    + '</div>'
                    for ci in range(min(3, n_cards))
                )
                scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div style="position:absolute; top:66px; left:46px; right:46px; display:flex; gap:16px;">
      <div class="white-card" style="width:200px; padding:16px 20px;">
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
    <div style="position:absolute; top:226px; left:52px; right:52px; display:flex; justify-content:center; gap:20px;">{cards_row}</div>
    {targets_html}
  </section>""")
                evs.extend([(0.30, "ui_click", 0.36), (1.60, "ui_pop", 0.36)])
                js_bind_blocks.append(f"""
  (function() {{
    const s = {sc_start:.4f}, e = {sc_end:.4f};
    master.fromTo('#scene-{sid} .white-card[id^="{sid}-c"]', {{ y: 26, opacity: 0 }}, {{ y: 0, opacity: 1, stagger: 0.12, duration: 0.28, ease: 'back.out(1.6)' }}, s + 0.14);
    master.to('#{sid}-bar', {{ width: '94%', duration: 1.35, ease: 'power2.inOut' }}, s + 0.72);
    master.to('#{sid}-warn', {{ opacity: 1, duration: 0.22 }}, s + 1.80);
    onSeekCallbacks.push(t => {{
      if (t >= s && t < e) {{
        const p = Math.min(1, Math.max(0, (t - (s + 0.72)) / 1.35));
        const pctEl = document.getElementById('{sid}-pct');
        const cntEl = document.getElementById('{sid}-fcount');
        if (pctEl) pctEl.textContent = Math.round(24 + 70 * p) + ' %';
        if (cntEl) cntEl.textContent = String(1 + Math.min({max(1, n_cards - 1)}, Math.floor(p * {n_cards})));
      }}
    }});
  }})();""")
            else:
                head_txt = html.escape(str(d.get("card_title") or sc.kicker or title_str)[:34])
                if n_cards == 4:
                    grid_cards = "".join(
                        f'<div class="white-card" id="{sid}-c{ci}" style="padding:18px 16px; display:flex; align-items:center; gap:14px;">'
                        f'<div style="width:68px;height:68px;border-radius:14px;background:#F7F6F2;display:flex;align-items:center;justify-content:center;flex-shrink:0;">{card_icons_html[ci]}</div>'
                        f'<div style="min-width:0;"><div style="font-size:21px;font-weight:900;color:#161615;">{c_titles[ci]}</div>'
                        + (f'<div style="font-size:15px;font-weight:600;color:#6B7280;margin-top:3px;">{c_subs[ci]}</div>' if c_subs[ci] else "")
                        + '</div></div>'
                        for ci in range(4)
                    )
                    cards_block = f'<div style="position:absolute; top:208px; left:48px; width:624px; display:grid; grid-template-columns:1fr 1fr; gap:16px;">{grid_cards}</div>'
                else:
                    row_cards = "".join(
                        f'<div class="white-card" id="{sid}-c{ci}" style="flex:1; max-width:210px; padding:18px 14px; display:flex; flex-direction:column; align-items:center; gap:10px;">'
                        f'<div style="width:74px;height:74px;border-radius:16px;background:#F7F6F2;display:flex;align-items:center;justify-content:center;">{card_icons_html[ci]}</div>'
                        f'<div style="font-size:20px;font-weight:900;text-align:center;">{c_titles[ci]}</div>'
                        + (f'<div style="font-size:15px;font-weight:600;color:#6B7280;text-align:center;">{c_subs[ci]}</div>' if c_subs[ci] else "")
                        + '</div>'
                        for ci in range(n_cards)
                    )
                    cards_block = f'<div style="position:absolute; top:224px; left:44px; right:44px; display:flex; justify-content:center; gap:16px;">{row_cards}</div>'

                scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div id="{sid}-hdr" style="position:absolute; top:142px; width:720px; text-align:center;">
      <span style="display:inline-block; background:#EEF2FF; color:#5959D4; font-size:20px; font-weight:800; padding:7px 22px; border-radius:99px;">{head_txt}</span>
    </div>
    {cards_block}
    {targets_html}
    {badge_c_html}
  </section>""")
                for ci in range(n_cards):
                    evs.append((round(0.18 + ci * 0.22, 3), "ui_pop", 0.35))
                js_bind_blocks.append(f"""
  (function() {{
    const s = {sc_start:.4f};
    master.fromTo('#{sid}-hdr', {{ y: -14, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.24 }}, s + 0.04);
    master.fromTo('#scene-{sid} .white-card[id^="{sid}-c"]', {{ y: 28, scale: 0.90, opacity: 0 }}, {{ y: 0, scale: 1, opacity: 1, stagger: 0.16, duration: 0.30, ease: 'back.out(1.6)' }}, s + 0.14);
    master.fromTo('#{sid}-badge', {{ scale: 0.6, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.30, ease: 'back.out(1.9)' }}, s + 0.90);
  }})();""")

        elif st == "limitation":
            struck = html.escape(str(d.get("struck_label") or d.get("bad_label") or title_str or "Ancienne méthode")[:38])
            btag_raw = str(d.get("badge_text") or "")[:40]
            btag = html.escape(btag_raw)
            is_red_btag = (
                str(d.get("badge_color") or "").lower() == "red"
                or ("×" in btag_raw)
                or any(k in btag_raw.lower() for k in ("coût", "bloqué", "verrou", "payant", "alerte"))
            )
            btag_cls = "tilt-badge-red" if is_red_btag else "tilt-badge-green"
            top_strike_y = 136 if rail > 0 else 92
            has_pipeline = bool(d.get("before_lines") or d.get("processor_label"))
            b_ic = _pick_asset_uri(d.get("before_icon_index"), icon_uris)
            a_ic = _pick_asset_uri(d.get("after_icon_index"), icon_uris)
            has_pair = bool(b_ic or a_ic or (d.get("before_title") and d.get("after_title")))

            if has_pipeline:
                before_t = html.escape(str(d.get("before_title") or "AVANT")[:20])
                after_t = html.escape(str(d.get("after_title") or "APRÈS ✓")[:20])
                proc_lbl = html.escape(str(d.get("processor_label") or "Solution locale")[:18])
                proc_sub = html.escape(str(d.get("processor_sub") or "0 € • PC")[:18])
                b_lines = d.get("before_lines") or ["Coût élevé", "Verrouillé"]
                b_html = "<br/>".join(html.escape(str(x)[:22]) for x in b_lines[:3])
                a_items = d.get("after_items") or ["Libre", "Gratuit", "Rapide", "Pro"]
                a_html = "".join(
                    f'<div style="background:#F0FDF4; padding:6px 8px; border-radius:6px; color:#15803D;">{html.escape(str(x)[:14])}</div>'
                    for x in a_items[:4]
                )
                scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div style="position:absolute; top:{top_strike_y}px; width:720px; text-align:center;">
      <div class="white-card" id="{sid}-paid" style="display:inline-block; position:relative; padding:13px 30px; font-size:23px; font-weight:800; color:#57534E;">
        {struck}
        <span id="{sid}-strike" style="position:absolute; left:14px; right:14px; top:51%; height:4.2px; background:#EF4444; border-radius:4px; transform:scaleX(0); transform-origin:left;"></span>
      </div>
    </div>
    <div style="position:absolute; top:226px; left:38px; width:644px; height:240px; display:flex; align-items:center; justify-content:space-between;">
      <svg style="position:absolute; inset:0; width:644px; height:240px; pointer-events:none; z-index:0;" viewBox="0 0 644 240" fill="none">
        <line id="{sid}-wi" x1="196" y1="120" x2="262" y2="120" stroke="#EF4444" stroke-width="3.5" stroke-dasharray="7 7"/>
        <line id="{sid}-wo" x1="382" y1="120" x2="444" y2="120" stroke="#16A34A" stroke-width="3.5" stroke-dasharray="7 7"/>
        <path d="M432 112L444 120L432 128" stroke="#16A34A" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
      <div class="white-card" id="{sid}-messy" style="width:196px; padding:18px; border:1.5px solid #FECACA; position:relative; z-index:2;">
        <div style="font-size:14px; font-weight:800; color:#DC2626; margin-bottom:8px;">{before_t}</div>
        <div style="font-size:15px; font-weight:600; color:#6B7280; line-height:1.45;">{b_html}</div>
      </div>
      <div class="white-card" id="{sid}-fun" style="width:136px; padding:16px 12px; border:1.8px solid rgba(89,89,212,0.28); display:flex; flex-direction:column; align-items:center; gap:10px; position:relative; z-index:3;">
        <div style="width:52px; height:52px; border-radius:15px; background:#5959D4; display:flex; align-items:center; justify-content:center; font-size:24px; color:#FFF;">✦</div>
        <div style="font-size:15px; font-weight:900; text-align:center;">{proc_lbl}</div>
        <span style="background:#EEF2FF; color:#5959D4; font-size:13px; font-weight:800; padding:3px 11px; border-radius:99px;">{proc_sub}</span>
      </div>
      <div class="white-card" id="{sid}-clean" style="width:206px; padding:18px; border:1.8px solid #86EFAC; position:relative; z-index:2;">
        <div style="font-size:14px; font-weight:800; color:#16A34A; margin-bottom:8px;">{after_t}</div>
        <div style="display:grid; grid-template-columns:1fr 1fr; gap:6px; font-size:14px; font-weight:700;">{a_html}</div>
      </div>
    </div>
    {f'<div style="position:absolute; top:502px; width:720px; text-align:center;"><div class="{btag_cls}" id="{sid}-btag">{btag}</div></div>' if btag else ''}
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
            elif has_pair:
                before_t = html.escape(str(d.get("before_title") or "Blocage")[:22])
                before_sub = html.escape(str(d.get("before_sub") or d.get("bad_value") or "")[:28])
                after_t = html.escape(str(d.get("after_title") or "Liberté totale")[:22])
                after_sub = html.escape(str(d.get("after_sub") or d.get("good_value") or "")[:28])
                b_ic_html = _icon_img(b_ic, 74, _SVG_LOCK)
                a_ic_html = _icon_img(a_ic, 74, _SVG_SHIELD)
                scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div style="position:absolute; top:{top_strike_y}px; width:720px; text-align:center;">
      <div class="white-card" id="{sid}-paid" style="display:inline-block; position:relative; padding:13px 28px; font-size:22px; font-weight:800; color:#57534E;">
        {struck}
        <span id="{sid}-strike" style="position:absolute; left:14px; right:14px; top:51%; height:4.2px; background:#EF4444; border-radius:4px; transform:scaleX(0); transform-origin:left;"></span>
      </div>
    </div>
    <div style="position:absolute; top:226px; left:48px; width:624px; display:flex; align-items:center; justify-content:space-between;">
      <div class="white-card" id="{sid}-messy" style="width:258px; padding:24px 18px; border:1.8px solid #FECACA; display:flex; flex-direction:column; align-items:center; gap:10px; text-align:center;">
        {b_ic_html}
        <div style="font-size:21px; font-weight:900; color:#DC2626;">{before_t}</div>
        {f'<div style="font-size:15px; font-weight:600; color:#6B7280;">{before_sub}</div>' if before_sub else ''}
      </div>
      <div id="{sid}-fun" style="font-size:38px; font-weight:900; color:#16A34A;">➔</div>
      <div class="white-card" id="{sid}-clean" style="width:258px; padding:24px 18px; border:2px solid #86EFAC; display:flex; flex-direction:column; align-items:center; gap:10px; text-align:center;">
        {a_ic_html}
        <div style="font-size:21px; font-weight:900; color:#16A34A;">{after_t}</div>
        {f'<div style="font-size:15px; font-weight:600; color:#374151;">{after_sub}</div>' if after_sub else ''}
      </div>
    </div>
    {f'<div style="position:absolute; top:516px; width:720px; text-align:center;"><div class="{btag_cls}" id="{sid}-btag">{btag}</div></div>' if btag else ''}
  </section>""")
                evs.extend([(0.36, "marker", 0.48), (1.05, "ding", 0.40)])
                js_bind_blocks.append(f"""
  (function() {{
    const s = {sc_start:.4f};
    master.fromTo('#{sid}-paid', {{ y: -16, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.28 }}, s + 0.06);
    master.to('#{sid}-strike', {{ scaleX: 1, duration: 0.34, ease: 'power2.out' }}, s + 0.36);
    master.fromTo('#{sid}-messy', {{ x: -24, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.30 }}, s + 0.46);
    master.fromTo('#{sid}-fun', {{ scale: 0.5, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.26, ease: 'back.out(1.8)' }}, s + 0.72);
    master.fromTo('#{sid}-clean', {{ x: 24, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.30, ease: 'back.out(1.6)' }}, s + 0.90);
    master.fromTo('#{sid}-btag', {{ scale: 0.6, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.28, ease: 'back.out(1.9)' }}, s + 1.24);
  }})();""")
            else:
                # Single centered focus card with real icon (e.g. red padlock) + clear title
                focus_ic = _pick_asset_uri(d.get("icon_index"), icon_uris)
                focus_ic_html = _icon_img(focus_ic, 88, _SVG_LOCK)
                card_t = html.escape(str(d.get("card_title") or d.get("bad_value") or sc.kicker or title_str)[:36])
                sub_rows = [str(r)[:54] for r in (d.get("rows") or [])[:2] if str(r).strip()]
                card_sub = html.escape(str(d.get("card_sub") or d.get("good_value") or (sub_rows[0] if sub_rows else ""))[:52])
                scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div style="position:absolute; top:{top_strike_y}px; width:720px; text-align:center;">
      <div class="white-card" id="{sid}-paid" style="display:inline-block; position:relative; padding:13px 28px; font-size:22px; font-weight:800; color:#57534E;">
        {struck}
        <span id="{sid}-strike" style="position:absolute; left:14px; right:14px; top:51%; height:4.2px; background:#EF4444; border-radius:4px; transform:scaleX(0); transform-origin:left;"></span>
      </div>
    </div>
    <div class="white-card" id="{sid}-focus" style="position:absolute; top:220px; left:72px; width:576px; padding:30px 28px; border:1.8px solid #FECACA; display:flex; flex-direction:column; align-items:center; gap:14px; text-align:center;">
      <div style="width:112px;height:112px;border-radius:24px;background:#FEF2F2;display:flex;align-items:center;justify-content:center;">{focus_ic_html}</div>
      <div style="font-size:26px; font-weight:900; color:#161615;">{card_t}</div>
      {f'<div style="font-size:18px; font-weight:600; color:#6B7280; line-height:1.4;">{card_sub}</div>' if card_sub else ''}
    </div>
    {f'<div style="position:absolute; top:522px; width:720px; text-align:center;"><div class="{btag_cls}" id="{sid}-btag">{btag}</div></div>' if btag else ''}
  </section>""")
                evs.extend([(0.36, "marker", 0.48), (1.05, "ui_pop", 0.38)])
                js_bind_blocks.append(f"""
  (function() {{
    const s = {sc_start:.4f};
    master.fromTo('#{sid}-paid', {{ y: -16, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.28 }}, s + 0.06);
    master.to('#{sid}-strike', {{ scaleX: 1, duration: 0.34, ease: 'power2.out' }}, s + 0.36);
    master.fromTo('#{sid}-focus', {{ y: 26, scale: 0.92, opacity: 0 }}, {{ y: 0, scale: 1, opacity: 1, duration: 0.34, ease: 'back.out(1.6)' }}, s + 0.56);
    master.fromTo('#{sid}-btag', {{ scale: 0.6, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.28, ease: 'back.out(1.9)' }}, s + 1.05);
  }})();""")

        elif st == "window":
            raw_panels = d.get("panels") if isinstance(d.get("panels"), list) and d.get("panels") else None
            if raw_panels:
                panel_specs = [p for p in raw_panels[:2] if isinstance(p, dict)]
            else:
                panel_specs = [{
                    "title": d.get("window_title") or d.get("repo_title") or sc.kicker or title_str,
                    "url": d.get("url") or "",
                    "screenshot_index": d.get("screenshot_index"),
                    "icon_index": d.get("icon_index"),
                    "subtitle": d.get("subtitle") or "",
                    "badge_text": d.get("badge_text") or "Gratuit • Prêt à l'emploi",
                    "tags": d.get("tags") or [],
                }]
            if not panel_specs:
                panel_specs = [{"title": title_str, "badge_text": "Gratuit"}]

            panel_html_blocks: list[str] = []
            panel_meta_js: list[dict[str, str]] = []
            for p_idx, ps in enumerate(panel_specs):
                p_url = str(ps.get("url") or "").strip()
                p_shot = _pick_asset_uri(ps.get("screenshot_index"), screenshot_uris)
                if not p_shot and p_url:
                    shot_p = capture_webpage_screenshot(p_url, media_dir / f"{sid}_p{p_idx}.png", 1272, 700)
                    p_shot = _uri(shot_p)
                elif not p_shot and ps.get("screenshot_index") is not None:
                    p_shot = _pick_asset_uri(ps.get("screenshot_index"), screenshot_uris, cursor=shot_cursor)
                elif not p_shot and len(panel_specs) == 1 and not raw_panels and not ps.get("icon_index") and screenshot_uris:
                    p_shot = _pick_asset_uri(None, screenshot_uris, cursor=shot_cursor)

                p_title = str(ps.get("title") or ps.get("window_title") or "").strip()
                clean_url = p_url.replace("https://", "").replace("http://", "").strip()
                bar_lbl = (p_title or clean_url or sc.kicker or title_str or "Aperçu")[:42]
                p_badge = str(ps.get("badge_text") or d.get("badge_text") or "100 % gratuit")[:40]
                p_ic_uri = _pick_asset_uri(ps.get("icon_index"), icon_uris)
                panel_meta_js.append({"bar": bar_lbl, "badge": p_badge})

                if p_shot:
                    badge_float = ""
                    if p_ic_uri or p_title:
                        ic_chip = f'<img src="{html.escape(p_ic_uri)}" style="width:30px;height:30px;object-fit:contain;" alt=""/>' if p_ic_uri else ""
                        lbl_chip = f'<span style="font-size:17px;font-weight:900;color:#161615;">{html.escape(p_title or bar_lbl)}</span>'
                        badge_float = (
                            f'<div style="position:absolute; left:16px; bottom:16px; background:rgba(255,255,255,0.95); '
                            f'padding:8px 14px; border-radius:12px; display:flex; align-items:center; gap:9px; '
                            f'box-shadow:0 8px 22px rgba(0,0,0,0.22);">{ic_chip}{lbl_chip}</div>'
                        )
                    panel_inner = (
                        f'<img src="{html.escape(p_shot)}" style="width:636px; height:346px; object-fit:cover; display:block; transform:scale(1.06);" alt=""/>'
                        f'{badge_float}'
                    )
                else:
                    ic_big = _icon_img(p_ic_uri, 86, _SVG_NEUTRAL_ICONS[p_idx % len(_SVG_NEUTRAL_ICONS)])
                    p_sub = html.escape(str(ps.get("subtitle") or "")[:58])
                    raw_tags = ps.get("tags") if isinstance(ps.get("tags"), list) else []
                    tags_html = "".join(
                        f'<span style="background:#EEF2FF; color:#4F46E5; padding:6px 14px; border-radius:99px; font-weight:800; font-size:15px;">{html.escape(str(tg)[:18])}</span>'
                        for tg in raw_tags[:3]
                    )
                    panel_inner = f"""
                    <div style="width:636px; height:346px; padding:28px 34px; display:flex; align-items:center; gap:26px; background:linear-gradient(135deg,#FFFFFF 0%,#F8F7F4 100%);">
                      <div style="width:128px; height:128px; border-radius:26px; background:#F3F2EE; border:1.5px solid #E5E3DC; display:flex; align-items:center; justify-content:center; flex-shrink:0;">{ic_big}</div>
                      <div style="min-width:0; flex:1;">
                        <div style="font-size:32px; font-weight:900; color:#111827; line-height:1.15;">{html.escape(p_title or bar_lbl)}</div>
                        {f'<div style="font-size:19px; font-weight:600; color:#4B5563; margin-top:10px; line-height:1.35;">{p_sub}</div>' if p_sub else ''}
                        {f'<div style="display:flex; flex-wrap:wrap; gap:10px; margin-top:18px;">{tags_html}</div>' if tags_html else ''}
                      </div>
                    </div>"""

                init_op = "1" if p_idx == 0 else "0"
                panel_html_blocks.append(
                    f'<div id="{sid}-panel-{p_idx}" style="position:absolute; inset:0; opacity:{init_op}; transform-origin:50% 45%;">{panel_inner}</div>'
                )

            gh_circle_svg = ""
            if d.get("highlight_star"):
                gh_circle_svg = (
                    f'<svg style="position:absolute; inset:0; width:636px; height:346px; pointer-events:none;" viewBox="0 0 636 346" fill="none">'
                    f'<ellipse id="{sid}-circle" cx="556" cy="43" rx="56" ry="23" stroke="#EF4444" stroke-width="4" stroke-linecap="round" stroke-dasharray="260" stroke-dashoffset="260" transform="rotate(-2 556 43)"/>'
                    f'</svg>'
                )

            scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div class="white-card" id="{sid}-win" style="position:absolute; top:146px; left:42px; width:636px; overflow:hidden;">
      <div class="mac-bar"><span class="dot-r"></span><span class="dot-y"></span><span class="dot-g"></span><span class="mac-url" id="{sid}-bar-lbl">{html.escape(panel_meta_js[0]["bar"])}</span></div>
      <div style="position:relative; width:636px; height:346px; overflow:hidden; background:#FFFFFF;">
        {"".join(panel_html_blocks)}
        {gh_circle_svg}
      </div>
    </div>
    <div style="position:absolute; top:560px; width:720px; text-align:center;">
      <div class="tilt-badge-green" id="{sid}-badge">{html.escape(panel_meta_js[0]["badge"])}</div>
    </div>
  </section>""")

            if len(panel_meta_js) > 1:
                split_t = round(sc_start + sc_dur * 0.48, 4)
                evs.extend([(0.22, "ui_click", 0.36), (round(sc_dur * 0.48, 3), "ui_pop", 0.44)])
                p0_meta = json.dumps(panel_meta_js[0], ensure_ascii=False)
                p1_meta = json.dumps(panel_meta_js[1], ensure_ascii=False)
                js_bind_blocks.append(f"""
  (function() {{
    const s = {sc_start:.4f}, e = {sc_end:.4f}, split = {split_t:.4f};
    const m0 = {p0_meta}, m1 = {p1_meta};
    master.fromTo('#{sid}-win', {{ y: 30, scale: 0.96, opacity: 0 }}, {{ y: 0, scale: 1, opacity: 1, duration: 0.30, ease: 'power3.out' }}, s + 0.06);
    master.to('#{sid}-panel-0', {{ scale: 1.04, duration: Math.max(0.5, split - s - 0.1), ease: 'power1.out' }}, s + 0.15);
    master.to('#{sid}-panel-0', {{ opacity: 0, x: -30, duration: 0.24, ease: 'power2.in' }}, split - 0.08);
    master.fromTo('#{sid}-panel-1', {{ opacity: 0, x: 34, scale: 0.96 }}, {{ opacity: 1, x: 0, scale: 1.02, duration: 0.34, ease: 'back.out(1.4)' }}, split);
    master.fromTo('#{sid}-badge', {{ scale: 0.6, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.28, ease: 'back.out(1.9)' }}, s + 0.45);
    onSeekCallbacks.push(t => {{
      if (t >= s && t < e) {{
        const second = t >= split;
        const barEl = document.getElementById('{sid}-bar-lbl');
        const bdgEl = document.getElementById('{sid}-badge');
        if (barEl) barEl.textContent = second ? m1.bar : m0.bar;
        if (bdgEl) bdgEl.textContent = second ? m1.badge : m0.badge;
      }}
    }});
  }})();""")
            else:
                evs.extend([(0.22, "ui_click", 0.36), (1.10, "ui_pop", 0.36)])
                circle_js = (
                    f"master.to('#{sid}-circle', {{ strokeDashoffset: 0, duration: 0.48, ease: 'power2.inOut' }}, s + 1.15);"
                    if gh_circle_svg else ""
                )
                js_bind_blocks.append(f"""
  (function() {{
    const s = {sc_start:.4f};
    master.fromTo('#{sid}-win', {{ y: 30, scale: 0.96, opacity: 0 }}, {{ y: 0, scale: 1, opacity: 1, duration: 0.30, ease: 'power3.out' }}, s + 0.06);
    master.to('#{sid}-panel-0', {{ scale: 1.045, duration: 2.4, ease: 'power1.out' }}, s + 0.25);
    {circle_js}
    master.fromTo('#{sid}-badge', {{ scale: 0.6, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.30, ease: 'back.out(2.0)' }}, s + 0.65);
  }})();""")

        elif st == "checklist":
            rows = [str(x)[:40] for x in (d.get("rows") or d.get("pills") or d.get("items") or [])[:4] if str(x).strip()]
            if not rows:
                rows = ["Simple et rapide", "100 % gratuit", "Prêt pour la prod"]
            chk_ic = _pick_asset_uri(d.get("icon_index"), icon_uris)
            chk_title = html.escape(str(d.get("card_title") or sc.kicker or title_str)[:34])
            has_hdr = bool(chk_ic or chk_title)
            hdr_html = ""
            if has_hdr:
                ic_el = _icon_img(chk_ic, 52, _SVG_SHIELD)
                hdr_html = f"""
    <div class="white-card" id="{sid}-hdr" style="position:absolute; top:142px; left:88px; width:544px; padding:12px 22px; display:flex; align-items:center; justify-content:center; gap:14px;">
      {ic_el}<span style="font-size:23px; font-weight:900; color:#161615;">{chk_title}</span>
    </div>"""
            pill_top0 = 242 if has_hdr else 178
            pill_step = 78 if len(rows) >= 4 else 92
            pill_pad = "14px 22px" if len(rows) >= 4 else "17px 24px"
            pills_html = "".join(
                f'<div class="white-card" id="{sid}-chk-{ci}" style="position:absolute; top:{pill_top0 + ci * pill_step}px; left:72px; width:576px; padding:{pill_pad}; display:flex; align-items:center; gap:16px; border:1.8px solid #BBF7D0;">'
                f'<span style="width:36px; height:36px; border-radius:50%; background:#16A34A; color:#FFFFFF; display:flex; align-items:center; justify-content:center; font-size:20px; font-weight:900; flex-shrink:0;">✓</span>'
                f'<span style="font-size:24px; font-weight:900; color:#161615;">{html.escape(rt)}</span>'
                f'</div>'
                for ci, rt in enumerate(rows)
            )
            badge_chk = html.escape(str(d.get("badge_text") or "")[:38])
            badge_chk_html = (
                f'<div style="position:absolute; top:568px; width:720px; text-align:center;"><div class="tilt-badge-green" id="{sid}-badge">{badge_chk}</div></div>'
                if badge_chk else ""
            )
            scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    {hdr_html}
    {pills_html}
    {badge_chk_html}
  </section>""")
            for ci in range(len(rows)):
                evs.append((round(0.28 + ci * 0.42, 3), "ding", 0.38))
            js_bind_blocks.append(f"""
  (function() {{
    const s = {sc_start:.4f};
    master.fromTo('#{sid}-hdr', {{ y: -16, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.26, ease: 'power3.out' }}, s + 0.06);
    master.fromTo('#scene-{sid} .white-card[id^="{sid}-chk-"]', {{ y: 24, scale: 0.90, opacity: 0 }}, {{ y: 0, scale: 1, opacity: 1, stagger: 0.34, duration: 0.30, ease: 'back.out(1.8)' }}, s + 0.22);
    master.fromTo('#{sid}-badge', {{ scale: 0.6, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.28, ease: 'back.out(1.9)' }}, s + 1.35);
  }})();""")

        elif st == "callout":
            flow_indices = d.get("flow_icons") if isinstance(d.get("flow_icons"), list) else []
            flow_uris = [
                _pick_asset_uri(fi, icon_uris)
                for fi in flow_indices[:4]
                if _pick_asset_uri(fi, icon_uris)
            ]
            has_flow = bool(flow_uris or d.get("flow_center") or d.get("flow_result"))
            btag_co = html.escape(str(d.get("badge_text") or "")[:40])

            if has_flow:
                f_title = html.escape(str(d.get("card_title") or d.get("line1") or sc.kicker or title_str)[:38])
                f_left_lbl = html.escape(str(d.get("flow_left_label") or f"{len(flow_uris) or 4} outils")[:18])
                f_center = html.escape(str(d.get("flow_center") or "Ton studio")[:18])
                f_center_sub = html.escape(str(d.get("flow_center_sub") or "Complet")[:20])
                f_res = html.escape(str(d.get("flow_result") or "0 € / mois")[:16])
                f_res_sub = html.escape(str(d.get("flow_result_sub") or "Prêt dès maintenant")[:22])
                if not flow_uris:
                    grid_u = _SVG_NEUTRAL_ICONS[:4]
                    mini_grid = "".join(f'<div style="display:flex;align-items:center;justify-content:center;">{u}</div>' for u in grid_u)
                else:
                    mini_grid = "".join(
                        f'<div style="background:#F7F6F2;border-radius:10px;padding:6px;display:flex;align-items:center;justify-content:center;">'
                        f'<img src="{html.escape(u)}" style="width:42px;height:42px;object-fit:contain;" alt=""/></div>'
                        for u in flow_uris
                    )
                scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div id="{sid}-hdr" style="position:absolute; top:146px; width:720px; text-align:center;">
      <span style="display:inline-block; background:#EEF2FF; color:#5959D4; font-size:21px; font-weight:900; padding:8px 24px; border-radius:99px;">{f_title}</span>
    </div>
    <div style="position:absolute; top:234px; left:34px; width:652px; height:228px; display:flex; align-items:center; justify-content:space-between;">
      <svg style="position:absolute; inset:0; width:652px; height:228px; pointer-events:none; z-index:0;" viewBox="0 0 652 228" fill="none">
        <line id="{sid}-f1" x1="186" y1="114" x2="236" y2="114" stroke="#5959D4" stroke-width="4" stroke-dasharray="7 6"/>
        <path d="M226 106L238 114L226 122" stroke="#5959D4" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>
        <line id="{sid}-f2" x1="414" y1="114" x2="464" y2="114" stroke="#16A34A" stroke-width="4" stroke-dasharray="7 6"/>
        <path d="M454 106L466 114L454 122" stroke="#16A34A" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
      <div class="white-card" id="{sid}-n1" style="width:186px; padding:14px; position:relative; z-index:2; text-align:center;">
        <div style="display:grid; grid-template-columns:1fr 1fr; gap:8px;">{mini_grid}</div>
        <div style="font-size:16px; font-weight:800; color:#374151; margin-top:10px;">{f_left_lbl}</div>
      </div>
      <div class="white-card" id="{sid}-n2" style="width:178px; padding:20px 12px; border:2px solid #5959D4; position:relative; z-index:2; text-align:center;">
        <div style="width:52px; height:52px; margin:0 auto 10px; border-radius:14px; background:#5959D4; color:#FFFFFF; display:flex; align-items:center; justify-content:center; font-size:26px;">✦</div>
        <div style="font-size:21px; font-weight:900; color:#161615;">{f_center}</div>
        <div style="font-size:14px; font-weight:700; color:#5959D4; margin-top:4px;">{f_center_sub}</div>
      </div>
      <div class="white-card" id="{sid}-n3" style="width:186px; padding:22px 12px; border:2px solid #16A34A; background:#F0FDF4; position:relative; z-index:2; text-align:center;">
        <div style="font-size:32px; font-weight:900; color:#16A34A; line-height:1.1;">{f_res}</div>
        <div style="font-size:14px; font-weight:700; color:#15803D; margin-top:8px;">{f_res_sub}</div>
      </div>
    </div>
    {f'<div style="position:absolute; top:522px; width:720px; text-align:center;"><div class="tilt-badge-green" id="{sid}-btag">{btag_co}</div></div>' if btag_co else ''}
  </section>""")
                evs.extend([(0.22, "ui_pop", 0.36), (0.72, "ui_pop", 0.36), (1.18, "ding", 0.44)])
                js_bind_blocks.append(f"""
  (function() {{
    const s = {sc_start:.4f}, e = {sc_end:.4f};
    master.fromTo('#{sid}-hdr', {{ y: -14, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.24 }}, s + 0.04);
    master.fromTo('#{sid}-n1', {{ x: -24, scale: 0.90, opacity: 0 }}, {{ x: 0, scale: 1, opacity: 1, duration: 0.30, ease: 'back.out(1.6)' }}, s + 0.16);
    master.fromTo('#{sid}-n2', {{ scale: 0.72, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.32, ease: 'back.out(1.8)' }}, s + 0.62);
    master.fromTo('#{sid}-n3', {{ x: 24, scale: 0.85, opacity: 0 }}, {{ x: 0, scale: 1, opacity: 1, duration: 0.34, ease: 'back.out(1.9)' }}, s + 1.08);
    master.fromTo('#{sid}-btag', {{ scale: 0.6, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.28, ease: 'back.out(1.9)' }}, s + 1.44);
    onSeekCallbacks.push(t => {{
      if (t >= s && t < e) {{
        const off = -((t * 46) % 26);
        document.getElementById('{sid}-f1')?.setAttribute('stroke-dashoffset', String(off));
        document.getElementById('{sid}-f2')?.setAttribute('stroke-dashoffset', String(off));
      }}
    }});
  }})();""")
            else:
                co_l1 = html.escape(str(d.get("line1") or d.get("card_title") or title_str)[:42])
                co_l2 = html.escape(str(d.get("line2") or d.get("footer_text") or "")[:48])
                co_ic = _pick_asset_uri(d.get("icon_index"), icon_uris)
                co_ic_html = _icon_img(co_ic, 74, _SVG_SPARK)
                scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div class="white-card" id="{sid}-co" style="position:absolute; top:192px; left:68px; width:584px; padding:32px 28px; display:flex; flex-direction:column; align-items:center; gap:14px; text-align:center; border:2px solid rgba(89,89,212,0.22);">
      <div style="width:98px;height:98px;border-radius:22px;background:#EEF2FF;display:flex;align-items:center;justify-content:center;">{co_ic_html}</div>
      <div style="font-size:30px; font-weight:900; color:#161615;">{co_l1}</div>
      {f'<div style="font-size:21px; font-weight:700; color:#5959D4;">{co_l2}</div>' if co_l2 else ''}
    </div>
    {f'<div style="position:absolute; top:518px; width:720px; text-align:center;"><div class="tilt-badge-green" id="{sid}-btag">{btag_co}</div></div>' if btag_co else ''}
  </section>""")
                evs.extend([(0.20, "ui_pop", 0.40), (0.85, "ding", 0.40)])
                js_bind_blocks.append(f"""
  (function() {{
    const s = {sc_start:.4f};
    master.fromTo('#{sid}-co', {{ y: 28, scale: 0.92, opacity: 0 }}, {{ y: 0, scale: 1, opacity: 1, duration: 0.34, ease: 'back.out(1.7)' }}, s + 0.08);
    master.fromTo('#{sid}-btag', {{ scale: 0.6, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.28, ease: 'back.out(1.9)' }}, s + 0.72);
  }})();""")

        elif st == "terminal":
            cmd_str = str(d.get("command") or "npx outil-cli run").strip()[:48]
            out_str = html.escape(str(d.get("output") or "✓ Terminé • prêt à l'emploi")[:52])
            chips = d.get("chips") or ["Rapide", "Local", "Gratuit", "Open source"]
            chip_icons = [
                f'<img src="{html.escape(icon_uris[ci % len(icon_uris)])}" style="width:22px;height:22px;object-fit:contain;" alt=""/>'
                if icon_uris
                else _SVG_NEUTRAL_ICONS[ci % len(_SVG_NEUTRAL_ICONS)]
                for ci in range(4)
            ]
            scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div class="dark-win" id="{sid}-term" style="position:absolute; top:156px; left:44px; width:632px;">
      <div class="mac-bar"><span class="dot-r"></span><span class="dot-y"></span><span class="dot-g"></span><span class="mac-url">~ — terminal</span></div>
      <div style="padding:24px 26px; font-family:'Consolas', 'Courier New', monospace; font-size:20px; line-height:1.65;">
        <div style="color:#9CA3AF; font-size:17px;"># 1 seule commande</div>
        <div style="margin-top:8px;"><span style="color:#22C55E; font-weight:800;">❯</span> <span id="{sid}-cmd" style="color:#F9FAFB; font-weight:700;"></span><span id="{sid}-caret" style="display:inline-block; width:11px; height:22px; background:#5959D4; vertical-align:middle; margin-left:3px;"></span></div>
        <div id="{sid}-out" style="margin-top:14px; color:#34D399; font-size:18px; opacity:0;">{out_str}</div>
      </div>
    </div>
    <div style="position:absolute; top:456px; left:40px; right:40px; display:flex; justify-content:center; gap:12px;" id="{sid}-chips">
      <div class="white-card chip-vec">{chip_icons[0]}{html.escape(str(chips[0])[:12])}</div>
      <div class="white-card chip-vec">{chip_icons[1]}{html.escape(str(chips[1] if len(chips)>1 else 'Simple')[:12])}</div>
      <div class="white-card chip-vec">{chip_icons[2]}{html.escape(str(chips[2] if len(chips)>2 else 'Local')[:12])}</div>
      <div class="white-card chip-vec">{chip_icons[3]}{html.escape(str(chips[3] if len(chips)>3 else 'Pro')[:12])}</div>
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

        elif st == "grid":
            code_lines = d.get("code_lines") or [
                "# Traitement par lot",
                "app = StudioPipeline()",
                "res = app.run_batch(items)",
            ]
            code_html = "<br/>".join(html.escape(str(x)[:48]) for x in code_lines[:3])
            badge_g = html.escape(str(d.get("badge_text") or "Traitement complet ✓")[:36])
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
            cta_kw = _extract_cta_keyword(d, sc.display)
            dm1 = html.escape(str(d.get("dm1") or "Voici la liste complète !")[:48])
            dm2 = html.escape(str(d.get("dm2") or "Tous les liens sont dans tes messages.")[:48])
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
            # big_stat / versus / ranking_bars: comparison table ONLY when both left_title & right_title exist; otherwise giant stat card
            has_cmp = bool(d.get("left_title") and d.get("right_title"))
            if has_cmp:
                tbl_title = html.escape(str(d.get("table_title") or d.get("card_label") or title_str)[:42])
                win_bar_lbl = html.escape(str(d.get("window_title") or "Comparatif")[:32])
                r1_lbl = html.escape(str(d.get("left_title"))[:24])
                r1_val = html.escape(str(d.get("left_value") or "-")[:14])
                r1_ctx = html.escape(str(d.get("left_sub") or "")[:18])
                r2_lbl = html.escape(str(d.get("right_title"))[:24])
                r2_val = html.escape(str(d.get("right_value") or "-")[:14])
                r2_ctx = html.escape(str(d.get("right_sub") or "✓")[:18])
                scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div class="white-card" id="{sid}-doc" style="position:absolute; top:154px; left:42px; width:636px; overflow:hidden;">
      <div class="mac-bar"><span class="dot-r"></span><span class="dot-y"></span><span class="dot-g"></span><span class="mac-url">{win_bar_lbl}</span></div>
      <div style="padding:24px 28px; position:relative;">
        <div style="font-size:23px; font-weight:900; margin-bottom:16px;">{tbl_title}</div>
        <table style="width:100%; border-collapse:collapse; font-size:19px;">
          <thead><tr style="border-bottom:2px solid #E7E5E0; text-align:left; color:#78766F; font-size:15px;">
            <th style="padding-bottom:10px;">OPTION</th><th style="padding-bottom:10px;">VALEUR</th><th style="padding-bottom:10px;">IMPACT</th>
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
            else:
                stat_raw = d.get("stat_value")
                stat_num = _parse_int_opt(stat_raw)
                pref = html.escape(str(d.get("stat_prefix") or "")[:6])
                suff = html.escape(str(d.get("stat_suffix") or "")[:12])
                if stat_num is not None:
                    stat_disp = f"{pref}{stat_num}{suff}"
                else:
                    stat_disp = html.escape(str(stat_raw if stat_raw is not None else sc.kicker or title_str)[:16])
                c_lbl = html.escape(str(d.get("card_label") or sc.kicker or title_str)[:36])
                f_txt = html.escape(str(d.get("footer_text") or "")[:48])
                b_stat = html.escape(str(d.get("badge_text") or "")[:34])
                stat_ic = _pick_asset_uri(d.get("icon_index"), icon_uris)
                stat_ic_html = _icon_img(stat_ic, 74, _SVG_SPARK)
                scenes_html.append(f"""
  <section class="scene" id="scene-{sid}">
    <div class="white-card" id="{sid}-stat" style="position:absolute; top:166px; left:72px; width:576px; padding:30px 28px; display:flex; flex-direction:column; align-items:center; gap:12px; text-align:center; border:2px solid rgba(22,163,74,0.28);">
      <div style="width:94px;height:94px;border-radius:22px;background:#F0FDF4;display:flex;align-items:center;justify-content:center;">{stat_ic_html}</div>
      <div id="{sid}-stat-num" style="font-size:64px; font-weight:900; color:#16A34A; line-height:1.05; letter-spacing:-0.02em;">{stat_disp}</div>
      <div style="font-size:24px; font-weight:900; color:#161615;">{c_lbl}</div>
      {f'<div style="font-size:17px; font-weight:600; color:#6B7280;">{f_txt}</div>' if f_txt else ''}
    </div>
    {f'<div style="position:absolute; top:534px; width:720px; text-align:center;"><div class="tilt-badge-green" id="{sid}-btag">{b_stat}</div></div>' if b_stat else ''}
  </section>""")
                evs.extend([(0.24, "ui_pop", 0.40), (0.95, "ding", 0.44)])
                js_bind_blocks.append(f"""
  (function() {{
    const s = {sc_start:.4f};
    master.fromTo('#{sid}-stat', {{ y: 28, scale: 0.90, opacity: 0 }}, {{ y: 0, scale: 1, opacity: 1, duration: 0.34, ease: 'back.out(1.7)' }}, s + 0.08);
    master.fromTo('#{sid}-stat-num', {{ scale: 0.6 }}, {{ scale: 1, duration: 0.36, ease: 'back.out(2.0)' }}, s + 0.24);
    master.fromTo('#{sid}-btag', {{ scale: 0.6, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.28, ease: 'back.out(1.9)' }}, s + 0.85);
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
  .tilt-badge-red {{ display: inline-block; background: #DC2626; color: #FFF; font-size: 21px; font-weight: 800; padding: 8px 20px; border-radius: 12px; transform: rotate(-1.8deg); box-shadow: 0 8px 20px rgba(220,38,38,0.25); }}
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
