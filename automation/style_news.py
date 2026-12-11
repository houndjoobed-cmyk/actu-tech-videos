"""Cinematic Documentary renderer for 'news' Actu Tech & Cyber videos (720x1280)."""

from __future__ import annotations

import pathlib
from typing import Any, Callable

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from automation.media_assets import (
    fetch_ai_illustration,
    fetch_wikimedia_photo,
    load_font,
)
from automation.schema import SceneSpec, VideoStoryboard

W, H = 720, 1280

CRIMSON = (217, 43, 43)
OFFWHITE = (244, 239, 230)
CREAM_PAPER = (238, 232, 219)
DARK_INK = (22, 20, 19)
MUTED_DARK = (92, 86, 78)
WALNUT_BG = (26, 20, 16)
FOREST_BG = (18, 52, 42)
DESK_BG = (19, 17, 15)


def _clamp(x: float, a: float = 0.0, b: float = 1.0) -> float:
    return max(a, min(b, x))


def _ease_out_cubic(u: float) -> float:
    u = _clamp(u)
    return 1.0 - (1.0 - u) ** 3


def _ease_out_back(u: float, k: float = 1.8) -> float:
    u = _clamp(u)
    return 1.0 + (k + 1.0) * (u - 1.0) ** 3 + k * (u - 1.0) ** 2


def _blit(
    canvas: np.ndarray,
    rgba: np.ndarray,
    cx: float,
    cy: float,
    scale: float = 1.0,
    alpha: float = 1.0,
) -> None:
    if alpha <= 0.01 or scale <= 0.02:
        return
    im = rgba
    h, w = im.shape[:2]
    if abs(scale - 1.0) > 0.005:
        nw = max(1, int(round(w * scale)))
        nh = max(1, int(round(h * scale)))
        interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
        im = cv2.resize(im, (nw, nh), interpolation=interp)
        h, w = nh, nw

    x = int(round(cx - w / 2.0))
    y = int(round(cy - h / 2.0))
    x0, y0 = max(x, 0), max(y, 0)
    x1, y1 = min(x + w, W), min(y + h, H)
    if x0 >= x1 or y0 >= y1:
        return

    src = im[y0 - y : y1 - y, x0 - x : x1 - x]
    a = (src[..., 3:4].astype(np.float32) / 255.0) * _clamp(alpha)
    dst = canvas[y0:y1, x0:x1].astype(np.float32)
    out = src[..., :3].astype(np.float32) * a + dst * (1.0 - a)
    canvas[y0:y1, x0:x1] = np.clip(out, 0, 255).astype(np.uint8)


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, fnt: Any, max_w: int) -> list[str]:
    words = str(text or "").split()
    if not words:
        return []
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        cand = f"{cur} {w}"
        if draw.textlength(cand, font=fnt) <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def _fit_size(family: str, text: str, start_sz: int, max_w: int, weight: int = 700, min_sz: int = 24) -> int:
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    sz = start_sz
    while sz > min_sz:
        f = load_font(family, sz, weight)
        if probe.textlength(text, font=f) <= max_w:
            return sz
        sz -= 2
    return min_sz


def _make_walnut_bg() -> np.ndarray:
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    dx = (xx - W * 0.5) / (W * 0.55)
    dy = (yy - H * 0.34) / (H * 0.45)
    spot = np.exp(-(dx * dx + dy * dy) * 1.4)[..., None]
    edge = np.clip(((xx - W * 0.5) / (W * 0.6)) ** 2 + ((yy - H * 0.5) / (H * 0.6)) ** 2, 0.0, 1.4)[..., None]
    base = np.array(WALNUT_BG, dtype=np.float32)
    warm = np.array([92, 62, 36], dtype=np.float32)
    bg = base + warm * spot * 0.75 - edge * 10.0
    # Subtle wood paneling vertical lines
    for px in (36, 48, W - 48, W - 36):
        bg[:, px : px + 2] *= 0.78
    return np.clip(bg, 0, 255).astype(np.uint8)


def _make_forest_bg() -> np.ndarray:
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    edge = np.clip(((xx - W * 0.5) / (W * 0.62)) ** 2 + ((yy - H * 0.48) / (H * 0.62)) ** 2, 0.0, 1.3)[..., None]
    bg = np.zeros((H, W, 3), dtype=np.float32)
    bg[..., 0] = FOREST_BG[0] + 10.0 * (1.0 - edge[..., 0] * 0.7)
    bg[..., 1] = FOREST_BG[1] + 22.0 * (1.0 - edge[..., 0] * 0.7)
    bg[..., 2] = FOREST_BG[2] + 16.0 * (1.0 - edge[..., 0] * 0.7)
    # Blueprint grid lines
    for gx in range(0, W, 48):
        bg[:, gx : gx + 1] += 10.0
    for gy in range(0, H, 48):
        bg[gy : gy + 1, :] += 10.0
    return np.clip(bg, 0, 255).astype(np.uint8)


def _make_desk_bg() -> np.ndarray:
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    dx = (xx - W * 0.5) / (W * 0.58)
    dy = (yy - H * 0.48) / (H * 0.52)
    glow = np.exp(-(dx * dx + dy * dy) * 1.6)[..., None]
    bg = np.array(DESK_BG, dtype=np.float32) + np.array([34, 24, 18], dtype=np.float32) * glow
    return np.clip(bg, 0, 255).astype(np.uint8)


def _make_outro_bg() -> np.ndarray:
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    dx = (xx - W * 0.5) / 140.0
    dy = (yy - H * 0.47) / 260.0
    flare_v = np.exp(-((xx - W * 0.5) / 10.0) ** 2) * np.exp(-dy * dy)
    flare_h = np.exp(-dx * dx) * np.exp(-((yy - H * 0.47) / 8.0) ** 2)
    glow = np.exp(-(((xx - W * 0.5) / 240.0) ** 2 + ((yy - H * 0.47) / 240.0) ** 2))
    bg = np.zeros((H, W, 3), dtype=np.float32) + 14.0
    bg += (glow[..., None] * 26.0) + (flare_v[..., None] * 65.0) + (flare_h[..., None] * 55.0)
    return np.clip(bg, 0, 255).astype(np.uint8)


def _render_ken_burns_bg(img_rgb: np.ndarray, t: float, dur: float, zoom_end: float = 1.09, darken: float = 0.58) -> np.ndarray:
    u = _clamp(t / max(dur, 0.2))
    sc = 1.0 + (zoom_end - 1.0) * u
    ih, iw = img_rgb.shape[:2]
    target_ratio = W / H
    src_ratio = iw / max(ih, 1)
    if src_ratio > target_ratio:
        crop_h = ih
        crop_w = int(ih * target_ratio)
    else:
        crop_w = iw
        crop_h = int(iw / target_ratio)
    zw = max(16, int(crop_w / sc))
    zh = max(16, int(crop_h / sc))
    cx = iw / 2.0 + (u - 0.5) * (iw - zw) * 0.12
    cy = ih / 2.0
    x0 = int(_clamp(cx - zw / 2.0, 0, max(0, iw - zw)))
    y0 = int(_clamp(cy - zh / 2.0, 0, max(0, ih - zh)))
    crop = img_rgb[y0 : y0 + zh, x0 : x0 + zw]
    resized = cv2.resize(crop, (W, H), interpolation=cv2.INTER_LINEAR).astype(np.float32) * darken
    # Heavy top/bottom dark vignette for legible text
    yy = np.linspace(-1.0, 1.0, H, dtype=np.float32)[:, None, None]
    vig = 1.0 - 0.55 * (yy ** 2)
    return np.clip(resized * vig, 0, 255).astype(np.uint8)


def _render_year_header(kicker: str, headline: str) -> np.ndarray:
    img = Image.new("RGBA", (W, 240), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    fk = load_font("inter", 22, 600)
    k_txt = "  ".join(list(kicker.upper()[:22])) if kicker else "ACTU  TECH"
    kw = d.textlength(k_txt, font=fk)
    d.text(((W - kw) / 2, 18), k_txt, font=fk, fill=(*OFFWHITE, 215))

    hl = headline.upper()[:24]
    sz = _fit_size("oswald", hl, 92, 620, 700, 44)
    fh = load_font("oswald", sz, 700)
    hw = d.textlength(hl, font=fh)
    d.text(((W - hw) / 2, 52), hl, font=fh, fill=(*OFFWHITE, 255))
    bar_w = min(380, max(180, int(hw * 0.85)))
    bx0 = (W - bar_w) // 2
    by = 52 + int(sz * 1.12) + 8
    d.rectangle([bx0, by, bx0 + bar_w, by + 7], fill=(*CRIMSON, 255))
    return np.array(img)


def _render_polaroid(img_rgb: np.ndarray | None, caption: str, rot_deg: float = -3.0) -> np.ndarray:
    pw, ph = 420, 460
    card = Image.new("RGBA", (pw + 50, ph + 50), (0, 0, 0, 0))
    sd = ImageDraw.Draw(card)
    sd.rectangle([28, 30, 28 + pw, 30 + ph], fill=(0, 0, 0, 130))
    card = card.filter(ImageFilter.GaussianBlur(10))
    d = ImageDraw.Draw(card)
    d.rectangle([24, 24, 24 + pw, 24 + ph], fill=(*CREAM_PAPER, 255))

    iw, ih = pw - 36, ph - 104
    if img_rgb is not None:
        pil_im = Image.fromarray(img_rgb)
        # Cover crop
        rw, rh = pil_im.size
        scale = max(iw / rw, ih / rh)
        pil_im = pil_im.resize((int(rw * scale), int(rh * scale)), Image.LANCZOS)
        cx, cy = pil_im.width // 2, pil_im.height // 2
        pil_im = pil_im.crop((cx - iw // 2, cy - ih // 2, cx + iw // 2, cy + ih // 2))
        card.paste(pil_im, (42, 42))
    else:
        d.rectangle([42, 42, 42 + iw, 42 + ih], fill=(38, 34, 32, 255))
        d.line([(42, 42), (42 + iw, 42 + ih)], fill=(*CRIMSON, 180), width=4)

    # Gold/dark inner frame border
    d.rectangle([42, 42, 42 + iw, 42 + ih], outline=(80, 68, 52, 220), width=4)
    fc = load_font("inter", 22, 600)
    cw = d.textlength(caption[:34], font=fc)
    d.text((24 + (pw - cw) / 2, 24 + ph - 48), caption[:34], font=fc, fill=(*DARK_INK, 255))
    return np.array(card.rotate(rot_deg, resample=Image.BICUBIC, expand=True))


def _render_newspaper_card(headline: str, body_lines: list[str], img_rgb: np.ndarray | None) -> np.ndarray:
    nw, nh = 550, 560
    paper = Image.new("RGBA", (nw + 48, nh + 48), (0, 0, 0, 0))
    sd = ImageDraw.Draw(paper)
    sd.rectangle([28, 30, 28 + nw, 30 + nh], fill=(0, 0, 0, 140))
    paper = paper.filter(ImageFilter.GaussianBlur(10))
    d = ImageDraw.Draw(paper)
    ox, oy = 24, 24
    d.rectangle([ox, oy, ox + nw, oy + nh], fill=(235, 228, 212, 255))
    # Masthead
    fm = load_font("playfair_italic", 38, 800)
    mast = "Le Quotidien Tech"
    mw = d.textlength(mast, font=fm)
    d.text((ox + (nw - mw) / 2, oy + 14), mast, font=fm, fill=(*DARK_INK, 255))
    d.line([(ox + 22, oy + 66), (ox + nw - 22, oy + 66)], fill=(*DARK_INK, 255), width=3)
    d.line([(ox + 22, oy + 72), (ox + nw - 22, oy + 72)], fill=(*DARK_INK, 200), width=1)

    fh = load_font("oswald", _fit_size("oswald", headline.upper(), 34, nw - 48, 700, 22), 700)
    hw = d.textlength(headline.upper(), font=fh)
    d.text((ox + (nw - hw) / 2, oy + 82), headline.upper(), font=fh, fill=(*DARK_INK, 255))

    # Photo cutout inside newspaper
    px, py, pw, ph = ox + 28, oy + 138, nw - 56, 240
    if img_rgb is not None:
        pil_im = Image.fromarray(img_rgb).convert("L").convert("RGB")
        rw, rh = pil_im.size
        sc = max(pw / rw, ph / rh)
        pil_im = pil_im.resize((int(rw * sc), int(rh * sc)), Image.LANCZOS)
        cx, cy = pil_im.width // 2, pil_im.height // 2
        pil_im = pil_im.crop((cx - pw // 2, cy - ph // 2, cx + pw // 2, cy + ph // 2))
        paper.paste(pil_im, (px, py))
    else:
        d.rectangle([px, py, px + pw, py + ph], fill=(42, 42, 40, 255))
    d.rectangle([px, py, px + pw, py + ph], outline=(*DARK_INK, 220), width=2)

    fb = load_font("inter", 21, 600)
    by = oy + 398
    for ln in body_lines[:3]:
        wrapped = _wrap_text(d, f"• {ln}", fb, nw - 64)[:2]
        for wl in wrapped:
            d.text((ox + 28, by), wl, font=fb, fill=(*DARK_INK, 240))
            by += 28
        by += 6

    return np.array(paper.rotate(-2.2, resample=Image.BICUBIC, expand=True))


def _render_dossier_card(tag: str, title: str, subtitle: str, rot_deg: float) -> np.ndarray:
    cw, ch = 510, 195
    card = Image.new("RGBA", (cw + 44, ch + 44), (0, 0, 0, 0))
    sd = ImageDraw.Draw(card)
    sd.rounded_rectangle([24, 28, 24 + cw, 28 + ch], radius=8, fill=(0, 0, 0, 140))
    card = card.filter(ImageFilter.GaussianBlur(10))
    d = ImageDraw.Draw(card)
    ox, oy = 20, 20
    d.rounded_rectangle([ox, oy, ox + cw, oy + ch], radius=6, fill=(*CREAM_PAPER, 255))

    ftag = load_font("inter", 17, 700)
    d.text((ox + 26, oy + 20), tag.upper()[:24], font=ftag, fill=(*MUTED_DARK, 255))

    ft = load_font("oswald", _fit_size("oswald", title.upper(), 40, cw - 60, 700, 24), 700)
    d.text((ox + 26, oy + 48), title.upper()[:34], font=ft, fill=(*DARK_INK, 255))

    fs = load_font("playfair_italic", 22, 500)
    sub_lines = _wrap_text(d, subtitle, fs, cw - 190)[:2]
    sy = oy + 106
    for sl in sub_lines:
        d.text((ox + 26, sy), sl, font=fs, fill=(*MUTED_DARK, 255))
        sy += 28

    return np.array(card.rotate(rot_deg, resample=Image.BICUBIC, expand=True))


def _render_rubber_stamp(label: str, rot_deg: float = -12.0) -> np.ndarray:
    txt = (label or "CRITIQUE").upper()[:12]
    f = load_font("oswald", 40, 700)
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    tw = int(probe.textlength(txt, font=f))
    bw, bh = tw + 40, 72
    img = Image.new("RGBA", (bw + 24, bh + 24), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle([12, 12, 12 + bw, 12 + bh], outline=(*CRIMSON, 235), width=6)
    d.rectangle([18, 18, 6 + bw, 6 + bh], outline=(*CRIMSON, 140), width=2)
    d.text((32, 19), txt, font=f, fill=(*CRIMSON, 235))
    return np.array(img.rotate(rot_deg, resample=Image.BICUBIC, expand=True))


def _render_hero_text(lead: str, emphasis: str, tail: str) -> np.ndarray:
    img = Image.new("RGBA", (W, 380), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    fl = load_font("inter", 30, 600)
    if lead:
        lw = d.textlength(lead, font=fl)
        d.text(((W - lw) / 2, 24), lead, font=fl, fill=(*OFFWHITE, 245))

    em = emphasis or "alerte"
    sz_e = _fit_size("playfair_italic", em, 128, 620, 800, 56)
    fe = load_font("playfair_italic", sz_e, 800)
    ew = d.textlength(em, font=fe)
    # Soft drop shadow behind crimson italic
    d.text(((W - ew) / 2 + 3, 74), em, font=fe, fill=(0, 0, 0, 160))
    d.text(((W - ew) / 2, 70), em, font=fe, fill=(*CRIMSON, 255))

    if tail:
        ft = load_font("inter", _fit_size("inter", tail, 30, 620, 600, 20), 600)
        tw = d.textlength(tail, font=ft)
        ty = 76 + int(sz_e * 1.15)
        d.text(((W - tw) / 2, ty), tail, font=ft, fill=(*OFFWHITE, 245))
    return np.array(img)


def _render_doc_subtitle(words: list[tuple[str, float, float]], t: float) -> np.ndarray | None:
    if not words:
        return None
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

    active_chunk = chunks[0]
    for ch in chunks:
        if t >= ch[0][1] - 0.05:
            active_chunk = ch
    active_idx = 0
    for i, (_, a, _) in enumerate(active_chunk):
        if t >= a - 0.04:
            active_idx = i

    f = load_font("inter", 34, 800)
    img = Image.new("RGBA", (660, 74), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    sp_w = d.textlength(" ", font=f)
    widths = [d.textlength(w[0], font=f) for w in active_chunk]
    tot_w = sum(widths) + sp_w * max(0, len(widths) - 1)
    x = (660 - tot_w) / 2.0
    for i, ((word_txt, _, _), ww) in enumerate(zip(active_chunk, widths)):
        is_cur = i == active_idx
        clean = word_txt.strip(".,:;!?…")
        if is_cur and (len(clean) >= 7 or clean.isupper() or word_txt.endswith(("?", "!"))):
            d.rectangle([x - 8, 10, x + ww + 8, 56], fill=(*OFFWHITE, 245))
            d.text((x, 14), word_txt, font=f, fill=(*DARK_INK, 255))
        elif is_cur:
            d.text((x + 2, 16), word_txt, font=f, fill=(0, 0, 0, 200))
            d.text((x, 14), word_txt, font=f, fill=(*CRIMSON, 255))
        else:
            d.text((x + 2, 16), word_txt, font=f, fill=(0, 0, 0, 200))
            d.text((x, 14), word_txt, font=f, fill=(*OFFWHITE, 245))
        x += ww + sp_w
    return np.array(img)


def _prepare_news_media(storyboard: VideoStoryboard, work_dir: pathlib.Path) -> dict[str, np.ndarray]:
    media_dir = work_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    loaded: dict[str, np.ndarray] = {}
    budget = 5

    for sc in storyboard.scenes:
        if sc.type == "outro" or budget <= 0:
            continue
        prompt = str(sc.data.get("image_prompt") or "").strip()
        needs_img = bool(prompt) or sc.type in ("hook", "callout", "cards4", "big_stat")
        if not needs_img:
            continue
        if not prompt:
            prompt = (
                f"Editorial moody documentary photograph illustrating {storyboard.topic}: "
                f"{sc.kicker or sc.display[:80]}, dramatic lighting, dark shadows, realistic, no text"
            )
        out_path = media_dir / f"{sc.id}.jpg"
        path = fetch_ai_illustration(prompt, out_path)
        if path is None:
            path = fetch_wikimedia_photo(f"{storyboard.topic} technology", out_path)
        if path is not None and path.is_file():
            try:
                loaded[sc.id] = np.array(Image.open(path).convert("RGB"))
                budget -= 1
            except Exception:
                pass
    return loaded


def build_news_renderer(
    storyboard: VideoStoryboard,
    brand: dict[str, Any],
    timeline: list[dict[str, Any]],
    word_timings_by_scene: dict[str, list[tuple[str, float, float]]],
    work_dir: pathlib.Path,
) -> tuple[Callable[[float], np.ndarray], dict[str, list[tuple[float, str, float]]]]:
    """Build fast cached Cinematic Documentary renderer for 'news' mode."""
    walnut_bg = _make_walnut_bg()
    forest_bg = _make_forest_bg()
    desk_bg = _make_desk_bg()
    outro_bg = _make_outro_bg()

    media_map = _prepare_news_media(storyboard, work_dir)
    scene_drawers: dict[str, Callable[[np.ndarray, float, float], np.ndarray]] = {}
    scene_events: dict[str, list[tuple[float, str, float]]] = {}

    for idx, entry in enumerate(timeline):
        sc: SceneSpec = entry["scene"]
        sid = sc.id
        img_rgb = media_map.get(sid)
        events: list[tuple[float, str, float]] = [(0.04, "whoosh", 0.22)]

        if sc.type == "outro":
            punch = str(sc.data.get("emphasis_word") or "abonnez-vous.")
            hero_sp = _render_hero_text("Pour ne rien rater chaque jour,", punch, "ACTU TECH • IA & CYBERSÉCURITÉ")
            events = [(0.06, "boom", 0.30)]

            def draw_outro(t: float, dur: float, sp=hero_sp) -> np.ndarray:
                fr = outro_bg.copy()
                u = _ease_out_cubic(t / 0.35)
                _blit(fr, sp, W / 2, 580, scale=0.94 + 0.06 * u, alpha=u)
                return fr

            scene_drawers[sid] = draw_outro
            scene_events[sid] = events
            continue

        if sc.type in ("hook", "callout"):
            lead = sc.kicker.capitalize() if sc.kicker else ("Et si" if sc.type == "hook" else "À retenir")
            title_words = " ".join(seg[0] for row in sc.title_lines for seg in row).strip()
            emphasis = str(sc.data.get("emphasis_word") or "").strip()
            if not emphasis:
                emphasis = (title_words.split()[0].lower() if title_words else "alerte")
            tail = str(sc.data.get("body") or title_words)[:42]
            hero_sp = _render_hero_text(lead, emphasis, tail)
            if sc.type == "hook":
                events = [(0.08, "boom", 0.36), (0.30, "shutter", 0.18)]

            def draw_hero(t: float, dur: float, im=img_rgb, sp=hero_sp) -> np.ndarray:
                fr = _render_ken_burns_bg(im, t, dur) if im is not None else walnut_bg.copy()
                u = _ease_out_cubic(t / 0.32)
                _blit(fr, sp, W / 2, 620 + (1.0 - u) * 18, scale=0.95 + 0.05 * u, alpha=u)
                return fr

            scene_drawers[sid] = draw_hero
            scene_events[sid] = events
            continue

        if sc.type in ("limitation", "checklist"):
            rows = [str(r) for r in (sc.data.get("rows") or [])]
            if not rows:
                items = sc.data.get("items") or []
                rows = [str(it.get("title") or it.get("label") or it) if isinstance(it, dict) else str(it) for it in items]
            if not rows:
                rows = [str(sc.data.get("body") or sc.display)]
            c1 = _render_dossier_card("DOSSIER N° 1", rows[0], sc.kicker or "POINT CLÉ", -1.8)
            c2_txt = rows[1] if len(rows) > 1 else sc.display[:65]
            c2 = _render_dossier_card("DOSSIER N° 2", c2_txt, str(sc.data.get("card_title") or "ANALYSE"), 1.6)
            stamp_txt = str(sc.data.get("stamp_text") or ("CRITIQUE" if sc.type == "limitation" else "VÉRIFIÉ"))
            st1 = _render_rubber_stamp(stamp_txt, -12.0)
            events = [(0.08, "page", 0.24), (0.45, "stamp", 0.36), (0.48, "boom", 0.25)]

            def draw_dossier(t: float, dur: float, a=c1, b=c2, st=st1) -> np.ndarray:
                fr = desk_bg.copy()
                u1 = _ease_out_cubic(t / 0.28)
                _blit(fr, a, W / 2, 390 + (1.0 - u1) * 20, alpha=u1)
                u2 = _ease_out_cubic((t - 0.18) / 0.28)
                if u2 > 0.02:
                    _blit(fr, b, W / 2, 650 + (1.0 - u2) * 20, alpha=u2)
                if t >= 0.42:
                    su = _clamp((t - 0.42) / 0.16)
                    sc_st = 2.2 - 1.2 * _ease_out_back(su, 1.4)
                    _blit(fr, st, W / 2 + 120, 425, scale=sc_st, alpha=su)
                return fr

            scene_drawers[sid] = draw_dossier
            scene_events[sid] = events
            continue

        if sc.type in ("cards4", "versus", "ranking_bars"):
            year_tag = str(sc.data.get("year_or_tag") or "2026")
            hdr_sp = _render_year_header(sc.kicker or "ACTU TECH", year_tag)
            headline = " ".join(seg[0] for row in sc.title_lines for seg in row).strip() or sc.kicker or "INFO TECH"
            items = sc.data.get("items") or []
            bullets: list[str] = []
            for it in items[:3]:
                if isinstance(it, dict):
                    bullets.append(str(it.get("title") or it.get("label") or ""))
                else:
                    bullets.append(str(it))
            if not bullets:
                bullets = [sc.display[:85]]
            news_sp = _render_newspaper_card(headline, bullets, img_rgb)
            events = [(0.06, "page", 0.25), (0.28, "shutter", 0.16)]

            def draw_news_card(t: float, dur: float, h=hdr_sp, n=news_sp) -> np.ndarray:
                fr = forest_bg.copy()
                u = _ease_out_cubic(t / 0.28)
                _blit(fr, h, W / 2, 170, alpha=u)
                nu = _ease_out_back((t - 0.12) / 0.34, 1.3)
                if t >= 0.12:
                    _blit(fr, n, W / 2, 625 + (1.0 - _ease_out_cubic((t - 0.12) / 0.3)) * 28, scale=0.92 + 0.08 * nu, alpha=_clamp((t - 0.12) / 0.2))
                return fr

            scene_drawers[sid] = draw_news_card
            scene_events[sid] = events
            continue

        # big_stat, levels, or fallback -> Walnut spotlight + year/stat + Polaroid
        val_txt = (
            f"{sc.data.get('stat_prefix', '')}{sc.data.get('stat_value', '')}{sc.data.get('stat_suffix', '')}".strip()
            or str(sc.data.get("year_or_tag") or "")
            or (" ".join(seg[0] for row in sc.title_lines for seg in row).strip()[:16] or "2026")
        )
        hdr_sp = _render_year_header(sc.kicker or "FAIT MARQUANT", val_txt)
        cap_txt = str(sc.data.get("card_label") or sc.data.get("footer_text") or storyboard.topic)[:34]
        pol_sp = _render_polaroid(img_rgb, cap_txt, rot_deg=(-2.6 if idx % 2 == 0 else 2.6))
        events = [(0.06, "whoosh", 0.22), (0.24, "shutter", 0.20)]

        def draw_polaroid_scene(t: float, dur: float, h=hdr_sp, p=pol_sp) -> np.ndarray:
            fr = walnut_bg.copy()
            u = _ease_out_cubic(t / 0.28)
            _blit(fr, h, W / 2, 175, alpha=u)
            if t >= 0.10:
                pu = _ease_out_back((t - 0.10) / 0.34, 1.3)
                _blit(fr, p, W / 2, 610 + (1.0 - _ease_out_cubic((t - 0.10) / 0.3)) * 26, scale=0.92 + 0.08 * pu, alpha=_clamp((t - 0.10) / 0.2))
            return fr

        scene_drawers[sid] = draw_polaroid_scene
        scene_events[sid] = events

    def frame_at(gt: float) -> np.ndarray:
        sc_entry = timeline[-1]
        for cand in timeline:
            if cand["start"] <= gt < cand["start"] + cand["D"]:
                sc_entry = cand
                break
        sid = sc_entry["id"]
        t = gt - sc_entry["start"]
        fr = scene_drawers[sid](t, sc_entry["D"])
        sub_sp = _render_doc_subtitle(word_timings_by_scene.get(sid, []), t)
        if sub_sp is not None:
            _blit(fr, sub_sp, W / 2, 1075, alpha=1.0)
        return fr

    return frame_at, scene_events
