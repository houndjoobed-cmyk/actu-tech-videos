"""CENIT / Apple Editorial UI renderer for 'concept' explainer videos (720x1280)."""

from __future__ import annotations

import pathlib
import re
from typing import Any, Callable

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from automation.media_assets import fetch_brand_logo, fetch_ui_icon, load_font
from automation.schema import SceneSpec, VideoStoryboard

W, H = 720, 1280

CREAM_CENTER = (245, 239, 230)
CREAM_EDGE = (229, 214, 197)
INK = (26, 25, 24)
MUTED = (115, 108, 98)
TERRACOTTA = (200, 109, 81)
TERRACOTTA_HEX = "#C86D51"
SAGE_BG = (223, 236, 224)
SAGE_INK = (46, 107, 68)
SAGE_HEX = "#2E6B44"
CARD_DARK = (30, 29, 27)
WHITE = (255, 255, 255)
BLUE_ACC = (68, 108, 179)
BLUE_HEX = "#446CB3"
MUTED_HEX = "#736C62"


def _clamp(x: float, a: float = 0.0, b: float = 1.0) -> float:
    return max(a, min(b, x))


def _safe_float(val: Any, default: float | None = None) -> float | None:
    if val is None or isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", ".").rstrip("% ").strip()
    if not s:
        return default
    try:
        return float(s)
    except ValueError:
        return default


def _ease_out_cubic(u: float) -> float:
    u = _clamp(u)
    return 1.0 - (1.0 - u) ** 3


def _ease_out_back(u: float, k: float = 1.6) -> float:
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
            cur = w if not cur else cand
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def _fit_size(text: str, start_sz: int, max_w: int, weight: int = 800, min_sz: int = 22) -> int:
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    sz = start_sz
    while sz > min_sz:
        f = load_font("inter", sz, weight)
        if probe.textlength(text, font=f) <= max_w:
            return sz
        sz -= 2
    return min_sz


def _make_backdrop() -> np.ndarray:
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    dx = (xx - W * 0.5) / (W * 0.65)
    dy = (yy - H * 0.44) / (H * 0.62)
    r2 = np.clip(dx * dx + dy * dy, 0.0, 1.35)
    t = np.clip(r2 ** 0.85, 0.0, 1.0)[..., None]
    c0 = np.array(CREAM_CENTER, dtype=np.float32)
    c1 = np.array(CREAM_EDGE, dtype=np.float32)
    bg = c0 * (1.0 - t) + c1 * t
    for gx in range(0, W, 60):
        bg[:, gx : gx + 1] -= 5.0
    for gy in range(0, H, 60):
        bg[gy : gy + 1, :] -= 5.0
    return np.clip(bg, 0, 255).astype(np.uint8)


def _draw_soft_card(
    w: int,
    h: int,
    radius: int = 22,
    fill: tuple[int, int, int] = WHITE,
    shadow_alpha: int = 34,
    blur: int = 14,
    pad: int = 24,
) -> tuple[Image.Image, int, int]:
    cw, ch = w + pad * 2, h + pad * 2 + 6
    sh = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    sd.rounded_rectangle(
        [pad, pad + 8, pad + w, pad + 8 + h],
        radius=radius,
        fill=(38, 28, 18, shadow_alpha),
    )
    sh = sh.filter(ImageFilter.GaussianBlur(blur))
    d = ImageDraw.Draw(sh)
    d.rounded_rectangle([pad, pad, pad + w, pad + h], radius=radius, fill=(*fill, 255))
    return sh, pad, pad


def _render_top_chrome(brand_name: str) -> np.ndarray:
    img = Image.new("RGBA", (W, 96), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.line([(44, 62), (66, 38), (88, 62)], fill=(*INK, 210), width=3)
    d.line([(40, 62), (92, 62)], fill=(*INK, 210), width=2)
    d.line([(66, 38), (66, 62)], fill=(*TERRACOTTA, 220), width=2)
    label = "ACTU TECH"
    f = load_font("inter", 17, 600)
    short = str(brand_name or label).split("/")[0].strip().upper()[:14] or label
    spaced = " ".join(short)
    tw = d.textlength(spaced, font=f)
    d.text((W - 42 - tw, 42), spaced, font=f, fill=(*INK, 180))
    return np.array(img)


def _extract_chapter(scene: SceneSpec, idx: int, total: int) -> tuple[str, str]:
    raw_ch = str(scene.data.get("chapter") or "").strip()
    m = re.match(r"^(\d+)\s+(.+)$", raw_ch)
    if m:
        return m.group(1), _smart_truncate(m.group(2), 26)
    if idx == 0:
        return "1", "L'essentiel"
    if idx < max(2, total // 2):
        return "2", _smart_truncate(scene.kicker.title() if scene.kicker else "Comment ça marche", 26)
    return "3", _smart_truncate(scene.kicker.title() if scene.kicker else "En pratique", 26)


def _render_chapter_pill(num: str, label: str) -> np.ndarray:
    f_num = load_font("inter", 19, 800)
    f_lbl = load_font("inter", 22, 700)
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    lbl_clean = _smart_truncate(label, 28)
    lw = int(probe.textlength(lbl_clean, font=f_lbl))
    pill_w = max(210, lw + 82)
    pill_h = 46
    card, px, py = _draw_soft_card(pill_w, pill_h, radius=23, fill=WHITE, shadow_alpha=24, blur=9, pad=14)
    d = ImageDraw.Draw(card)
    bx, by = px + 10, py + 8
    d.rounded_rectangle([bx, by, bx + 30, by + 30], radius=8, fill=(*CARD_DARK, 255))
    nw = d.textlength(num, font=f_num)
    d.text((bx + (30 - nw) / 2, by + 4), num, font=f_num, fill=(*WHITE, 255))
    d.text((bx + 42, by + 2), lbl_clean, font=f_lbl, fill=(*INK, 255))
    return np.array(card)


def _render_title_sprite(scene: SceneSpec) -> np.ndarray:
    lines = scene.title_lines or [[(scene.kicker or "TECH", "ink")]]
    rendered_lines: list[tuple[list[tuple[str, tuple[int, int, int]]], Any]] = []
    max_h = 0
    for row in lines[:2]:
        full = " ".join(seg[0] for seg in row).strip()
        sz = _fit_size(full, 54, 620, weight=800, min_sz=28)
        f = load_font("inter", sz, 800)
        segs: list[tuple[str, tuple[int, int, int]]] = []
        for txt, col_name in row:
            col = TERRACOTTA if col_name == "red" else INK
            segs.append((txt, col))
        rendered_lines.append((segs, f))
        max_h += int(sz * 1.24)

    img = Image.new("RGBA", (W, max(90, max_h + 24)), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    y = 8
    for segs, f in rendered_lines:
        parts = [(t, c, d.textlength(t + " ", font=f)) for t, c in segs]
        tot_w = sum(p[2] for p in parts) - d.textlength(" ", font=f)
        x = (W - tot_w) / 2.0
        for t, c, pw in parts:
            d.text((x, y), t, font=f, fill=(*c, 255))
            x += pw
        y += int(f.size * 1.22)
    return np.array(img)


def _make_logo_tile(
    logo_path: pathlib.Path | None,
    fallback_label: str,
    icon_path: pathlib.Path | None = None,
) -> np.ndarray:
    tile, px, py = _draw_soft_card(156, 156, radius=34, fill=WHITE, shadow_alpha=42, blur=16, pad=26)
    if logo_path and logo_path.is_file():
        try:
            logo = Image.open(logo_path).convert("RGBA").resize((104, 104), Image.LANCZOS)
            mask = Image.new("L", (104, 104), 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, 103, 103], radius=22, fill=255)
            tile.paste(logo, (px + 26, py + 26), mask)
            return np.array(tile)
        except Exception:
            pass
    d = ImageDraw.Draw(tile)
    if icon_path and icon_path.is_file():
        try:
            tint = (
                min(255, int(TERRACOTTA[0] * 0.16 + 218)),
                min(255, int(TERRACOTTA[1] * 0.16 + 218)),
                min(255, int(TERRACOTTA[2] * 0.16 + 218)),
            )
            d.rounded_rectangle([px + 22, py + 22, px + 134, py + 134], radius=24, fill=(*tint, 255))
            ico = Image.open(icon_path).convert("RGBA").resize((66, 66), Image.LANCZOS)
            tile.paste(ico, (px + 45, py + 45), ico)
            return np.array(tile)
        except Exception:
            pass
    d.rounded_rectangle([px + 22, py + 22, px + 134, py + 134], radius=24, fill=(*CARD_DARK, 255))
    lbl = (fallback_label or "AI")[:4].upper()
    f = load_font("inter", 34 if len(lbl) <= 3 else 26, 800)
    tw = d.textlength(lbl, font=f)
    d.text((px + 78 - tw / 2, py + 58), lbl, font=f, fill=(*WHITE, 255))
    return np.array(tile)


def _pick_icon_slug(explicit_icon: str, title: str, subtitle: str) -> str:
    clean = str(explicit_icon or "").strip().lower()
    if clean:
        return clean
    hay = f"{title} {subtitle}".lower()
    rules = [
        (("cloud", "héberg", "serveur", "deploy", "déploi"), "cloud"),
        (("docker", "conteneur", "container", "boîte", "emball"), "docker"),
        (("base", "donnée", "stock", "sql", "volume", "fichier"), "database"),
        (("sécur", "isol", "pare-feu", "shield", "protec", "attaque"), "shield"),
        (("clé", "auth", "token", "secret", "chiffre", "mdp"), "lock"),
        (("git", "dépôt", "commit", "branch"), "git"),
        (("pull request", "fusion", "merge"), "pr"),
        (("code", "script", "dockerfile", "dev", "prog"), "code"),
        (("terminal", "cli", "commande", "shell"), "terminal"),
        (("rapide", "vitesse", "instant", "perf", "ms", "sec"), "zap"),
        (("cpu", "mémoire", "ram", "noyau", "vm", "machine"), "cpu"),
        (("réseau", "port", "web", "http", "internet", "url"), "globe"),
        (("image", "couche", "layer", "architecture"), "layers"),
        (("lancement", "démarr", "prod", "mise en ligne"), "rocket"),
        (("équipe", "collabor", "partage", "user"), "users"),
        (("ia", "ai", "agent", "modèle", "llm"), "ai"),
    ]
    for kws, slug in rules:
        if any(kw in hay for kw in kws):
            return slug
    return "check"


def _render_ui_row_card(
    title: str,
    subtitle: str,
    icon_path: pathlib.Path | None,
    accent: tuple[int, int, int],
    fallback_glyph: str = "✓",
) -> np.ndarray:
    cw, ch = 608, 122
    card, px, py = _draw_soft_card(cw, ch, radius=20, fill=WHITE, shadow_alpha=28, blur=12, pad=20)
    d = ImageDraw.Draw(card)
    bg_tint = (
        min(255, int(accent[0] * 0.16 + 218)),
        min(255, int(accent[1] * 0.16 + 218)),
        min(255, int(accent[2] * 0.16 + 218)),
    )
    d.rounded_rectangle([px + 20, py + 25, px + 92, py + 97], radius=18, fill=(*bg_tint, 255))

    pasted = False
    if icon_path and icon_path.is_file():
        try:
            ico = Image.open(icon_path).convert("RGBA").resize((42, 42), Image.LANCZOS)
            card.paste(ico, (px + 35, py + 40), ico)
            pasted = True
        except Exception:
            pasted = False
    if not pasted:
        fb = load_font("inter", 28, 800)
        bw = d.textlength(fallback_glyph, font=fb)
        d.text((px + 56 - bw / 2, py + 44), fallback_glyph, font=fb, fill=(*accent, 255))

    title_clean = _smart_truncate(title, 44)
    ft = load_font("inter", _fit_size(title_clean, 26, 468, 800, 18), 800)
    if subtitle.strip():
        d.text((px + 114, py + 22), title_clean, font=ft, fill=(*INK, 255))
        fs = load_font("inter", 20, 500)
        sub_lines = _wrap_text(d, _smart_truncate(subtitle, 90), fs, 470)[:2]
        sy = py + 58
        for sl in sub_lines:
            d.text((px + 114, sy), sl, font=fs, fill=(*MUTED, 255))
            sy += 26
    else:
        title_lines = _wrap_text(d, _smart_truncate(title, 78), ft, 470)[:2]
        ty = py + (30 if len(title_lines) == 2 else 45)
        for tl in title_lines:
            d.text((px + 114, ty), tl, font=ft, fill=(*INK, 255))
            ty += 30
    return np.array(card)


def _render_search_bar(query: str, cursor_on: bool = True) -> np.ndarray:
    cw, ch = 608, 76
    card, px, py = _draw_soft_card(cw, ch, radius=38, fill=CARD_DARK, shadow_alpha=36, blur=14, pad=20)
    d = ImageDraw.Draw(card)
    d.ellipse([px + 26, py + 24, px + 46, py + 44], outline=(*MUTED, 255), width=3)
    d.line([(px + 44, py + 42), (px + 52, py + 50)], fill=(*MUTED, 255), width=3)
    f = load_font("inter", _fit_size(query or "A", 26, 500, 600, 16), 600)
    if query:
        d.text((px + 68, py + 22), query, font=f, fill=(*WHITE, 255))
    if cursor_on:
        qw = d.textlength(query, font=f) if query else 0
        cx = px + 72 + qw
        d.line([(cx, py + 22), (cx, py + 52)], fill=(*TERRACOTTA, 255), width=3)
    return np.array(card)


def _render_terminal_card(title: str, rows: list[str], accent: tuple[int, int, int]) -> np.ndarray:
    cw = 608
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    fr = load_font("inter", 22, 500)
    max_lines_per_row = 5 if len(rows) == 1 else (3 if len(rows) == 2 else 2)
    wrapped_rows: list[list[str]] = []
    total_lines = 0
    for r in rows[:4]:
        ls = _wrap_text(probe, r, fr, cw - 86)[:max_lines_per_row]
        if ls:
            wrapped_rows.append(ls)
            total_lines += len(ls)

    ch = max(185, min(365, 86 + total_lines * 32 + max(0, len(wrapped_rows) - 1) * 14 + 26))
    card, px, py = _draw_soft_card(cw, ch, radius=24, fill=CARD_DARK, shadow_alpha=46, blur=16, pad=24)
    d = ImageDraw.Draw(card)
    for i, c in enumerate(((236, 106, 94), (244, 191, 79), (97, 197, 84))):
        d.ellipse([px + 22 + i * 22, py + 20, px + 34 + i * 22, py + 32], fill=(*c, 255))
    ft = load_font("inter", 20, 700)
    d.text((px + 104, py + 15), _smart_truncate(title, 36), font=ft, fill=(195, 190, 182, 255))
    d.line([(px + 18, py + 52), (px + cw - 18, py + 52)], fill=(58, 55, 52, 255), width=2)

    ry = py + 74
    for idx, lines in enumerate(wrapped_rows):
        dot_c = accent if idx == 0 else (120, 200, 145)
        d.text((px + 26, ry), ">", font=fr, fill=(*dot_c, 255))
        for ln in lines:
            if ry > py + ch - 34:
                break
            d.text((px + 54, ry), ln, font=fr, fill=(242, 238, 232, 255))
            ry += 32
        ry += 14
    return np.array(card)


def _render_stat_card(val_str: str, label: str, footer: str, badge: str) -> np.ndarray:
    cw, ch = 580, 280
    card, px, py = _draw_soft_card(cw, ch, radius=26, fill=WHITE, shadow_alpha=36, blur=16, pad=24)
    d = ImageDraw.Draw(card)
    fv = load_font("inter", _fit_size(val_str, 86, 510, 900, 44), 900)
    vw = d.textlength(val_str, font=fv)
    d.text((px + (cw - vw) / 2, py + 34), val_str, font=fv, fill=(*TERRACOTTA, 255))

    lbl_clean = _smart_truncate(label, 42)
    fl = load_font("inter", _fit_size(lbl_clean, 24, 510, 700, 16), 700)
    lw = d.textlength(lbl_clean, font=fl)
    d.text((px + (cw - lw) / 2, py + 144), lbl_clean, font=fl, fill=(*INK, 255))

    if badge:
        fb = load_font("inter", 19, 700)
        b_clean = _smart_truncate(badge, 26)
        bw = int(d.textlength(b_clean, font=fb)) + 34
        bx = px + (cw - bw) // 2
        d.rounded_rectangle([bx, py + 190, bx + bw, py + 226], radius=18, fill=(*SAGE_BG, 255))
        d.text((bx + 17, py + 196), b_clean, font=fb, fill=(*SAGE_INK, 255))
    elif footer:
        ff = load_font("inter", 20, 500)
        f_clean = _smart_truncate(footer, 46)
        fw = d.textlength(f_clean, font=ff)
        d.text((px + (cw - fw) / 2, py + 196), f_clean, font=ff, fill=(*MUTED, 255))
    return np.array(card)


def _render_bars_card(
    items: list[dict[str, Any]],
    progress: float = 1.0,
    badge_text: str = "",
) -> np.ndarray:
    visible = items[:4]
    cw = 608
    extra_top = 48 if badge_text else 0
    ch = max(160, extra_top + len(visible) * 86 + 44)
    card, px, py = _draw_soft_card(cw, ch, radius=24, fill=WHITE, shadow_alpha=32, blur=14, pad=22)
    d = ImageDraw.Draw(card)
    y = py + 26
    if badge_text:
        fb = load_font("inter", 17, 700)
        b_clean = _smart_truncate(badge_text, 24).upper()
        bw = int(d.textlength(b_clean, font=fb)) + 28
        d.rounded_rectangle([px + 28, y - 4, px + 28 + bw, y + 26], radius=13, fill=(*SAGE_BG, 255))
        d.text((px + 42, y + 1), b_clean, font=fb, fill=(*SAGE_INK, 255))
        y += 46

    fl = load_font("inter", 22, 800)
    fs = load_font("inter", 21, 700)
    pal = [TERRACOTTA, BLUE_ACC, SAGE_INK, MUTED]
    n = max(1, len(visible))
    for i, item in enumerate(visible):
        lbl = _smart_truncate(str(item.get("label") or item.get("title") or f"Option {i + 1}"), 24)
        sub = _smart_truncate(str(item.get("sub") or item.get("subtitle") or ""), 18)
        frac = _clamp(_safe_float(item.get("fraction"), 0.7) or 0.7, 0.10, 1.0)
        is_hl = bool(item.get("highlight", i == 0))
        col = TERRACOTTA if is_hl else pal[(i + 1) % len(pal)]
        local_p = _ease_out_cubic((progress * n - i * 0.55) / max(0.45, n - (n - 1) * 0.55))
        cur_frac = frac * max(0.08, local_p)
        d.text((px + 28, y), lbl, font=fl, fill=(*INK, 255))
        if sub:
            sw = d.textlength(sub, font=fs)
            d.text((px + cw - 28 - sw, y + 1), sub, font=fs, fill=(*(TERRACOTTA if is_hl else MUTED), 255))
        d.rounded_rectangle([px + 28, y + 36, px + cw - 28, y + 56], radius=10, fill=(236, 230, 222, 255))
        bar_w = max(18, int((cw - 56) * cur_frac))
        d.rounded_rectangle([px + 28, y + 36, px + 28 + bar_w, y + 56], radius=10, fill=(*col, 255))
        y += 86
    return np.array(card)


def _render_level_step_card(
    title: str,
    subtitle: str,
    icon_path: pathlib.Path | None,
    accent: tuple[int, int, int],
    fraction: float,
    fallback_glyph: str = "1",
) -> np.ndarray:
    cw, ch = 608, 126
    card, px, py = _draw_soft_card(cw, ch, radius=20, fill=WHITE, shadow_alpha=28, blur=12, pad=20)
    d = ImageDraw.Draw(card)
    bg_tint = (
        min(255, int(accent[0] * 0.16 + 218)),
        min(255, int(accent[1] * 0.16 + 218)),
        min(255, int(accent[2] * 0.16 + 218)),
    )
    d.rounded_rectangle([px + 20, py + 24, px + 90, py + 94], radius=18, fill=(*bg_tint, 255))
    pasted = False
    if icon_path and icon_path.is_file():
        try:
            ico = Image.open(icon_path).convert("RGBA").resize((40, 40), Image.LANCZOS)
            card.paste(ico, (px + 35, py + 39), ico)
            pasted = True
        except Exception:
            pasted = False
    if not pasted:
        fb = load_font("inter", 26, 800)
        bw = d.textlength(fallback_glyph, font=fb)
        d.text((px + 55 - bw / 2, py + 43), fallback_glyph, font=fb, fill=(*accent, 255))

    t_clean = _smart_truncate(title, 34)
    ft = load_font("inter", _fit_size(t_clean, 24, 340, 800, 18), 800)
    d.text((px + 110, py + 20), t_clean, font=ft, fill=(*INK, 255))
    pct_txt = f"{int(round(_clamp(fraction, 0.1, 1.0) * 100))} %"
    fp = load_font("inter", 20, 700)
    pw = d.textlength(pct_txt, font=fp)
    d.text((px + cw - 24 - pw, py + 22), pct_txt, font=fp, fill=(*accent, 255))

    if subtitle.strip():
        fs = load_font("inter", 19, 500)
        d.text((px + 110, py + 52), _smart_truncate(subtitle, 46), font=fs, fill=(*MUTED, 255))

    bar_x0, bar_x1 = px + 110, px + cw - 24
    bar_y = py + 86
    d.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + 12], radius=6, fill=(236, 230, 222, 255))
    fill_w = max(20, int((bar_x1 - bar_x0) * _clamp(fraction, 0.12, 1.0)))
    d.rounded_rectangle([bar_x0, bar_y, bar_x0 + fill_w, bar_y + 12], radius=6, fill=(*accent, 255))
    return np.array(card)


def _render_compare_pill_card(
    is_good: bool,
    label: str,
    value_badge: str,
    icon_path: pathlib.Path | None,
) -> np.ndarray:
    cw, ch = 608, 152
    accent = SAGE_INK if is_good else TERRACOTTA
    pill_bg = SAGE_BG if is_good else (248, 228, 222)
    card, px, py = _draw_soft_card(cw, ch, radius=22, fill=WHITE, shadow_alpha=30, blur=13, pad=20)
    d = ImageDraw.Draw(card)
    d.rounded_rectangle([px + 20, py + 34, px + 96, py + 110], radius=20, fill=(*pill_bg, 255))
    pasted = False
    if icon_path and icon_path.is_file():
        try:
            ico = Image.open(icon_path).convert("RGBA").resize((42, 42), Image.LANCZOS)
            card.paste(ico, (px + 37, py + 51), ico)
            pasted = True
        except Exception:
            pasted = False
    if not pasted:
        sym = "✓" if is_good else "!"
        fsym = load_font("inter", 30, 800)
        sw = d.textlength(sym, font=fsym)
        d.text((px + 58 - sw / 2, py + 52), sym, font=fsym, fill=(*accent, 255))

    badge_clean = _smart_truncate(value_badge or ("PROTÉGÉ" if is_good else "RISQUE"), 18).upper()
    fb = load_font("inter", 17, 800)
    bw = int(d.textlength(badge_clean, font=fb)) + 24
    d.rounded_rectangle([px + 116, py + 22, px + 116 + bw, py + 50], radius=14, fill=(*pill_bg, 255))
    d.text((px + 128, py + 26), badge_clean, font=fb, fill=(*accent, 255))

    lbl_clean = _smart_truncate(label, 68)
    fl = load_font("inter", _fit_size(lbl_clean, 24, 462, 700, 18), 700)
    lines = _wrap_text(d, lbl_clean, fl, 466)[:2]
    ty = py + 62
    for ln in lines:
        d.text((px + 116, ty), ln, font=fl, fill=(*INK, 255))
        ty += 30
    return np.array(card)


def _render_outro_sprites(brand: dict[str, Any]) -> list[tuple[np.ndarray, float, float]]:
    handle = str(brand.get("handle") or "@actutech.ia")
    name = str(brand.get("outro_line_1") or "ACTU TECH").upper()
    sub = str(brand.get("outro_tagline") or "Veille IA, Cyber & Concepts Tech")

    logo_img = Image.new("RGBA", (320, 160), (0, 0, 0, 0))
    d = ImageDraw.Draw(logo_img)
    d.line([(110, 84), (160, 32), (210, 84)], fill=(*INK, 240), width=6)
    d.line([(100, 84), (220, 84)], fill=(*INK, 240), width=4)
    d.line([(160, 32), (160, 84)], fill=(*TERRACOTTA, 255), width=4)
    fn = load_font("inter", 28, 700)
    spaced = " ".join(name[:14])
    nw = d.textlength(spaced, font=fn)
    d.text(((320 - nw) / 2, 108), spaced, font=fn, fill=(*INK, 255))

    p1, px1, py1 = _draw_soft_card(240, 62, radius=31, fill=WHITE, shadow_alpha=28, blur=12, pad=18)
    d1 = ImageDraw.Draw(p1)
    fp = load_font("inter", 24, 700)
    t1 = "Sauvegarde"
    d1.text((px1 + (240 - d1.textlength(t1, font=fp)) / 2, py1 + 16), t1, font=fp, fill=(*INK, 255))

    p2, px2, py2 = _draw_soft_card(240, 62, radius=31, fill=(138, 173, 146), shadow_alpha=28, blur=12, pad=18)
    d2 = ImageDraw.Draw(p2)
    t2 = "✓ Abonné"
    d2.text((px2 + (240 - d2.textlength(t2, font=fp)) / 2, py2 + 16), t2, font=fp, fill=(*WHITE, 255))

    h_img = Image.new("RGBA", (540, 110), (0, 0, 0, 0))
    dh = ImageDraw.Draw(h_img)
    fh = load_font("inter", 34, 800)
    hw = dh.textlength(handle, font=fh)
    hx = (540 - hw) / 2
    dh.text((hx, 8), handle, font=fh, fill=(*INK, 255))
    dh.line([(hx, 50), (hx + hw, 50)], fill=(*INK, 220), width=3)
    fs = load_font("inter", 20, 500)
    sub_c = _smart_truncate(sub, 44)
    sw = dh.textlength(sub_c, font=fs)
    dh.text(((540 - sw) / 2, 66), sub_c, font=fs, fill=(*MUTED, 255))

    return [
        (np.array(logo_img), W / 2, 410),
        (np.array(p1), W / 2, 565),
        (np.array(p2), W / 2, 655),
        (np.array(h_img), W / 2, 770),
    ]


def _render_cenit_subtitle(words: list[tuple[str, float, float]], t: float) -> np.ndarray | None:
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
        is_pill = is_cur and (len(clean) >= 7 or clean.isupper() or word_txt.endswith(("?", "!")))
        ww = d.textlength(word_txt, font=f)
        tokens.append((word_txt, ww, is_cur, is_pill))

    pill_pad = 14.0
    tot_w = sum(ww + (2 * pill_pad if is_pill else 0.0) for _, ww, _, is_pill in tokens)
    tot_w += sp_w * max(0, len(tokens) - 1)
    x = (700.0 - tot_w) / 2.0

    for word_txt, ww, is_cur, is_pill in tokens:
        if is_pill:
            d.rounded_rectangle(
                [x + 2, 10, x + ww + 2 * pill_pad - 2, 56],
                radius=10,
                fill=(*CARD_DARK, 245),
            )
            d.text((x + pill_pad, 14), word_txt, font=f, fill=(*WHITE, 255))
            x += ww + 2 * pill_pad + sp_w
        elif is_cur:
            d.text((x, 14), word_txt, font=f, fill=(*TERRACOTTA, 255))
            x += ww + sp_w
        else:
            d.text((x, 14), word_txt, font=f, fill=(*INK, 235))
            x += ww + sp_w
    return np.array(img)


def _guess_brand_slug(storyboard: VideoStoryboard, scene: SceneSpec) -> str:
    video_hay = f"{storyboard.topic} " + " ".join(f"{s.display} {s.kicker}" for s in storyboard.scenes)
    video_hay_low = video_hay.lower()
    explicit = str(scene.data.get("brand_logo") or "").strip().lower()
    if explicit and re.search(rf"\b{re.escape(explicit)}\b", video_hay_low):
        return explicit
    hay = f"{storyboard.topic} {scene.display} {scene.kicker}".lower()
    for candidate in (
        "github", "claude", "anthropic", "openai", "chatgpt", "google", "gemini",
        "docker", "python", "cloudflare", "vercel", "nvidia", "microsoft", "apple",
        "kubernetes", "rust", "react", "linux",
    ):
        if re.search(rf"\b{re.escape(candidate)}\b", hay):
            return candidate
    return ""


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


def build_concept_renderer(
    storyboard: VideoStoryboard,
    brand: dict[str, Any],
    timeline: list[dict[str, Any]],
    word_timings_by_scene: dict[str, list[tuple[str, float, float]]],
    work_dir: pathlib.Path,
) -> tuple[Callable[[float], np.ndarray], dict[str, list[tuple[float, str, float]]]]:
    """Build fast cached CENIT / Apple UI frame renderer with Lucide icons, Simple Icons logos & rich SFX."""
    backdrop = _make_backdrop()
    top_chrome = _render_top_chrome(brand.get("brand_name", "ACTU TECH"))
    media_dir = work_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)

    logo_cache: dict[str, pathlib.Path | None] = {}
    icon_cache: dict[tuple[str, str], pathlib.Path | None] = {}

    def get_icon(slug: str, color_hex: str) -> pathlib.Path | None:
        key = (slug, color_hex)
        if key not in icon_cache:
            safe_hex = color_hex.lstrip("#")
            icon_cache[key] = fetch_ui_icon(slug, media_dir / f"ico_{slug}_{safe_hex}.png", color_hex=color_hex)
        return icon_cache[key]

    for sc in storyboard.scenes:
        slug = _guess_brand_slug(storyboard, sc)
        if slug and slug not in logo_cache:
            logo_cache[slug] = fetch_brand_logo(slug, media_dir / f"logo_{slug}.png")

    scene_drawers: dict[str, Callable[[np.ndarray, float, float], None]] = {}
    scene_events: dict[str, list[tuple[float, str, float]]] = {}
    n_scenes = len(timeline)
    prev_ch_num = ""

    for idx, entry in enumerate(timeline):
        sc: SceneSpec = entry["scene"]
        sid = sc.id
        dur = float(entry["D"])
        words = word_timings_by_scene.get(sid, [])

        if sc.type == "outro":
            outro_items = _render_outro_sprites(brand)
            events = [(0.03, "ding", 0.56), (0.28, "ui_pop", 0.45), (0.62, "ui_click", 0.38)]

            def draw_outro(fr: np.ndarray, t: float, d_dur: float, items=outro_items) -> None:
                for i, (sp, cx, cy) in enumerate(items):
                    u = _ease_out_cubic((t - i * 0.14) / 0.35)
                    if u > 0.02:
                        _blit(fr, sp, cx, cy + (1.0 - u) * 18, scale=0.96 + 0.04 * u, alpha=u)

            scene_drawers[sid] = draw_outro
            scene_events[sid] = events
            continue

        ch_num, ch_label = _extract_chapter(sc, idx, n_scenes)
        chapter_changed = (idx == 0) or (ch_num != prev_ch_num)
        prev_ch_num = ch_num
        events: list[tuple[float, str, float]] = (
            [(0.01, "swoosh", 0.42)] if chapter_changed else [(0.01, "pop_soft", 0.24)]
        )
        chapter_sp = _render_chapter_pill(ch_num, ch_label)
        title_sp = _render_title_sprite(sc)
        slug = _guess_brand_slug(storyboard, sc)
        logo_path = logo_cache.get(slug) if slug else None

        elements: list[tuple[np.ndarray, float, float, float]] = []
        animated_frames: list[tuple[float, float, np.ndarray]] | None = None

        if sc.type == "hook":
            hook_ico_slug = _pick_icon_slug(str(sc.data.get("icon") or ""), storyboard.topic, sc.display)
            tile_sp = _make_logo_tile(
                logo_path,
                slug or sc.data.get("mascot_label") or "IA",
                icon_path=get_icon(hook_ico_slug, TERRACOTTA_HEX),
            )
            t_tile = _snap_to_word(0.08, words, 0.18)
            elements.append((tile_sp, W / 2, 415, t_tile))
            badge_txt = _smart_truncate(str(sc.data.get("badge_text") or "EN 60 SECONDES"), 24)
            bcard, px, py = _draw_soft_card(300, 56, radius=28, fill=WHITE, shadow_alpha=26, blur=10, pad=16)
            bd = ImageDraw.Draw(bcard)
            fb = load_font("inter", 21, 700)
            bd.text((px + (300 - bd.textlength(badge_txt, font=fb)) / 2, py + 14), badge_txt, font=fb, fill=(*TERRACOTTA, 255))
            t_badge = _snap_to_word(0.28, words)
            elements.append((np.array(bcard), W / 2, 558, t_badge))

            sub_card_txt = _smart_truncate(str(sc.data.get("hook_sub") or storyboard.topic), 64)
            ico_hook = get_icon(_pick_icon_slug(str(sc.data.get("icon") or ""), sub_card_txt, ""), BLUE_HEX)
            ctx_sp = _render_ui_row_card(sub_card_txt, "", ico_hook, BLUE_ACC, fallback_glyph="•")
            t_ctx = _snap_to_word(min(max(0.85, dur * 0.36), max(0.95, dur - 1.4)), words)
            elements.append((ctx_sp, W / 2, 710, t_ctx))
            events.extend([(t_tile, "ui_pop", 0.48), (t_badge, "ding", 0.44), (t_ctx, "ui_click", 0.40)])

        elif sc.type == "cards4":
            raw_items = sc.data.get("items") or []
            accents = [(TERRACOTTA, TERRACOTTA_HEX), (BLUE_ACC, BLUE_HEX), (SAGE_INK, SAGE_HEX), (MUTED, MUTED_HEX)]
            n_items = max(1, min(4, len(raw_items)))
            start_y = 430 if n_items <= 3 else 402
            step_y = 148 if n_items <= 3 else 134
            max_reveal_t = max(0.85, min(dur - 1.5, dur * 0.56))
            for i, it in enumerate(raw_items[:4]):
                if isinstance(it, dict):
                    t_txt = str(it.get("title") or it.get("label") or f"Point {i + 1}")
                    s_txt = str(it.get("subtitle") or it.get("sub") or "")
                    exp_ico = str(it.get("icon") or "")
                else:
                    t_txt, s_txt, exp_ico = str(it), "", ""
                acc_rgb, acc_hex = accents[i % len(accents)]
                ico_slug = _pick_icon_slug(exp_ico, t_txt, s_txt)
                ico_path = get_icon(ico_slug, acc_hex)
                row_sp = _render_ui_row_card(t_txt, s_txt, ico_path, acc_rgb, fallback_glyph=f"{i + 1}")
                base_t = 0.20 if n_items == 1 else (0.20 + i * (max_reveal_t - 0.20) / (n_items - 1))
                t_in = _snap_to_word(base_t, words)
                elements.append((row_sp, W / 2, start_y + i * step_y, t_in))
                events.append((t_in, "ui_pop" if i % 2 == 0 else "ui_click", 0.46))

        elif sc.type == "levels":
            raw_items = sc.data.get("items") or []
            accents = [(BLUE_ACC, BLUE_HEX), (SAGE_INK, SAGE_HEX), (TERRACOTTA, TERRACOTTA_HEX), (MUTED, MUTED_HEX)]
            n_items = max(1, min(4, len(raw_items)))
            start_y = 420 if n_items <= 3 else 396
            step_y = 146 if n_items <= 3 else 132
            max_reveal_t = max(0.85, min(dur - 1.5, dur * 0.56))
            for i, it in enumerate(raw_items[:4]):
                if isinstance(it, dict):
                    t_txt = str(it.get("title") or it.get("label") or f"Étape {i + 1}")
                    s_txt = str(it.get("subtitle") or it.get("sub") or "")
                    exp_ico = str(it.get("icon") or "")
                    frac = _safe_float(it.get("fraction"), 0.3 + i * 0.22) or (0.3 + i * 0.22)
                else:
                    t_txt, s_txt, exp_ico, frac = str(it), "", "", 0.35 + i * 0.2
                acc_rgb, acc_hex = accents[i % len(accents)]
                ico_slug = _pick_icon_slug(exp_ico, t_txt, s_txt)
                ico_path = get_icon(ico_slug, acc_hex)
                row_sp = _render_level_step_card(t_txt, s_txt, ico_path, acc_rgb, frac, fallback_glyph=f"{i + 1}")
                base_t = 0.20 if n_items == 1 else (0.20 + i * (max_reveal_t - 0.20) / (n_items - 1))
                t_in = _snap_to_word(base_t, words)
                elements.append((row_sp, W / 2, start_y + i * step_y, t_in))
                events.append((t_in, "ui_click" if i < n_items - 1 else "ding", 0.46))

            stamp_txt = str(sc.data.get("stamp_text") or "").strip()
            if stamp_txt and n_items <= 3:
                scard, sx, sy = _draw_soft_card(280, 50, radius=25, fill=SAGE_BG, shadow_alpha=20, blur=8, pad=14)
                sd = ImageDraw.Draw(scard)
                fs = load_font("inter", 19, 800)
                st_clean = _smart_truncate(stamp_txt.upper(), 22)
                sd.text((sx + (280 - sd.textlength(st_clean, font=fs)) / 2, sy + 12), st_clean, font=fs, fill=(*SAGE_INK, 255))
                t_st = _snap_to_word(min(dur - 1.0, max(max_reveal_t + 0.30, dur * 0.68)), words)
                elements.append((np.array(scard), W / 2, start_y + n_items * step_y + 12, t_st))
                events.append((t_st, "ui_pop", 0.42))

        elif sc.type == "checklist":
            rows = [str(r) for r in (sc.data.get("rows") or [])]
            query = _smart_truncate(str(sc.data.get("search_query") or sc.data.get("card_title") or storyboard.topic), 42)
            type_end = min(1.35, max(0.80, dur * 0.28))
            steps = min(8, max(3, len(query)))
            animated_frames = []
            for k in range(1, steps + 1):
                q_len = max(1, int(round(len(query) * k / steps)))
                t_k = 0.10 + (k - 1) * ((type_end - 0.10) / max(1, steps - 1))
                animated_frames.append((t_k, 420.0, _render_search_bar(query[:q_len], True)))
            events.extend([(0.12, "typing", 0.50), (type_end + 0.04, "ui_click", 0.46)])

            ico_check = get_icon("check", SAGE_HEX)
            n_rows = max(1, min(3, len(rows)))
            t0 = type_end + 0.18
            t1 = max(t0 + 0.3, min(dur - 1.2, dur * 0.66))
            for i, r in enumerate(rows[:3]):
                row_sp = _render_ui_row_card(r, "", ico_check, SAGE_INK, fallback_glyph="✓")
                base_t = t0 if n_rows == 1 else (t0 + i * (t1 - t0) / (n_rows - 1))
                t_in = _snap_to_word(base_t, words)
                elements.append((row_sp, W / 2, 545 + i * 138, t_in))
                events.append((t_in, "ui_pop", 0.48))

        elif sc.type in ("versus", "limitation"):
            good_lbl = str(sc.data.get("good_label") or "").strip()
            bad_lbl = str(sc.data.get("bad_label") or "").strip()
            if sc.type == "limitation" and (good_lbl or bad_lbl):
                badge_txt = _smart_truncate(str(sc.data.get("badge_text") or "ATTENTION"), 22).upper()
                bcard, bpx, bpy = _draw_soft_card(240, 48, radius=24, fill=WHITE, shadow_alpha=24, blur=10, pad=14)
                bd = ImageDraw.Draw(bcard)
                fb = load_font("inter", 19, 800)
                bd.text((bpx + (240 - bd.textlength(badge_txt, font=fb)) / 2, bpy + 12), badge_txt, font=fb, fill=(*TERRACOTTA, 255))
                elements.append((np.array(bcard), W / 2, 375, 0.12))

                ico_good = get_icon("check", SAGE_HEX)
                ico_bad = get_icon("shield", TERRACOTTA_HEX)
                if good_lbl:
                    g_sp = _render_compare_pill_card(True, good_lbl, str(sc.data.get("good_value") or "PROTÉGÉ"), ico_good)
                    t_g = _snap_to_word(0.24, words)
                    elements.append((g_sp, W / 2, 515, t_g))
                    events.append((t_g, "ui_pop", 0.48))
                if bad_lbl:
                    b_sp = _render_compare_pill_card(False, bad_lbl, str(sc.data.get("bad_value") or "RISQUE"), ico_bad)
                    t_bad = _snap_to_word(max(0.85, min(dur - 1.3, dur * 0.46)), words)
                    elements.append((b_sp, W / 2, 705, t_bad))
                    events.extend([(t_bad, "glitch", 0.34), (t_bad + 0.05, "ui_click", 0.44)])
            else:
                rows = [str(r) for r in (sc.data.get("rows") or []) if str(r).strip()]
                if not rows:
                    left_t = str(sc.data.get("left_title") or "").strip()
                    right_t = str(sc.data.get("right_title") or "").strip()
                    left = sc.data.get("left") or {}
                    right = sc.data.get("right") or {}
                    if left_t or right_t:
                        rows = [
                            f"{left_t} : {sc.data.get('left_value', '')}{sc.data.get('left_unit', '')}".strip(),
                            f"{right_t} : {sc.data.get('right_value', '')}{sc.data.get('right_unit', '')}".strip(),
                        ]
                        if sc.data.get("footer_text"):
                            rows.append(str(sc.data["footer_text"]))
                    elif left or right:
                        rows = [
                            f"{left.get('title', 'Avant')} : {', '.join(left.get('points', [])[:2])}",
                            f"{right.get('title', 'Après')} : {', '.join(right.get('points', [])[:2])}",
                        ]
                    elif sc.data.get("body"):
                        rows = [str(sc.data.get("body"))]
                    else:
                        rows = [sc.display]
                term_title = str(sc.data.get("card_title") or sc.data.get("title") or "terminal — actu-tech")
                term_sp = _render_terminal_card(term_title, rows, TERRACOTTA)
                t_term = _snap_to_word(0.16, words)
                t_mid = _snap_to_word(max(0.85, dur * 0.46), words)
                elements.append((term_sp, W / 2, 545, t_term))
                events.extend([(t_term, "typing", 0.48), (t_mid, "ui_pop", 0.44)])

        elif sc.type == "big_stat":
            val_s = f"{sc.data.get('stat_prefix', '')}{sc.data.get('stat_value', '100')}{sc.data.get('stat_suffix', '')}"
            lbl = str(sc.data.get("card_label") or sc.kicker or "CHIFFRE CLÉ")
            foot = str(sc.data.get("footer_text") or "")
            badge = str(sc.data.get("badge_text") or "")
            stat_sp = _render_stat_card(val_s, lbl, foot, badge)
            t_stat = _snap_to_word(0.16, words)
            t_mid = _snap_to_word(max(0.8, dur * 0.45), words)
            elements.append((stat_sp, W / 2, 560, t_stat))
            events.extend([(t_stat, "ding", 0.50), (t_mid, "ui_pop", 0.44)])

        elif sc.type == "ranking_bars":
            raw_rows = sc.data.get("rows") or sc.data.get("items") or []
            norm_items: list[dict[str, Any]] = []
            vals = [
                v
                for v in (_safe_float(it.get("value")) for it in raw_rows if isinstance(it, dict))
                if v is not None
            ]
            max_v = max(vals) if vals else 100.0
            for i_r, it in enumerate(raw_rows[:4]):
                if isinstance(it, dict):
                    lbl = str(it.get("label") or it.get("title") or f"Option {i_r + 1}").strip()
                    unit = str(it.get("unit") or "%").strip()
                    num_v = _safe_float(it.get("value"))
                    num_f = _safe_float(it.get("fraction"))
                    if num_v is not None:
                        denom = 100.0 if ("%" in unit and max_v <= 100.0) else max(max_v, 1.0)
                        frac = _clamp(num_v / denom, 0.10, 1.0)
                        v_txt = str(int(num_v)) if abs(num_v - round(num_v)) < 1e-6 else f"{num_v:.1f}"
                        sub = f"{v_txt} {unit}" if unit and not unit.startswith(" ") else f"{v_txt}{unit}"
                    else:
                        frac = _clamp(num_f if num_f is not None else 0.75, 0.10, 1.0)
                        sub = str(it.get("sub") or it.get("subtitle") or it.get("value") or "")
                    norm_items.append({"label": lbl, "sub": sub.strip(), "fraction": frac, "highlight": bool(it.get("highlight", i_r == 0))})
            if not norm_items:
                norm_items = [{"label": sc.kicker or "IMPACT", "sub": "80 %", "fraction": 0.8, "highlight": True}]
            badge_txt = str(sc.data.get("badge_text") or "").strip()
            steps_b = 10
            fill_end = min(dur - 1.1, max(1.4, dur * 0.58))
            animated_frames = []
            for k in range(1, steps_b + 1):
                p = k / steps_b
                tk = 0.14 + (k - 1) * ((fill_end - 0.14) / max(1, steps_b - 1))
                animated_frames.append((tk, 560.0, _render_bars_card(norm_items, progress=p, badge_text=badge_txt)))
            n_b = len(norm_items)
            for bi in range(n_b):
                bt = _snap_to_word(0.18 + bi * ((fill_end - 0.18) / max(1, n_b)), words)
                events.append((bt, "ui_pop" if bi == 0 else "ui_click", 0.46))

        else:  # callout or fallback
            callout_ico_slug = _pick_icon_slug(str(sc.data.get("icon") or ""), storyboard.topic, sc.display)
            tile_sp = _make_logo_tile(
                logo_path,
                slug or "TECH",
                icon_path=get_icon(callout_ico_slug, BLUE_HEX),
            )
            elements.append((tile_sp, W / 2, 415, 0.08))
            line1 = str(sc.data.get("line1") or "").strip()
            line2 = str(sc.data.get("line2") or "").strip()
            if line1 or line2:
                ico1 = get_icon("check", SAGE_HEX)
                ico2 = get_icon("rocket", TERRACOTTA_HEX)
                if line1:
                    c1 = _render_ui_row_card(line1, "", ico1, SAGE_INK, fallback_glyph="1")
                    t_c1 = _snap_to_word(0.24, words)
                    elements.append((c1, W / 2, 575, t_c1))
                    events.append((t_c1, "ui_pop", 0.48))
                if line2:
                    c2 = _render_ui_row_card(line2, "", ico2, TERRACOTTA, fallback_glyph="2")
                    t_c2 = _snap_to_word(max(0.85, min(dur - 1.2, dur * 0.46)), words)
                    elements.append((c2, W / 2, 725, t_c2))
                    events.append((t_c2, "ding", 0.48))
            else:
                body = _smart_truncate(str(sc.data.get("body") or sc.display), 96)
                ccard, px, py = _draw_soft_card(600, 178, radius=24, fill=WHITE, shadow_alpha=32, blur=14, pad=22)
                cd = ImageDraw.Draw(ccard)
                fc = load_font("inter", 25, 700)
                lines = _wrap_text(cd, body, fc, 536)[:3]
                ly = py + max(24, (178 - len(lines) * 34) // 2)
                for ln in lines:
                    lw = cd.textlength(ln, font=fc)
                    cd.text((px + (600 - lw) / 2, ly), ln, font=fc, fill=(*INK, 255))
                    ly += 34
                t_b = _snap_to_word(0.22, words)
                elements.append((np.array(ccard), W / 2, 650, t_b))
                events.extend([(t_b, "ui_pop", 0.48), (_snap_to_word(max(0.85, dur * 0.48), words), "ding", 0.44)])

        def draw_scene(
            fr: np.ndarray,
            t: float,
            d_dur: float,
            ch_sp=chapter_sp,
            ti_sp=title_sp,
            elems=elements,
            aframes=animated_frames,
        ) -> None:
            _blit(fr, ch_sp, W / 2, 134, alpha=1.0)
            tu = _ease_out_cubic(t / 0.25)
            _blit(fr, ti_sp, W / 2, 248 + (1.0 - tu) * 14, alpha=tu)
            if aframes:
                active_y = aframes[0][1]
                active_sp = aframes[0][2]
                for tk, ay, sp_img in aframes:
                    if t >= tk:
                        active_y = ay
                        active_sp = sp_img
                su = _ease_out_cubic((t - 0.08) / 0.22)
                if su > 0.02:
                    _blit(fr, active_sp, W / 2, active_y, scale=0.95 + 0.05 * su, alpha=su)
            for sp, cx, cy, t_in in elems:
                if t < t_in:
                    continue
                u = _ease_out_back((t - t_in) / 0.28, k=1.2)
                al = _clamp((t - t_in) / 0.16)
                _blit(fr, sp, cx, cy + (1.0 - _ease_out_cubic((t - t_in) / 0.26)) * 22, scale=0.93 + 0.07 * u, alpha=al)

        scene_drawers[sid] = draw_scene
        scene_events[sid] = events

    def frame_at(gt: float) -> np.ndarray:
        sc_entry = timeline[-1]
        for cand in timeline:
            if cand["start"] <= gt < cand["start"] + cand["D"]:
                sc_entry = cand
                break
        sid = sc_entry["id"]
        t = gt - sc_entry["start"]
        fr = backdrop.copy()
        if sc_entry["scene"].type != "outro":
            _blit(fr, top_chrome, W / 2, 48, alpha=1.0)
        scene_drawers[sid](fr, t, sc_entry["D"])
        sub_sp = _render_cenit_subtitle(word_timings_by_scene.get(sid, []), t)
        if sub_sp is not None:
            _blit(fr, sub_sp, W / 2, 1035, alpha=1.0)
        return fr

    return frame_at, scene_events
