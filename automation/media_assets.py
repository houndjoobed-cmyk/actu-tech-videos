"""Media asset loaders: variable fonts, Simple Icons, Lucide UI icons, Wikimedia, Pexels, and Workers AI FLUX."""

from __future__ import annotations

import io
import os
import pathlib
import re
from typing import Any

import requests
from PIL import Image, ImageFont

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
FONTS_DIR = REPO_ROOT / "fonts"

_FONT_FILES: dict[str, list[str]] = {
    "inter": ["Inter[opsz,wght].ttf", "Montserrat[wght].ttf"],
    "oswald": ["Oswald[wght].ttf", "Montserrat[wght].ttf"],
    "playfair_italic": ["PlayfairDisplay-Italic[wght].ttf", "Montserrat[wght].ttf"],
    "montserrat": ["Montserrat[wght].ttf", "Inter[opsz,wght].ttf"],
}

_FONT_CACHE: dict[tuple[str, int, int], ImageFont.FreeTypeFont] = {}

_SIMPLE_ICON_MAP: dict[str, str] = {
    "github": "github",
    "claude": "anthropic",
    "anthropic": "anthropic",
    "openai": "openai",
    "chatgpt": "openai",
    "google": "google",
    "gemini": "googlegemini",
    "docker": "docker",
    "python": "python",
    "cloudflare": "cloudflare",
    "vercel": "vercel",
    "nextjs": "nextdotjs",
    "meta": "meta",
    "facebook": "facebook",
    "instagram": "instagram",
    "nvidia": "nvidia",
    "apple": "apple",
    "rust": "rust",
    "kubernetes": "kubernetes",
    "k8s": "kubernetes",
    "react": "react",
    "typescript": "typescript",
    "aws": "amazonwebservices",
    "telegram": "telegram",
    "linux": "linux",
    "kali": "kalilinux",
    "node": "nodedotjs",
    "nodejs": "nodedotjs",
    "youtube": "youtube",
    "tiktok": "tiktok",
    "huggingface": "huggingface",
    "mistral": "mistralai",
    "cursor": "cursor",
    "stripe": "stripe",
    "supabase": "supabase",
    "vscode": "visualstudiocode",
}

_ORG_MAP: dict[str, str] = {
    "github": "github",
    "claude": "anthropics",
    "anthropic": "anthropics",
    "openai": "openai",
    "chatgpt": "openai",
    "google": "google",
    "gemini": "google-gemini",
    "docker": "docker",
    "python": "python",
    "cloudflare": "cloudflare",
    "vercel": "vercel",
    "nextjs": "vercel",
    "meta": "facebook",
    "facebook": "facebook",
    "instagram": "instagram",
    "microsoft": "microsoft",
    "nvidia": "NVIDIA",
    "apple": "apple",
    "rust": "rust-lang",
    "kubernetes": "kubernetes",
    "k8s": "kubernetes",
    "react": "reactjs",
    "typescript": "microsoft",
    "aws": "aws",
    "telegram": "telegramdesktop",
    "linux": "torvalds",
    "node": "nodejs",
    "nodejs": "nodejs",
    "youtube": "youtube",
    "tiktok": "tiktok",
    "huggingface": "huggingface",
    "mistral": "mistralai",
    "cursor": "getcursor",
    "stripe": "stripe",
    "supabase": "supabase",
}

_LUCIDE_ICON_MAP: dict[str, str] = {
    "code": "code-2",
    "api": "webhook",
    "ai": "sparkles",
    "chart": "trending-up",
    "shield": "shield-alert",
    "lock": "lock",
    "cloud": "cloud",
    "server": "server",
    "database": "database",
    "db": "database",
    "terminal": "terminal",
    "git": "git-branch",
    "pr": "git-pull-request",
    "docker": "box",
    "container": "box",
    "rocket": "rocket",
    "star": "star",
    "phone": "smartphone",
    "bug": "bug",
    "warn": "alert-triangle",
    "alert": "alert-triangle",
    "check": "check-circle-2",
    "search": "search",
    "zap": "zap",
    "speed": "zap",
    "globe": "globe",
    "network": "globe",
    "layers": "layers",
    "key": "key-round",
    "cpu": "cpu",
    "workflow": "workflow",
    "users": "users",
    "team": "users",
    "clock": "clock",
    "file": "file-code-2",
    "flask": "flask-conical",
}


def _resolve_font_path(family: str) -> pathlib.Path:
    candidates = _FONT_FILES.get(family, _FONT_FILES["montserrat"])
    for fname in candidates:
        p = FONTS_DIR / fname
        if p.is_file():
            return p
    if FONTS_DIR.is_dir():
        for p in sorted(FONTS_DIR.glob("*.ttf")):
            return p
    fallback = pathlib.Path(r"C:\Users\HOUNDJO\Downloads\video-tiktok\fonts\Montserrat[wght].ttf")
    if fallback.is_file():
        return fallback
    raise FileNotFoundError(f"Aucune police trouvée dans {FONTS_DIR}")


def load_font(family: str, size: int, weight: int = 700) -> ImageFont.FreeTypeFont:
    """Load and cache a variable TrueType font safely across 1-axis and 2-axis fonts."""
    key = (family, int(size), int(weight))
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]

    path = _resolve_font_path(family)
    f = ImageFont.truetype(str(path), max(8, int(round(size))))
    try:
        axes = f.get_variation_axes()
        if axes:
            vals: list[float] = []
            for ax in axes:
                name = str(ax.get("name", b"")).lower()
                lo = float(ax.get("minimum", 100))
                hi = float(ax.get("maximum", 900))
                if "opsz" in name or "optical" in name:
                    vals.append(min(max(float(size), lo), hi))
                elif "wght" in name or "weight" in name:
                    vals.append(min(max(float(weight), lo), hi))
                else:
                    vals.append(float(ax.get("default", lo)))
            f.set_variation_by_axes(vals)
    except Exception:
        pass

    _FONT_CACHE[key] = f
    return f


def _svg_to_png_bytes(svg_bytes: bytes, size: int) -> bytes | None:
    """Rasterize an SVG string to crisp RGBA PNG bytes via resvg_py."""
    try:
        import resvg_py

        svg_str = svg_bytes.decode("utf-8", errors="replace")
        png = resvg_py.svg_to_bytes(svg_string=svg_str, width=size, height=size)
        return bytes(png)
    except Exception:
        return None


def fetch_ai_illustration(prompt: str, out_path: pathlib.Path) -> pathlib.Path | None:
    """Generate an editorial illustration via Cloudflare Workers AI (FLUX.1-schnell)."""
    if out_path.is_file() and out_path.stat().st_size > 4096:
        return out_path

    url = os.environ.get(
        "IMAGE_API_URL",
        "https://actu-tech-telegram-webhook.houndjoobed.workers.dev/ai/image",
    ).strip()
    secret = (
        os.environ.get("IMAGE_API_SECRET", "").strip()
        or os.environ.get("TELEGRAM_WEBHOOK_SECRET", "").strip()
    )
    if not url or not secret or not prompt.strip():
        return None

    try:
        resp = requests.post(
            url,
            headers={
                "Authorization": f"Bearer {secret}",
                "Content-Type": "application/json",
                "User-Agent": "actu-tech-video-renderer",
            },
            json={"prompt": prompt.strip()[:550], "steps": 4},
            timeout=45,
        )
        if not resp.ok or len(resp.content) < 4096:
            print(f"[media] AI image failed ({resp.status_code})", flush=True)
            return None
        img = Image.open(io.BytesIO(resp.content)).convert("RGB")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(out_path, format="JPEG", quality=92)
        return out_path
    except Exception as exc:
        print(f"[media] AI image error: {exc}", flush=True)
        return None


def fetch_pexels_photo(query: str, out_path: pathlib.Path) -> pathlib.Path | None:
    """Fetch a high-resolution portrait editorial photo from Pexels if PEXELS_API_KEY is set."""
    if out_path.is_file() and out_path.stat().st_size > 4096:
        return out_path
    api_key = os.environ.get("PEXELS_API_KEY", "").strip()
    if not api_key or not query.strip():
        return None

    try:
        resp = requests.get(
            "https://api.pexels.com/v1/search",
            params={"query": query.strip()[:100], "orientation": "portrait", "per_page": "3"},
            headers={"Authorization": api_key, "User-Agent": "ActuTechVideoBot/1.0"},
            timeout=15,
        )
        if not resp.ok:
            return None
        for photo in resp.json().get("photos") or []:
            src = photo.get("src") or {}
            img_url = src.get("large") or src.get("medium")
            if not img_url:
                continue
            dl = requests.get(img_url, headers={"User-Agent": "ActuTechVideoBot/1.0"}, timeout=20)
            if dl.ok and len(dl.content) > 8192:
                img = Image.open(io.BytesIO(dl.content)).convert("RGB")
                out_path.parent.mkdir(parents=True, exist_ok=True)
                img.save(out_path, format="JPEG", quality=90)
                return out_path
    except Exception as exc:
        print(f"[media] Pexels lookup error: {exc}", flush=True)
    return None


def fetch_wikimedia_photo(query: str, out_path: pathlib.Path) -> pathlib.Path | None:
    """Fetch a freely usable photo thumbnail from Wikimedia Commons."""
    if out_path.is_file() and out_path.stat().st_size > 4096:
        return out_path
    if not query.strip():
        return None

    try:
        resp = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": query.strip()[:120],
                "gsrnamespace": "6",
                "gsrlimit": "6",
                "prop": "imageinfo",
                "iiprop": "url|mime",
                "iiurlwidth": "960",
                "format": "json",
            },
            headers={"User-Agent": "ActuTechVideoBot/1.0 (https://github.com/houndjoobed-cmyk/actu-tech-videos)"},
            timeout=15,
        )
        if not resp.ok:
            return None
        pages = (resp.json().get("query") or {}).get("pages") or {}
        for page in pages.values():
            infos = page.get("imageinfo") or []
            if not infos:
                continue
            info = infos[0]
            mime = str(info.get("mime", "")).lower()
            if mime not in ("image/jpeg", "image/png"):
                continue
            img_url = info.get("thumburl") or info.get("url")
            if not img_url:
                continue
            dl = requests.get(
                img_url,
                headers={"User-Agent": "ActuTechVideoBot/1.0"},
                timeout=20,
            )
            if dl.ok and len(dl.content) > 8192:
                img = Image.open(io.BytesIO(dl.content)).convert("RGB")
                out_path.parent.mkdir(parents=True, exist_ok=True)
                img.save(out_path, format="JPEG", quality=90)
                return out_path
    except Exception as exc:
        print(f"[media] Wikimedia lookup error: {exc}", flush=True)
    return None


def fetch_brand_logo(slug: str, out_path: pathlib.Path, size: int = 192) -> pathlib.Path | None:
    """Download and cache an official tech brand logo PNG (Simple Icons SVG -> GitHub avatar fallback)."""
    clean = str(slug or "").strip().lower().lstrip("@")
    if not clean:
        return None
    if out_path.is_file() and out_path.stat().st_size > 512:
        return out_path

    simple_slug = _SIMPLE_ICON_MAP.get(clean, clean if re.match(r"^[a-z0-9-]+$", clean) else "")
    if simple_slug:
        try:
            resp = requests.get(
                f"https://cdn.simpleicons.org/{simple_slug}",
                headers={"User-Agent": "ActuTechVideoBot/1.0"},
                timeout=10,
            )
            if resp.ok and b"<svg" in resp.content[:300].lower():
                png_bytes = _svg_to_png_bytes(resp.content, size)
                if png_bytes:
                    img = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    img.save(out_path, format="PNG")
                    return out_path
        except Exception:
            pass

    org = _ORG_MAP.get(clean)
    if not org:
        return None
    try:
        resp = requests.get(
            f"https://github.com/{org}.png?size=256",
            headers={"User-Agent": "ActuTechVideoBot/1.0"},
            timeout=12,
        )
        if resp.ok and len(resp.content) > 512:
            img = Image.open(io.BytesIO(resp.content)).convert("RGBA")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            img.save(out_path, format="PNG")
            return out_path
    except Exception:
        pass
    return None


def fetch_ui_icon(
    icon_name: str,
    out_path: pathlib.Path,
    color_hex: str = "#C86D51",
    size: int = 96,
) -> pathlib.Path | None:
    """Fetch and rasterize a crisp Lucide UI SVG icon recolored to color_hex."""
    if out_path.is_file() and out_path.stat().st_size > 256:
        return out_path
    clean = str(icon_name or "").strip().lower()
    if not clean:
        return None
    lucide_name = _LUCIDE_ICON_MAP.get(clean, clean)
    if not re.match(r"^[a-z0-9-]+$", lucide_name):
        lucide_name = "sparkles"

    try:
        resp = requests.get(
            f"https://unpkg.com/lucide-static/icons/{lucide_name}.svg",
            headers={"User-Agent": "ActuTechVideoBot/1.0"},
            timeout=10,
        )
        if not resp.ok or b"<svg" not in resp.content[:300].lower():
            return None
        svg_text = resp.content.decode("utf-8", errors="replace")
        svg_text = svg_text.replace('stroke="currentColor"', f'stroke="{color_hex}"')
        svg_text = svg_text.replace('stroke-width="2"', 'stroke-width="2.2"')
        png_bytes = _svg_to_png_bytes(svg_text.encode("utf-8"), size)
        if not png_bytes:
            return None
        img = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(out_path, format="PNG")
        return out_path
    except Exception:
        return None
