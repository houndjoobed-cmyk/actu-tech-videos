"""Media asset loaders: variable fonts, official tech logos, Wikimedia photos, and Workers AI FLUX."""

from __future__ import annotations

import io
import os
import pathlib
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


def fetch_brand_logo(slug: str, out_path: pathlib.Path) -> pathlib.Path | None:
    """Download and cache an official tech organization logo PNG."""
    clean = str(slug or "").strip().lower().lstrip("@")
    if not clean:
        return None
    if out_path.is_file() and out_path.stat().st_size > 512:
        return out_path

    org = _ORG_MAP.get(clean)
    if not org:
        return None

    urls = [f"https://github.com/{org}.png?size=256"]
    for url in urls:
        try:
            resp = requests.get(
                url,
                headers={"User-Agent": "ActuTechVideoBot/1.0"},
                timeout=12,
            )
            if resp.ok and len(resp.content) > 512:
                img = Image.open(io.BytesIO(resp.content)).convert("RGBA")
                out_path.parent.mkdir(parents=True, exist_ok=True)
                img.save(out_path, format="PNG")
                return out_path
        except Exception:
            continue
    return None
