"""Deterministic frame-by-frame HTML5/GSAP headless Chromium renderer via Playwright."""

from __future__ import annotations

import base64
import io
import math
import pathlib
import subprocess
import time
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont


def _decode_jpeg_rgb(jpg_bytes: bytes) -> np.ndarray:
    arr = np.frombuffer(jpg_bytes, dtype=np.uint8)
    bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if bgr is None:
        return np.array(Image.open(io.BytesIO(jpg_bytes)).convert("RGB"))
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)


def render_html_to_mp4(
    html_path: pathlib.Path,
    timeline: list[dict[str, Any]],
    total_dur: float,
    fps: int,
    silent_mp4: pathlib.Path,
    preview_sheet_path: pathlib.Path,
    qa_sheet_path: pathlib.Path,
    ffmpeg_bin: str,
    t_start: float,
) -> None:
    """Seek GSAP timeline frame-by-frame in headless Chromium and pipe JPEG frames to FFmpeg."""
    from playwright.sync_api import sync_playwright

    n_frames = max(1, int(round(total_dur * fps)))
    file_url = html_path.resolve().as_uri()
    print(f"[render-html] Lancement Chromium pour {n_frames} frames ({total_dur:.1f}s)…", flush=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu-sandbox",
                "--allow-file-access-from-files",
                "--autoplay-policy=no-user-gesture-required",
            ],
        )
        try:
            context = browser.new_context(
                viewport={"width": 720, "height": 1280},
                device_scale_factor=1,
            )
            page = context.new_page()
            page.goto(file_url, wait_until="load", timeout=45000)
            page.evaluate(
                """async () => {
                    const waitAssets = (async () => {
                        if (document.fonts && document.fonts.ready) {
                            await document.fonts.ready;
                        }
                        const imgs = Array.from(document.querySelectorAll('img'));
                        await Promise.all(imgs.map(im => {
                            if (im.complete) return Promise.resolve();
                            return new Promise(res => {
                                im.addEventListener('load', res, { once: true });
                                im.addEventListener('error', res, { once: true });
                            });
                        }));
                    })();
                    await Promise.race([
                        waitAssets,
                        new Promise(res => setTimeout(res, 5000)),
                    ]);
                }"""
            )
            has_seek = page.evaluate("() => typeof window.__seek === 'function'")
            if not has_seek:
                raise RuntimeError("window.__seek introuvable dans la composition HTML.")

            cdp = context.new_cdp_session(page)

            # 1. Build full-coverage qa_sheet.jpg + 4-panel preview_sheet.png directly from Chromium
            font_badge = ImageFont.load_default()
            tiles: list[np.ndarray] = []
            for sc in timeline:
                gt = float(sc["start"]) + min(float(sc["D"]) - 0.35, max(0.8, float(sc["D"]) * 0.72))
                page.evaluate("t => window.__seek(t)", gt)
                shot = cdp.send(
                    "Page.captureScreenshot",
                    {"format": "jpeg", "quality": 88, "fromSurface": True},
                )
                rgb = _decode_jpeg_rgb(base64.b64decode(shot["data"]))
                tile_np = cv2.resize(rgb, (360, 640), interpolation=cv2.INTER_AREA)
                pil_t = Image.fromarray(tile_np)
                draw = ImageDraw.Draw(pil_t)
                badge = f"{sc['id']} • {sc['scene'].type}"
                draw.rectangle([8, 8, 172, 30], fill=(18, 18, 18))
                draw.text((14, 13), badge[:22], font=font_badge, fill=(255, 240, 210))
                tiles.append(np.array(pil_t))

            if tiles:
                cols = 4
                rows = max(1, math.ceil(len(tiles) / cols))
                grid = np.full((rows * 640, cols * 360, 3), 24, dtype=np.uint8)
                for idx_t, tile_np in enumerate(tiles):
                    r = idx_t // cols
                    c = idx_t % cols
                    grid[r * 640 : (r + 1) * 640, c * 360 : (c + 1) * 360] = tile_np
                cv2.imwrite(str(qa_sheet_path), grid[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, 88])

                p_indices = sorted({0, min(2, len(tiles) - 1), min(len(tiles) // 2, len(tiles) - 1), len(tiles) - 1})
                prev_imgs = [tiles[i] for i in p_indices]
                cv2.imwrite(str(preview_sheet_path), np.hstack(prev_imgs)[:, :, ::-1])

            # 2. Stream deterministic frames to FFmpeg
            print(f"[render-html] {len(tiles)} vignettes QA capturées ({round(time.time() - t_start, 1)}s), encodage vidéo…", flush=True)
            proc = subprocess.Popen(
                [
                    ffmpeg_bin,
                    "-y",
                    "-v",
                    "error",
                    "-f",
                    "image2pipe",
                    "-vcodec",
                    "mjpeg",
                    "-r",
                    str(fps),
                    "-i",
                    "-",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "19",
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                    str(silent_mp4),
                ],
                stdin=subprocess.PIPE,
            )
            assert proc.stdin is not None
            try:
                for k in range(n_frames):
                    page.evaluate("t => window.__seek(t)", k / fps)
                    shot = cdp.send(
                        "Page.captureScreenshot",
                        {"format": "jpeg", "quality": 90, "fromSurface": True},
                    )
                    proc.stdin.write(base64.b64decode(shot["data"]))
                    if k % 90 == 0:
                        print(f"[render-html] frame {k}/{n_frames} ({round(time.time() - t_start, 1)}s)", flush=True)
            finally:
                try:
                    proc.stdin.close()
                except Exception:
                    pass

            rc = proc.wait()
            if rc != 0:
                raise RuntimeError(f"ffmpeg html encode failed with code {rc}")
        finally:
            browser.close()
