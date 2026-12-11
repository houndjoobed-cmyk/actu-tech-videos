"""Cinematic Documentary renderer for 'news' Actu Tech & Cyber videos (720x1280)."""

from __future__ import annotations

import pathlib
import re
from typing import Any, Callable

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from automation.media_assets import (
    fetch_ai_illustration,
    fetch_pexels_photo,
    fetch_wikimedia_photo,
    load_font,
)
from automation.qa_gate import pick_emphasis_word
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


def _safe_float(val: Any, default: float = 0.5) -> float:
    if val is None or isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", ".").rstrip("% ").strip()
    try:
        return float(s) if s else default
    except ValueError:
        return default


def _ease_out_cubic(u: float) -> float:
    u = _clamp(u)
    return 1.0 - (1.0 - u) ** 3


def _ease_out_back(u: float, k: float = 1.8) -> float:
    u = _clamp(u)
    return 1.0 + (k + 1.0) * (u - 1.0) ** 3 + k * (u - 1.0) ** 2


def _smart_truncate(text: str, max_chars: int) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(s) <= max_chars:
        return s
    cut = s[: max_chars - 1].rsplit(" ", 1)[0].rstrip(",;:-")
    if len(cut) < max_chars // 2:
        cut = s[: max_chars - 1].rstrip()
    return f"{cut}…"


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


def _render_ken_burns_bg(img_rgb: np.ndarray, t: float, dur: float, zoom_end: float = 1.09, darken: float = 0.62) -> np.ndarray:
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
    yy = np.linspace(-1.0, 1.0, H, dtype=np.float32)[:, None, None]
    vig = 1.0 - 0.52 * (yy ** 2)
    return np.clip(resized * vig, 0, 255).astype(np.uint8)


def _render_year_header(kicker: str, headline: str) -> np.ndarray:
    img = Image.new("RGBA", (W, 260), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    fk = load_font("inter", 21, 600)
    k_clean = _smart_truncate(kicker, 24).upper() if kicker else "ACTU TECH"
    k_txt = "  ".join(list(k_clean))
    if d.textlength(k_txt, font=fk) > 640:
        k_txt = k_clean
    kw = d.textlength(k_txt, font=fk)
    d.text(((W - kw) / 2, 18), k_txt, font=fk, fill=(*OFFWHITE, 215))

    hl = _smart_truncate(headline, 28).upper()
    sz = _fit_size("oswald", hl, 90, 620, 700, 34)
    fh = load_font("oswald", sz, 700)
    hw = d.textlength(hl, font=fh)
    d.text(((W - hw) / 2, 52), hl, font=fh, fill=(*OFFWHITE, 255))
    bar_w = min(380, max(180, int(hw * 0.85)))
    bx0 = (W - bar_w) // 2
    by = 52 + int(sz * 1.24) + 14
    d.rectangle([bx0, by, bx0 + bar_w, by + 7], fill=(*CRIMSON, 255))
    return np.array(img)


def _render_polaroid(img_rgb: np.ndarray | None, caption: str, rot_deg: float = -3.0) -> np.ndarray:
    pw, ph = 420, 468
    card = Image.new("RGBA", (pw + 50, ph + 50), (0, 0, 0, 0))
    sd = ImageDraw.Draw(card)
    sd.rectangle([28, 30, 28 + pw, 30 + ph], fill=(0, 0, 0, 130))
    card = card.filter(ImageFilter.GaussianBlur(10))
    d = ImageDraw.Draw(card)
    d.rectangle([24, 24, 24 + pw, 24 + ph], fill=(*CREAM_PAPER, 255))

    iw, ih = pw - 36, ph - 116
    if img_rgb is not None:
        pil_im = Image.fromarray(img_rgb)
        pil_im = ImageEnhance.Brightness(pil_im).enhance(1.18)
        pil_im = ImageEnhance.Contrast(pil_im).enhance(1.08)
        rw, rh = pil_im.size
        scale = max(iw / rw, ih / rh)
        pil_im = pil_im.resize((int(rw * scale), int(rh * scale)), Image.LANCZOS)
        cx, cy = pil_im.width // 2, pil_im.height // 2
        pil_im = pil_im.crop((cx - iw // 2, cy - ih // 2, cx + iw // 2, cy + ih // 2))
        card.paste(pil_im, (42, 42))
    else:
        d.rectangle([42, 42, 42 + iw, 42 + ih], fill=(38, 34, 32, 255))

    d.rectangle([42, 42, 42 + iw, 42 + ih], outline=(80, 68, 52, 220), width=4)
    cap_clean = _smart_truncate(caption, 68)
    fc = load_font("inter", 20, 600)
    cap_lines = _wrap_text(d, cap_clean, fc, pw - 44)
    if len(cap_lines) > 2:
        fc = load_font("inter", 17, 600)
        cap_lines = _wrap_text(d, cap_clean, fc, pw - 44)[:2]
    cy_txt = 24 + ph - (62 if len(cap_lines) == 2 else 48)
    for ln in cap_lines:
        cw = d.textlength(ln, font=fc)
        d.text((24 + (pw - cw) / 2, cy_txt), ln, font=fc, fill=(*DARK_INK, 255))
        cy_txt += 24
    return np.array(card.rotate(rot_deg, resample=Image.BICUBIC, expand=True))


def _render_newspaper_card(headline: str, body_lines: list[str], img_rgb: np.ndarray | None) -> np.ndarray:
    nw, nh = 560, 590
    paper = Image.new("RGBA", (nw + 48, nh + 48), (0, 0, 0, 0))
    sd = ImageDraw.Draw(paper)
    sd.rectangle([28, 30, 28 + nw, 30 + nh], fill=(0, 0, 0, 140))
    paper = paper.filter(ImageFilter.GaussianBlur(10))
    d = ImageDraw.Draw(paper)
    ox, oy = 24, 24
    d.rectangle([ox, oy, ox + nw, oy + nh], fill=(235, 228, 212, 255))

    fm = load_font("playfair_italic", 36, 800)
    mast = "Le Quotidien Tech"
    mw = d.textlength(mast, font=fm)
    d.text((ox + (nw - mw) / 2, oy + 12), mast, font=fm, fill=(*DARK_INK, 255))
    d.line([(ox + 22, oy + 60), (ox + nw - 22, oy + 60)], fill=(*DARK_INK, 255), width=3)
    d.line([(ox + 22, oy + 66), (ox + nw - 22, oy + 66)], fill=(*DARK_INK, 200), width=1)

    hl_clean = _smart_truncate(headline, 40).upper()
    fh = load_font("oswald", _fit_size("oswald", hl_clean, 33, nw - 48, 700, 21), 700)
    hw = d.textlength(hl_clean, font=fh)
    d.text((ox + (nw - hw) / 2, oy + 76), hl_clean, font=fh, fill=(*DARK_INK, 255))

    px, py, pw, ph = ox + 28, oy + 126, nw - 56, 195
    if img_rgb is not None:
        pil_im = Image.fromarray(img_rgb).convert("L").convert("RGB")
        pil_im = ImageEnhance.Brightness(pil_im).enhance(1.16)
        pil_im = ImageEnhance.Contrast(pil_im).enhance(1.12)
        rw, rh = pil_im.size
        sc = max(pw / rw, ph / rh)
        pil_im = pil_im.resize((int(rw * sc), int(rh * sc)), Image.LANCZOS)
        cx, cy = pil_im.width // 2, pil_im.height // 2
        pil_im = pil_im.crop((cx - pw // 2, cy - ph // 2, cx + pw // 2, cy + ph // 2))
        paper.paste(pil_im, (px, py))
    else:
        d.rectangle([px, py, px + pw, py + ph], fill=(42, 42, 40, 255))
    d.rectangle([px, py, px + pw, py + ph], outline=(*DARK_INK, 220), width=2)

    fb = load_font("inter", 19, 600)
    by = oy + 338
    for ln in body_lines[:4]:
        wrapped = _wrap_text(d, f"• {_smart_truncate(ln, 62)}", fb, nw - 64)[:2]
        for wl in wrapped:
            if by > oy + nh - 30:
                break
            d.text((ox + 28, by), wl, font=fb, fill=(*DARK_INK, 242))
            by += 25
        by += 8

    return np.array(paper.rotate(-2.2, resample=Image.BICUBIC, expand=True))


def _render_dossier_card(tag: str, title: str, subtitle: str, rot_deg: float) -> np.ndarray:
    cw, ch = 556, 236
    card = Image.new("RGBA", (cw + 44, ch + 44), (0, 0, 0, 0))
    sd = ImageDraw.Draw(card)
    sd.rounded_rectangle([24, 28, 24 + cw, 28 + ch], radius=8, fill=(0, 0, 0, 140))
    card = card.filter(ImageFilter.GaussianBlur(10))
    d = ImageDraw.Draw(card)
    ox, oy = 20, 20
    d.rounded_rectangle([ox, oy, ox + cw, oy + ch], radius=6, fill=(*CREAM_PAPER, 255))

    ftag = load_font("inter", 17, 700)
    d.text((ox + 26, oy + 18), _smart_truncate(tag, 28).upper(), font=ftag, fill=(*MUTED_DARK, 255))

    t_clean = _smart_truncate(title, 76).upper()
    ft = load_font("oswald", 30, 700)
    t_lines = _wrap_text(d, t_clean, ft, cw - 52)
    if len(t_lines) > 2:
        ft = load_font("oswald", 24, 700)
        t_lines = _wrap_text(d, t_clean, ft, cw - 52)[:2]
    ty = oy + 44
    line_step = 34 if ft.size >= 28 else 28
    for tl in t_lines[:2]:
        d.text((ox + 26, ty), tl, font=ft, fill=(*DARK_INK, 255))
        ty += line_step

    fs = load_font("playfair_italic", 21, 500)
    sub_lines = _wrap_text(d, _smart_truncate(subtitle, 64), fs, cw - 220)[:2]
    sy = max(ty + 10, oy + 132)
    for sl in sub_lines:
        if sy > oy + ch - 28:
            break
        d.text((ox + 26, sy), sl, font=fs, fill=(*MUTED_DARK, 255))
        sy += 26

    return np.array(card.rotate(rot_deg, resample=Image.BICUBIC, expand=True))


def _render_timeline_step(num: int, label: str, sub: str, fraction: float, is_last: bool) -> np.ndarray:
    cw, ch = 580, 148
    card = Image.new("RGBA", (cw + 36, ch + 36), (0, 0, 0, 0))
    sd = ImageDraw.Draw(card)
    sd.rounded_rectangle([84, 22, 18 + cw, 16 + ch], radius=10, fill=(0, 0, 0, 130))
    card = card.filter(ImageFilter.GaussianBlur(8))
    d = ImageDraw.Draw(card)
    ox, oy = 18, 16

    # Vertical timeline spine & numbered crimson node
    nx, ny = ox + 30, oy + 62
    if not is_last:
        d.line([(nx, ny + 18), (nx, oy + ch + 20)], fill=(*CRIMSON, 180), width=4)
    d.ellipse([nx - 22, ny - 22, nx + 22, ny + 22], fill=(*CRIMSON, 255))
    fn = load_font("oswald", 24, 700)
    nt = str(num)
    nw = d.textlength(nt, font=fn)
    d.text((nx - nw / 2, ny - 15), nt, font=fn, fill=(*OFFWHITE, 255))

    cx0 = ox + 74
    d.rounded_rectangle([cx0, oy, ox + cw, oy + ch - 10], radius=8, fill=(*CREAM_PAPER, 255))
    d.rectangle([cx0, oy + 12, cx0 + 7, oy + ch - 22], fill=(*CRIMSON, 255))

    fl = load_font("oswald", _fit_size("oswald", label.upper(), 30, cw - 120, 700, 20), 700)
    d.text((cx0 + 24, oy + 18), _smart_truncate(label, 34).upper(), font=fl, fill=(*DARK_INK, 255))

    if sub:
        fs = load_font("inter", 20, 600)
        for idx_s, sl in enumerate(_wrap_text(d, _smart_truncate(sub, 68), fs, cw - 122)[:2]):
            d.text((cx0 + 24, oy + 58 + idx_s * 24), sl, font=fs, fill=(*MUTED_DARK, 255))

    bx0, bx1 = cx0 + 24, ox + cw - 24
    by = oy + ch - 26
    d.rectangle([bx0, by, bx1, by + 6], fill=(208, 200, 188, 255))
    fw = max(24, int((bx1 - bx0) * _clamp(fraction, 0.15, 1.0)))
    d.rectangle([bx0, by, bx0 + fw, by + 6], fill=(*CRIMSON, 255))
    return np.array(card)


def _render_action_card(num: int, text: str) -> np.ndarray:
    cw, ch = 580, 138
    card = Image.new("RGBA", (cw + 40, ch + 40), (0, 0, 0, 0))
    sd = ImageDraw.Draw(card)
    sd.rounded_rectangle([24, 26, 24 + cw, 26 + ch], radius=10, fill=(0, 0, 0, 145))
    card = card.filter(ImageFilter.GaussianBlur(9))
    d = ImageDraw.Draw(card)
    ox, oy = 20, 20
    d.rounded_rectangle([ox, oy, ox + cw, oy + ch], radius=8, fill=(*CREAM_PAPER, 255))
    d.rectangle([ox, oy + 12, ox + 9, oy + ch - 12], fill=(*CRIMSON, 255))

    d.rounded_rectangle([ox + 26, oy + 42, ox + 78, oy + 94], radius=10, fill=(*CRIMSON, 255))
    fn = load_font("oswald", 28, 700)
    nt = f"0{num}"
    nw = d.textlength(nt, font=fn)
    d.text((ox + 52 - nw / 2, oy + 50), nt, font=fn, fill=(*OFFWHITE, 255))

    t_clean = _smart_truncate(text, 76)
    ft = load_font("inter", 24, 700)
    lines = _wrap_text(d, t_clean, ft, cw - 124)
    if len(lines) > 2:
        ft = load_font("inter", 21, 700)
        lines = _wrap_text(d, t_clean, ft, cw - 124)[:2]
    ty = oy + (36 if len(lines) == 2 else 52)
    for ln in lines[:2]:
        d.text((ox + 98, ty), ln, font=ft, fill=(*DARK_INK, 255))
        ty += 30
    return np.array(card)


def _render_rubber_stamp(label: str, rot_deg: float = -12.0) -> np.ndarray:
    txt = _smart_truncate(label or "CRITIQUE", 12).upper()
    f = load_font("oswald", 34, 700)
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    tw = int(probe.textlength(txt, font=f))
    bw, bh = tw + 36, 62
    img = Image.new("RGBA", (bw + 24, bh + 24), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle([12, 12, 12 + bw, 12 + bh], outline=(*CRIMSON, 235), width=5)
    d.rectangle([17, 17, 7 + bw, 7 + bh], outline=(*CRIMSON, 140), width=2)
    d.text((30, 17), txt, font=f, fill=(*CRIMSON, 235))
    return np.array(img.rotate(rot_deg, resample=Image.BICUBIC, expand=True))


def _render_hero_text(lead: str, emphasis: str, tail: str) -> np.ndarray:
    img = Image.new("RGBA", (W, 410), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    fl = load_font("inter", 30, 600)
    if lead:
        lead_c = _smart_truncate(lead, 42)
        lw = d.textlength(lead_c, font=fl)
        d.text(((W - lw) / 2, 24), lead_c, font=fl, fill=(*OFFWHITE, 245))

    em = _smart_truncate(emphasis or "alerte", 22)
    sz_e = _fit_size("playfair_italic", em, 126, 620, 800, 54)
    fe = load_font("playfair_italic", sz_e, 800)
    ew = d.textlength(em, font=fe)
    d.text(((W - ew) / 2 + 3, 74), em, font=fe, fill=(0, 0, 0, 160))
    d.text(((W - ew) / 2, 70), em, font=fe, fill=(*CRIMSON, 255))

    if tail:
        tail_c = _smart_truncate(tail, 46)
        ft = load_font("inter", _fit_size("inter", tail_c, 30, 620, 600, 20), 600)
        tw = d.textlength(tail_c, font=ft)
        ty = 78 + int(sz_e * 1.26) + 12
        d.text(((W - tw) / 2, ty), tail_c, font=ft, fill=(*OFFWHITE, 245))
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
    img = Image.new("RGBA", (700, 74), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    sp_w = d.textlength(" ", font=f)

    tokens: list[tuple[str, float, bool, bool]] = []
    for i, (word_txt, _, _) in enumerate(active_chunk):
        is_cur = i == active_idx
        clean = word_txt.strip(".,:;!?…")
        is_box = is_cur and (len(clean) >= 7 or clean.isupper() or word_txt.endswith(("?", "!")))
        ww = d.textlength(word_txt, font=f)
        tokens.append((word_txt, ww, is_cur, is_box))

    box_pad = 14.0
    tot_w = sum(ww + (2 * box_pad if is_box else 0.0) for _, ww, _, is_box in tokens)
    tot_w += sp_w * max(0, len(tokens) - 1)
    x = (700.0 - tot_w) / 2.0

    for word_txt, ww, is_cur, is_box in tokens:
        if is_box:
            d.rectangle([x + 2, 10, x + ww + 2 * box_pad - 2, 56], fill=(*OFFWHITE, 245))
            d.text((x + box_pad, 14), word_txt, font=f, fill=(*DARK_INK, 255))
            x += ww + 2 * box_pad + sp_w
        elif is_cur:
            d.text((x + 2, 16), word_txt, font=f, fill=(0, 0, 0, 200))
            d.text((x, 14), word_txt, font=f, fill=(*CRIMSON, 255))
            x += ww + sp_w
        else:
            d.text((x + 2, 16), word_txt, font=f, fill=(0, 0, 0, 200))
            d.text((x, 14), word_txt, font=f, fill=(*OFFWHITE, 245))
            x += ww + sp_w
    return np.array(img)


def _prepare_news_media(storyboard: VideoStoryboard, work_dir: pathlib.Path) -> dict[str, np.ndarray]:
    media_dir = work_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    loaded: dict[str, np.ndarray] = {}
    budget = 8

    for sc in storyboard.scenes:
        if sc.type == "outro":
            continue
        prompt = str(sc.data.get("image_prompt") or "").strip()
        needs_img = bool(prompt) or sc.type in ("hook", "callout", "cards4", "big_stat", "levels", "versus", "ranking_bars")
        if not needs_img:
            continue
        if not prompt:
            prompt = (
                f"Editorial moody documentary photograph illustrating {storyboard.topic}: "
                f"{sc.kicker or sc.display[:80]}, dramatic lighting, dark shadows, realistic, no text"
            )
        out_path = media_dir / f"{sc.id}.jpg"
        path = None
        if budget > 0:
            path = fetch_ai_illustration(prompt, out_path)
            if path is not None:
                budget -= 1
        if path is None:
            path = fetch_pexels_photo(f"{storyboard.topic} {sc.kicker}", out_path)
        if path is None:
            path = fetch_wikimedia_photo(f"{storyboard.topic} technology", out_path)
        if path is not None and path.is_file():
            try:
                loaded[sc.id] = np.array(Image.open(path).convert("RGB"))
            except Exception:
                pass

    # Never leave a visual Polaroid / newspaper empty if at least 1 real image was fetched
    pool = list(loaded.values())
    if pool:
        p_idx = 0
        for sc in storyboard.scenes:
            if sc.type != "outro" and sc.id not in loaded and sc.type in ("hook", "callout", "cards4", "big_stat", "levels", "versus", "ranking_bars"):
                loaded[sc.id] = pool[p_idx % len(pool)]
                p_idx += 1
    return loaded


def _snap_to_word(
    target_t: float,
    words: list[tuple[str, float, float]],
    max_shift: float = 0.28,
) -> float:
    """Snap a reveal/SFX timestamp onto the closest spoken word onset within ±max_shift."""
    if not words:
        return max(0.03, target_t)
    best_t = target_t
    best_dist = max_shift + 1e-6
    for _, wa, _ in words:
        d = abs(float(wa) - target_t)
        if d < best_dist:
            best_dist = d
            best_t = float(wa)
    return max(0.03, best_t if best_dist <= max_shift else target_t)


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
    scene_drawers: dict[str, Callable[[float, float], np.ndarray]] = {}
    scene_events: dict[str, list[tuple[float, str, float]]] = {}

    for idx, entry in enumerate(timeline):
        sc: SceneSpec = entry["scene"]
        sid = sc.id
        dur = float(entry["D"])
        words = word_timings_by_scene.get(sid, [])
        img_rgb = media_map.get(sid)
        events: list[tuple[float, str, float]] = []

        if sc.type == "outro":
            default_emp = "abonne-toi." if "abonne-toi" in sc.display.lower() else "abonnez-vous."
            punch = str(sc.data.get("emphasis_word") or default_emp)
            hero_sp = _render_hero_text("Pour ne rien rater chaque jour,", punch, "ACTU TECH • IA & CYBERSÉCURITÉ")
            events = [(0.02, "boom", 0.68), (0.30, "shutter", 0.48)]

            def draw_outro(t: float, d_dur: float, sp=hero_sp) -> np.ndarray:
                fr = outro_bg.copy()
                u = _ease_out_cubic(t / 0.35)
                _blit(fr, sp, W / 2, 580, scale=0.94 + 0.06 * u, alpha=u)
                return fr

            scene_drawers[sid] = draw_outro
            scene_events[sid] = events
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
            hero_sp = _render_hero_text(lead, emphasis, tail)
            t_mid = _snap_to_word(min(dur - 0.9, max(1.6, dur * 0.52)), words)
            events = [(0.02, "boom", 0.72), (0.34, "shutter", 0.52), (t_mid, "swoosh", 0.38)]

            def draw_hero(t: float, d_dur: float, im=img_rgb, sp=hero_sp) -> np.ndarray:
                fr = _render_ken_burns_bg(im, t, d_dur, darken=0.46) if im is not None else walnut_bg.copy()
                u = _ease_out_cubic(t / 0.32)
                _blit(fr, sp, W / 2, 620 + (1.0 - u) * 18, scale=0.95 + 0.05 * u, alpha=u)
                return fr

            scene_drawers[sid] = draw_hero
            scene_events[sid] = events
            continue

        if sc.type == "callout":
            headline = " ".join(seg[0] for row in sc.title_lines for seg in row).strip() or sc.kicker or "CONSEIL PRATIQUE"
            hdr_sp = _render_year_header(sc.kicker or "CONSEIL PRATIQUE", headline)
            l1 = str(sc.data.get("line1") or "").strip()
            l2 = str(sc.data.get("line2") or "").strip()
            if not (l1 or l2):
                l1 = _smart_truncate(str(sc.data.get("body") or sc.display), 72)
            cards: list[tuple[np.ndarray, float, float]] = []
            events = [(0.01, "whip", 0.52)]
            if l1:
                c1_sp = _render_action_card(1, l1)
                t_c1 = _snap_to_word(0.22, words)
                cards.append((c1_sp, 470.0, t_c1))
                events.append((t_c1, "page", 0.58))
            if l2:
                c2_sp = _render_action_card(2, l2)
                t_c2 = _snap_to_word(max(0.95, min(dur - 1.2, dur * 0.46)), words)
                cards.append((c2_sp, 650.0, t_c2))
                events.extend([(t_c2, "page", 0.56), (t_c2 + 0.22, "stamp", 0.52)])

            def draw_callout(t: float, d_dur: float, im=img_rgb, h=hdr_sp, cs=cards) -> np.ndarray:
                fr = _render_ken_burns_bg(im, t, d_dur, darken=0.38) if im is not None else forest_bg.copy()
                uh = _ease_out_cubic(t / 0.28)
                _blit(fr, h, W / 2, 185, alpha=uh)
                for sp_c, cy, t_in in cs:
                    if t < t_in:
                        continue
                    uc = _ease_out_back((t - t_in) / 0.30, 1.25)
                    al = _clamp((t - t_in) / 0.18)
                    _blit(fr, sp_c, W / 2, cy + (1.0 - _ease_out_cubic((t - t_in) / 0.28)) * 22, scale=0.93 + 0.07 * uc, alpha=al)
                return fr

            scene_drawers[sid] = draw_callout
            scene_events[sid] = events
            continue

        if sc.type == "checklist":
            headline = " ".join(seg[0] for row in sc.title_lines for seg in row).strip() or str(sc.data.get("card_title") or "MESURES DE PROTECTION")
            hdr_sp = _render_year_header(sc.kicker or "PLAN D'ACTION", headline)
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
            start_y = 435 if n_cards <= 2 else 390
            step_y = 175 if n_cards <= 2 else 160
            max_t = max(0.85, min(dur - 1.7, dur * 0.48))
            action_cards: list[tuple[np.ndarray, float, float]] = []
            events = [(0.01, "page", 0.56)]
            for ci, rtxt in enumerate(uniq_c[:3]):
                base_t = 0.20 if n_cards == 1 else (0.20 + ci * (max_t - 0.20) / (n_cards - 1))
                t_in = _snap_to_word(base_t, words)
                action_cards.append((_render_action_card(ci + 1, rtxt), start_y + ci * step_y, t_in))
                events.append((t_in, "ui_click" if ci % 2 == 0 else "page", 0.52))

            stamp_txt = str(sc.data.get("stamp_text") or "VÉRIFIÉ")
            st1 = _render_rubber_stamp(stamp_txt, -10.0)
            t_stamp = _snap_to_word(max(max_t + 0.25, min(dur - 1.2, dur * 0.58)), words)
            events.extend([(t_stamp, "stamp", 0.72), (t_stamp + 0.03, "boom", 0.58)])

            def draw_checklist(t: float, d_dur: float, h=hdr_sp, cs=action_cards, st=st1, ts=t_stamp) -> np.ndarray:
                fr = forest_bg.copy()
                uh = _ease_out_cubic(t / 0.28)
                _blit(fr, h, W / 2, 175, alpha=uh)
                for sp_c, cy, t_in in cs:
                    if t < t_in:
                        continue
                    uc = _ease_out_cubic((t - t_in) / 0.28)
                    _blit(fr, sp_c, W / 2, cy + (1.0 - uc) * 20, alpha=uc)
                if t >= ts:
                    su = _clamp((t - ts) / 0.16)
                    sc_st = 2.1 - 1.1 * _ease_out_back(su, 1.4)
                    _blit(fr, st, W / 2 + 165, 835, scale=sc_st, alpha=su)
                return fr

            scene_drawers[sid] = draw_checklist
            scene_events[sid] = events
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
                    t1 = f"{good_lbl} : {good_val}" if good_val else good_lbl
                    dossier_entries.append((t1, sc.kicker or "FAIT CONFIRMÉ"))
                if bad_lbl:
                    t2 = f"{bad_lbl} : {bad_val}" if bad_val else bad_lbl
                    dossier_entries.append((t2, str(sc.data.get("card_title") or "RISQUE ACTUEL")))

            if not dossier_entries:
                items = sc.data.get("items") or []
                for idx_it, it in enumerate(items[:2]):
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

            c1 = _render_dossier_card("DOSSIER N° 1", dossier_entries[0][0], dossier_entries[0][1], -1.4)
            c2 = (
                _render_dossier_card("DOSSIER N° 2", dossier_entries[1][0], dossier_entries[1][1], 1.4)
                if len(dossier_entries) > 1
                else None
            )
            stamp_txt = str(sc.data.get("stamp_text") or "CRITIQUE")
            st1 = _render_rubber_stamp(stamp_txt, -12.0)

            t_c2 = _snap_to_word(max(0.85, min(dur - 1.8, dur * 0.34)), words)
            t_stamp = _snap_to_word(max(t_c2 + 0.40, min(dur - 1.1, dur * 0.58)), words)
            events = [(0.01, "page", 0.58), (0.18, "glitch", 0.38)]
            if c2 is not None:
                events.append((t_c2, "page", 0.56))
            events.extend([(t_stamp, "stamp", 0.74), (t_stamp + 0.03, "boom", 0.60)])

            def draw_dossier(t: float, d_dur: float, a=c1, b=c2, st=st1, tc2=t_c2, ts=t_stamp) -> np.ndarray:
                fr = desk_bg.copy()
                u1 = _ease_out_cubic(t / 0.28)
                c1_y = 375 if b is not None else 500
                _blit(fr, a, W / 2, c1_y + (1.0 - u1) * 20, alpha=u1)
                if b is not None and t >= tc2:
                    u2 = _ease_out_cubic((t - tc2) / 0.28)
                    if u2 > 0.02:
                        _blit(fr, b, W / 2, 660 + (1.0 - u2) * 20, alpha=u2)
                if t >= ts:
                    su = _clamp((t - ts) / 0.16)
                    sc_st = 2.2 - 1.2 * _ease_out_back(su, 1.4)
                    _blit(fr, st, W / 2 + 150, c1_y + 82, scale=sc_st, alpha=su)
                return fr

            scene_drawers[sid] = draw_dossier
            scene_events[sid] = events
            continue

        if sc.type == "levels":
            headline = " ".join(seg[0] for row in sc.title_lines for seg in row).strip() or sc.kicker or "CHRONOLOGIE"
            hdr_sp = _render_year_header(sc.kicker or "CHRONOLOGIE DE CRISE", headline)
            raw_items = sc.data.get("items") or []
            n_items = max(1, min(3, len(raw_items)))
            t_max = max(1.0, min(dur - 1.4, dur * 0.56))
            t_steps: list[tuple[np.ndarray, float, float]] = []
            events = [(0.01, "whoosh", 0.48)]
            for li, it in enumerate(raw_items[:3]):
                if isinstance(it, dict):
                    lbl = str(it.get("label") or it.get("title") or f"Étape {li + 1}")
                    sub = str(it.get("sub") or it.get("subtitle") or "")
                    frac = _safe_float(it.get("fraction"), 0.4 + li * 0.25)
                else:
                    lbl, sub, frac = str(it), "", 0.4 + li * 0.25
                sp_tl = _render_timeline_step(li + 1, lbl, sub, frac, li == n_items - 1)
                base_t = 0.22 if n_items == 1 else (0.22 + li * (t_max - 0.22) / (n_items - 1))
                t_in = _snap_to_word(base_t, words)
                t_steps.append((sp_tl, 405.0 + li * 168.0, t_in))
                events.append((t_in, "ui_click" if li < n_items - 1 else "shutter", 0.54))

            stamp_txt = str(sc.data.get("stamp_text") or "").strip()
            st_tl = _render_rubber_stamp(stamp_txt, -10.0) if stamp_txt else None
            t_st = _snap_to_word(max(t_max + 0.30, min(dur - 1.0, dur * 0.68)), words)
            if st_tl is not None:
                events.append((t_st, "stamp", 0.68))

            def draw_timeline(t: float, d_dur: float, h=hdr_sp, steps_tl=t_steps, st=st_tl, ts=t_st) -> np.ndarray:
                fr = walnut_bg.copy()
                uh = _ease_out_cubic(t / 0.28)
                _blit(fr, h, W / 2, 172, alpha=uh)
                for sp_tl, cy, t_in in steps_tl:
                    if t < t_in:
                        continue
                    ut = _ease_out_cubic((t - t_in) / 0.28)
                    _blit(fr, sp_tl, W / 2, cy + (1.0 - ut) * 18, alpha=ut)
                if st is not None and t >= ts:
                    su = _clamp((t - ts) / 0.16)
                    sc_st = 2.0 - 1.0 * _ease_out_back(su, 1.3)
                    _blit(fr, st, W / 2 + 165, 865, scale=sc_st, alpha=su)
                return fr

            scene_drawers[sid] = draw_timeline
            scene_events[sid] = events
            continue

        if sc.type in ("cards4", "versus", "ranking_bars"):
            year_tag = str(sc.data.get("year_or_tag") or "2026")
            hdr_sp = _render_year_header(sc.kicker or "ACTU TECH", year_tag)
            headline = " ".join(seg[0] for row in sc.title_lines for seg in row).strip() or sc.kicker or "INFO TECH"
            items = sc.data.get("items") or sc.data.get("rows") or []
            bullets: list[str] = []
            for it in items[:4]:
                if isinstance(it, dict):
                    t_b = str(it.get("title") or it.get("label") or "").strip()
                    s_b = str(it.get("subtitle") or it.get("sub") or "").strip()
                    bullets.append(f"{t_b} — {s_b}" if (t_b and s_b) else (t_b or s_b))
                else:
                    bullets.append(str(it))
            if not bullets:
                bullets = [sc.display]
            news_sp = _render_newspaper_card(headline, bullets, img_rgb)
            t_shutter = _snap_to_word(0.24, words)
            t_mid = _snap_to_word(min(dur - 1.1, max(1.4, dur * 0.48)), words)
            events = [(0.01, "page", 0.60), (t_shutter, "shutter", 0.52), (t_mid, "ui_click", 0.44)]

            def draw_news_card(t: float, d_dur: float, h=hdr_sp, n=news_sp) -> np.ndarray:
                fr = forest_bg.copy()
                u = _ease_out_cubic(t / 0.28)
                _blit(fr, h, W / 2, 165, alpha=u)
                nu = _ease_out_back((t - 0.14) / 0.34, 1.3)
                if t >= 0.14:
                    _blit(fr, n, W / 2, 625 + (1.0 - _ease_out_cubic((t - 0.14) / 0.3)) * 28, scale=0.92 + 0.08 * nu, alpha=_clamp((t - 0.14) / 0.2))
                return fr

            scene_drawers[sid] = draw_news_card
            scene_events[sid] = events
            continue

        # big_stat or fallback -> Walnut spotlight + stat/year + Polaroid
        val_txt = (
            f"{sc.data.get('stat_prefix', '')}{sc.data.get('stat_value', '')}{sc.data.get('stat_suffix', '')}".strip()
            or str(sc.data.get("year_or_tag") or "")
            or (" ".join(seg[0] for row in sc.title_lines for seg in row).strip() or "2026")
        )
        hdr_sp = _render_year_header(sc.kicker or "FAIT MARQUANT", val_txt)
        cap_txt = str(sc.data.get("card_label") or sc.data.get("footer_text") or sc.kicker or storyboard.topic)
        pol_sp = _render_polaroid(img_rgb, cap_txt, rot_deg=(-2.6 if idx % 2 == 0 else 2.6))
        t_sh = _snap_to_word(0.22, words)
        t_mid = _snap_to_word(min(dur - 1.1, max(1.3, dur * 0.48)), words)
        events = [(0.01, "whoosh", 0.50), (t_sh, "shutter", 0.58), (t_mid, "pop_soft", 0.42)]

        def draw_polaroid_scene(t: float, d_dur: float, h=hdr_sp, p=pol_sp) -> np.ndarray:
            fr = walnut_bg.copy()
            u = _ease_out_cubic(t / 0.28)
            _blit(fr, h, W / 2, 175, alpha=u)
            if t >= 0.14:
                pu = _ease_out_back((t - 0.14) / 0.34, 1.3)
                _blit(fr, p, W / 2, 610 + (1.0 - _ease_out_cubic((t - 0.14) / 0.3)) * 26, scale=0.92 + 0.08 * pu, alpha=_clamp((t - 0.14) / 0.2))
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
