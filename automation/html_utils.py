"""Shared utilities for HTML/GSAP renderers, media preparation, screenshots, and URL downloads."""

from __future__ import annotations

import os
import pathlib
import re
import shutil
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

import numpy as np
import requests
from PIL import Image, ImageDraw

from automation.media_assets import (
    fetch_ai_illustration,
    fetch_pexels_photo,
    fetch_wikimedia_photo,
)
from automation.schema import SceneSpec, VideoStoryboard

TERRACOTTA_HEX = "#C86D51"
SAGE_HEX = "#2E6B44"
BLUE_HEX = "#446CB3"
MUTED_HEX = "#736C62"

WINDOWS_CHROME_PATH = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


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


def _smart_truncate(text: str, max_chars: int) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(s) <= max_chars:
        return s
    cut = s[: max_chars - 1].rsplit(" ", 1)[0].rstrip(",;:-")
    if len(cut) < max_chars // 2:
        cut = s[: max_chars - 1].rstrip()
    return f"{cut}…"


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


def _prepare_news_media(storyboard: VideoStoryboard, work_dir: pathlib.Path) -> dict[str, np.ndarray]:
    """Load user media first (if supplied) then AI/Pexels/Wikimedia photos for each visual scene."""
    media_dir = work_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    ctx = storyboard.context_assets or {}
    loaded: dict[str, np.ndarray] = {}
    budget = 8

    screenshots = [
        item.get("path") for item in (ctx.get("user_screenshots") or [])
        if isinstance(item, dict) and item.get("path")
    ]
    if not screenshots:
        user_media = str(ctx.get("user_media_path") or "").strip()
        if user_media:
            screenshots = [user_media]

    # Map explicit screenshot_index or assign first uploaded screenshot to s01
    for sc in storyboard.scenes:
        if sc.type == "outro":
            continue
        idx_val = sc.data.get("screenshot_index") if isinstance(sc.data, dict) else None
        chosen = ""
        if idx_val is not None and screenshots:
            try:
                i = int(idx_val)
                if 1 <= i <= len(screenshots):
                    chosen = str(screenshots[i - 1])
            except (TypeError, ValueError):
                pass
        if not chosen and sc.id == "s01" and screenshots:
            chosen = str(screenshots[0])
        if chosen:
            up = pathlib.Path(chosen)
            if up.is_file():
                try:
                    loaded[sc.id] = np.array(Image.open(up).convert("RGB"))
                except Exception:
                    pass

    for sc in storyboard.scenes:
        if sc.type == "outro" or sc.id in loaded:
            continue
        prompt = str(sc.data.get("image_prompt") or "").strip()
        needs_img = bool(prompt) or sc.type in (
            "hook", "callout", "cards4", "big_stat", "levels", "versus", "ranking_bars", "chapters"
        )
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

    pool = list(loaded.values())
    if pool:
        p_idx = 0
        for sc in storyboard.scenes:
            if sc.type != "outro" and sc.id not in loaded and sc.type in (
                "hook", "callout", "cards4", "big_stat", "levels", "versus", "ranking_bars", "chapters"
            ):
                loaded[sc.id] = pool[p_idx % len(pool)]
                p_idx += 1
    return loaded


def resolve_chrome_launch_kwargs() -> dict[str, Any]:
    """Return Playwright launch kwargs usable both in Linux CircleCI containers and Windows Chrome."""
    kwargs: dict[str, Any] = {
        "headless": True,
        "args": [
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu-sandbox",
            "--allow-file-access-from-files",
            "--autoplay-policy=no-user-gesture-required",
        ],
    }
    if os.name == "nt":
        win_chrome = pathlib.Path(WINDOWS_CHROME_PATH)
        pw_env = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "").strip()
        pw_root = pathlib.Path(pw_env) if pw_env else (pathlib.Path.home() / "AppData" / "Local" / "ms-playwright")
        has_pw_shell = pw_root.exists() and (any(pw_root.glob("chromium_headless_shell-*")) or any(pw_root.glob("chromium-*")))
        if not has_pw_shell and win_chrome.is_file():
            kwargs["executable_path"] = str(win_chrome)
    return kwargs


def capture_webpage_screenshot(
    url: str,
    out_path: pathlib.Path,
    width: int = 1272,
    height: int = 700,
) -> pathlib.Path | None:
    """Capture a crisp screenshot of a real URL (GitHub repo or tool homepage) via headless Chromium."""
    clean_url = str(url or "").strip()
    if not clean_url:
        return None
    if not re.match(r"^https?://", clean_url, re.IGNORECASE):
        if re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", clean_url):
            clean_url = f"https://github.com/{clean_url}"
        else:
            clean_url = f"https://{clean_url}"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    is_github = "github.com/" in clean_url.lower()
    vp_w, vp_h = (1100, 640) if is_github else (width, height)

    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(**resolve_chrome_launch_kwargs())
            try:
                ctx = browser.new_context(
                    viewport={"width": vp_w, "height": vp_h},
                    device_scale_factor=2 if is_github else 1,
                )
                page = ctx.new_page()
                page.goto(clean_url, wait_until="domcontentloaded", timeout=15000)
                page.wait_for_timeout(1200)
                if is_github:
                    raw_path = out_path.with_suffix(".raw.png")
                    page.screenshot(path=str(raw_path), full_page=False)
                    src = Image.open(raw_path).convert("RGB")
                    sw, sh = src.size
                    canvas = Image.new("RGB", (width, height), (255, 255, 255))
                    # Extract header + sidebar cleanly when GitHub layout matches retina 2200x1280
                    if sw >= 2000 and sh >= 1200:
                        hdr_left = src.crop((35, 224, 490, 315))
                        hdr_right = src.crop((1695, 224, 2165, 315))
                        canvas.paste(hdr_left, (32, 40))
                        canvas.paste(hdr_right, (width - 470 - 28, 40))
                        draw = ImageDraw.Draw(canvas)
                        draw.line([(0, 162), (width, 162)], fill=(216, 222, 228), width=2)
                        about = src.crop((1565, 365, 2165, 794))
                        canvas.paste(about, (36, 198))
                        stats = src.crop((1565, 794, 2100, 1265))
                        canvas.paste(stats, (715, 198))
                        draw.line([(668, 196), (668, 672)], fill=(234, 238, 242), width=2)
                    else:
                        canvas = src.resize((width, height), Image.Resampling.LANCZOS)
                    canvas.save(out_path, format="PNG")
                    raw_path.unlink(missing_ok=True)
                else:
                    page.screenshot(path=str(out_path), full_page=False)
                return out_path if out_path.is_file() else None
            finally:
                browser.close()
    except Exception as exc:
        print(f"[media] Webpage screenshot skipped ({clean_url}): {exc}", flush=True)
        return None


def _normalize_download_url(raw_url: str) -> str:
    url = str(raw_url or "").strip()
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if "drive.google.com" in host:
        m = re.search(r"/file/d/([a-zA-Z0-9_-]+)", parsed.path)
        if m:
            return f"https://drive.google.com/uc?export=download&confirm=t&id={m.group(1)}"
        qs = parse_qs(parsed.query)
        if "id" in qs and qs["id"]:
            return f"https://drive.google.com/uc?export=download&confirm=t&id={qs['id'][0]}"
    if "dropbox.com" in host:
        if "dl=0" in url:
            return url.replace("dl=0", "dl=1")
        if "dl=1" not in url:
            sep = "&" if "?" in url else "?"
            return f"{url}{sep}dl=1"
    return url


def download_url_file(url: str, dest_path: pathlib.Path, max_mb: int = 250) -> pathlib.Path:
    """Stream-download an external video or media URL (Drive/Dropbox/direct) with size cap."""
    target_url = _normalize_download_url(url)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    max_bytes = int(max_mb) * 1024 * 1024
    total = 0

    with requests.get(
        target_url,
        headers={"User-Agent": "ActuTechVideoBot/1.0"},
        stream=True,
        timeout=(15, 180),
        allow_redirects=True,
    ) as resp:
        resp.raise_for_status()
        ctype = str(resp.headers.get("Content-Type") or "").lower()
        if "text/html" in ctype and "drive.google.com" in target_url:
            html_body = resp.text
            confirm_m = re.search(r'href="(/uc\?export=download[^"]+)"', html_body) or re.search(
                r'name="confirm"\s+value="([^"]+)"', html_body
            )
            if confirm_m:
                token = confirm_m.group(1).replace("&amp;", "&")
                next_url = f"https://drive.google.com{token}" if token.startswith("/") else f"{target_url}&confirm={token}"
                return download_url_file(next_url, dest_path, max_mb=max_mb)
            raise RuntimeError("Le lien Google Drive demande une connexion ou n'est pas partagé publiquement.")

        with open(dest_path, "wb") as fh:
            for chunk in resp.iter_content(chunk_size=131072):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    raise RuntimeError(f"Fichier externe trop lourd (> {max_mb} Mo).")
                fh.write(chunk)

    if total < 2048:
        raise RuntimeError("Fichier téléchargé vide ou invalide.")
    return dest_path
