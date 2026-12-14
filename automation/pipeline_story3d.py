"""End-to-end renderer for 'story3d' (Zack D Films 3D Cutaway + Whip Blur Transitions) videos."""

from __future__ import annotations

import json
import math
import os
import pathlib
import subprocess
import time
from typing import Any, Callable

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from automation.media_assets import (
    fetch_ai_illustration,
    fetch_pexels_photo,
    fetch_wikimedia_photo,
)
from automation.schema import VideoStoryboard

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
W, H, FPS = 720, 1280, 30


def _motion_blur_kernel(dx: float, dy: float, steps: int = 11) -> np.ndarray:
    k_size = max(3, int(round(max(abs(dx), abs(dy)) * 0.4)) | 1)
    k_size = min(31, k_size)
    k = np.zeros((k_size, k_size), dtype=np.float32)
    cx, cy = k_size // 2, k_size // 2
    for i in range(steps):
        u = (i / max(1, steps - 1)) - 0.5
        px = int(round(cx + u * dx * (k_size - 2) / max(abs(dx), abs(dy), 1.0)))
        py = int(round(cy + u * dy * (k_size - 2) / max(abs(dx), abs(dy), 1.0)))
        if 0 <= px < k_size and 0 <= py < k_size:
            k[py, px] += 1.0
    s = float(k.sum())
    return k / s if s > 0 else np.ones((1, 1), dtype=np.float32)


def _load_caption_font(size: int = 44) -> ImageFont.FreeTypeFont:
    for fname in ("Inter[opsz,wght].ttf", "Montserrat[wght].ttf"):
        fp = REPO_ROOT / "fonts" / fname
        if fp.is_file():
            f = ImageFont.truetype(str(fp), size)
            try:
                axes = f.get_variation_axes()
                if axes:
                    vals = [
                        float(size if "opsz" in str(a.get("name", "")).lower() else (900 if "wght" in str(a.get("name", "")).lower() else a.get("default", 400)))
                        for a in axes
                    ]
                    f.set_variation_by_axes(vals)
            except Exception:
                pass
            return f
    return ImageFont.load_default()


def _fallback_3d_plate(idx: int, prompt: str) -> np.ndarray:
    """Procedural warm Pixar-esque studio gradient plate when offline."""
    y = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None, None]
    x = np.linspace(0.0, 1.0, W, dtype=np.float32)[None, :, None]
    pal = [
        ((38, 62, 110), (18, 28, 52)),
        ((42, 88, 92), (16, 36, 44)),
        ((96, 56, 44), (34, 20, 22)),
        ((58, 48, 96), (22, 18, 42)),
    ][idx % 4]
    c0 = np.array(pal[0], dtype=np.float32)
    c1 = np.array(pal[1], dtype=np.float32)
    grad = c0 * (1.0 - y * 0.85) + c1 * (y * 0.85)
    glow = np.exp(-(((x - 0.5) ** 2 + (y - 0.42) ** 2) / 0.14)) * 42.0
    arr = np.clip(grad + glow, 0, 255).astype(np.uint8)
    return arr


def _prepare_story3d_frames(storyboard: VideoStoryboard, work_dir: pathlib.Path) -> list[np.ndarray]:
    media_dir = work_dir / "media3d"
    media_dir.mkdir(parents=True, exist_ok=True)
    ctx = storyboard.context_assets or {}
    screenshots = [
        str(item.get("path")).strip()
        for item in (ctx.get("user_screenshots") or [])
        if isinstance(item, dict) and item.get("path")
    ]
    user_media = str(ctx.get("user_media_path") or "").strip()
    if not screenshots and user_media:
        screenshots = [user_media]

    plates: list[np.ndarray] = []
    for idx, sc in enumerate(storyboard.scenes):
        d = sc.data or {}
        chosen_ss = ""
        if d.get("screenshot_index") is not None and screenshots:
            try:
                si = int(d.get("screenshot_index"))
                if 1 <= si <= len(screenshots):
                    chosen_ss = screenshots[si - 1]
            except (TypeError, ValueError):
                pass
        elif idx == 0 and screenshots:
            chosen_ss = screenshots[0]

        if chosen_ss and pathlib.Path(chosen_ss).is_file():
            img = Image.open(chosen_ss).convert("RGB")
            img_r = _cover_resize(np.array(img), int(W * 1.16), int(H * 1.16))
            plates.append(img_r)
            continue

        raw_p = str((sc.data or {}).get("visual_prompt") or (sc.data or {}).get("image_prompt") or "").strip()
        if not raw_p:
            raw_p = f"3D Pixar Blender cutaway educational render illustrating {storyboard.topic}: {sc.kicker or sc.display[:80]}"
        prompt = f"{raw_p}, 3D stylized diorama cutaway studio lighting, clean smooth surfaces, vertical 9:16 composition, no text"
        out_jpg = media_dir / f"{sc.id}.jpg"
        got = fetch_ai_illustration(prompt, out_jpg)
        if got is None:
            got = fetch_pexels_photo(f"{storyboard.topic} {sc.kicker}", out_jpg)
        if got is None:
            got = fetch_wikimedia_photo(storyboard.topic, out_jpg)

        if got and got.is_file():
            try:
                rgb = np.array(Image.open(got).convert("RGB"))
                plates.append(_cover_resize(rgb, int(W * 1.16), int(H * 1.16)))
                continue
            except Exception:
                pass
        plates.append(_cover_resize(_fallback_3d_plate(idx, raw_p), int(W * 1.16), int(H * 1.16)))
    return plates


def _cover_resize(rgb: np.ndarray, tw: int, th: int) -> np.ndarray:
    sh, sw = rgb.shape[:2]
    scale = max(tw / max(1, sw), th / max(1, sh))
    nw, nh = max(tw, int(round(sw * scale))), max(th, int(round(sh * scale)))
    resized = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    x0 = max(0, (nw - tw) // 2)
    y0 = max(0, (nh - th) // 2)
    return resized[y0 : y0 + th, x0 : x0 + tw].copy()


def _camera_crop(plate: np.ndarray, idx: int, u: float) -> np.ndarray:
    ph, pw = plate.shape[:2]
    mode = idx % 4
    u = max(0.0, min(1.0, u))
    if mode == 0:  # gentle push in
        s = 1.0 - 0.11 * u
        cx, cy = 0.5, 0.5
    elif mode == 1:  # pan left->right
        s = 0.90
        cx, cy = 0.44 + 0.12 * u, 0.5
    elif mode == 2:  # slow pull out
        s = 0.89 + 0.11 * u
        cx, cy = 0.5, 0.48
    else:  # pan right->left
        s = 0.90
        cx, cy = 0.56 - 0.12 * u, 0.5

    cw, ch = int(pw * s), int(ph * s)
    x0 = max(0, min(pw - cw, int(round(cx * pw - cw / 2))))
    y0 = max(0, min(ph - ch, int(round(cy * ph - ch / 2))))
    return cv2.resize(plate[y0 : y0 + ch, x0 : x0 + cw], (W, H), interpolation=cv2.INTER_LINEAR)


def render_story3d_video(
    storyboard: VideoStoryboard,
    brand: dict[str, Any],
    work_dir: pathlib.Path,
    output_mp4: pathlib.Path,
    tts_dir: pathlib.Path | None = None,
    on_progress: Callable[[str, str], None] | None = None,
) -> dict[str, Any]:
    """Render Zack D Films 3D Cutaway reel (TTS + camera moves + whip blur + white word captions)."""
    from automation.render_pipeline import (
        _find_ffmpeg,
        _find_ffprobe,
        compute_word_timings,
        mix_audio,
        synthesize_tts,
    )

    t_start = time.time()
    work_dir.mkdir(parents=True, exist_ok=True)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)

    if on_progress:
        on_progress("audio_start", "Voix off calme 3D…")
    info = synthesize_tts(storyboard, work_dir, brand=brand, tts_dir=tts_dir)
    engines = {str(v.get("engine", "edge")) for v in info.values()}
    tts_label = "+".join(sorted(engines))

    pad_in, pad_out = 0.03, 0.05
    timeline: list[dict[str, Any]] = []
    cur_t = 0.0
    for sc in storyboard.scenes:
        dur = float(info[sc.id]["dur"]) + pad_in + pad_out
        timeline.append({"id": sc.id, "start": cur_t, "D": dur, "tts": sc.tts, "disp": sc.display, "vt": pad_in, "scene": sc})
        cur_t += dur
    total_dur = cur_t

    word_timings = {e["id"]: compute_word_timings(e, info) for e in timeline}
    scene_events: dict[str, list[tuple[float, str, float]]] = {}
    for idx, e in enumerate(timeline):
        scene_events[e["id"]] = [(0.02, "whip", 0.44)] if idx > 0 else [(0.08, "whoosh", 0.28)]

    mix_path = mix_audio(timeline, scene_events, total_dur, work_dir, mode="story3d")
    if on_progress:
        on_progress("audio_done", f"{tts_label} + whooshes")
        on_progress("render_start", f"Rendu 3D Story ({len(timeline)} plans, {total_dur:.1f}s)…")

    plates = _prepare_story3d_frames(storyboard, work_dir)
    cap_font = _load_caption_font(44)
    whip_dur = 0.14

    # Flatten caption chunks globally for crisp subtitle lookup
    cap_chunks: list[dict[str, Any]] = []
    for e in timeline:
        st_s = float(e["start"])
        ws = word_timings.get(e["id"], [])
        cur: list[tuple[str, float, float]] = []
        for wtxt, a, b in ws:
            cur.append((wtxt, st_s + a, st_s + b))
            if len(cur) >= 3 or wtxt.endswith((",", ".", ":", "!", "?")):
                cap_chunks.append({"a": cur[0][1], "b": cur[-1][2], "text": " ".join(x[0] for x in cur)})
                cur = []
        if cur:
            cap_chunks.append({"a": cur[0][1], "b": cur[-1][2], "text": " ".join(x[0] for x in cur)})

    n_frames = max(1, int(round(total_dur * FPS)))
    ffmpeg_bin = _find_ffmpeg()
    silent_mp4 = work_dir / "story3d_silent.mp4"
    preview_sheet = output_mp4.parent / "preview_sheet.png"
    qa_sheet = output_mp4.parent / "qa_sheet.jpg"

    def frame_at(t: float) -> np.ndarray:
        idx = len(timeline) - 1
        for i, e in enumerate(timeline):
            if float(e["start"]) <= t < float(e["start"]) + float(e["D"]):
                idx = i
                break
        sc = timeline[idx]
        loc_t = t - float(sc["start"])
        u = loc_t / max(0.2, float(sc["D"]))
        base = _camera_crop(plates[idx], idx, u)

        # Whip-blur cut transition at scene boundaries
        if idx > 0 and loc_t < whip_dur:
            wp = 1.0 - (loc_t / whip_dur)
            prev_base = _camera_crop(plates[idx - 1], idx - 1, 1.0)
            blend = cv2.addWeighted(base, 1.0 - wp * 0.5, prev_base, wp * 0.5, 0)
            k = _motion_blur_kernel(dx=28.0 if idx % 2 == 0 else -28.0, dy=4.0)
            base = cv2.filter2D(blend, -1, k)

        # Subtle dark bottom scrim for crisp Zack D white captions
        base[int(H * 0.72) :, :] = (base[int(H * 0.72) :, :].astype(np.float32) * 0.68).astype(np.uint8)

        active_txt = ""
        for ch in cap_chunks:
            if ch["a"] - 0.04 <= t <= ch["b"] + 0.14:
                active_txt = ch["text"]
                break

        pil_im = Image.fromarray(base)
        if active_txt:
            draw = ImageDraw.Draw(pil_im)
            draw.text((W // 2, int(H * 0.78)), active_txt, font=cap_font, fill=(255, 255, 255), anchor="mm", stroke_width=6, stroke_fill=(12, 12, 12))
        return np.array(pil_im)

    # Save QA contact sheet & preview sheet
    font_b = ImageFont.load_default()
    tiles = []
    for i, e in enumerate(timeline):
        gt = float(e["start"]) + min(float(e["D"]) * 0.65, float(e["D"]) - 0.15)
        tile = cv2.resize(frame_at(gt), (360, 640), interpolation=cv2.INTER_AREA)
        pt = Image.fromarray(tile)
        d = ImageDraw.Draw(pt)
        d.rectangle([8, 8, 170, 30], fill=(18, 18, 18))
        d.text((14, 13), f"{e['id']} • story3d", font=font_b, fill=(255, 240, 210))
        tiles.append(np.array(pt))
    if tiles:
        cols = 4
        rows = max(1, math.ceil(len(tiles) / cols))
        grid = np.full((rows * 640, cols * 360, 3), 24, dtype=np.uint8)
        for it, t_np in enumerate(tiles):
            r, c = it // cols, it % cols
            grid[r * 640 : (r + 1) * 640, c * 360 : (c + 1) * 360] = t_np
        cv2.imwrite(str(qa_sheet), grid[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, 88])
        p_idx = sorted({0, min(2, len(tiles) - 1), len(tiles) // 2, len(tiles) - 1})
        cv2.imwrite(str(preview_sheet), np.hstack([tiles[i] for i in p_idx])[:, :, ::-1])

    proc = subprocess.Popen(
        [
            ffmpeg_bin, "-y", "-v", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            str(silent_mp4),
        ],
        stdin=subprocess.PIPE,
    )
    assert proc.stdin is not None
    for k in range(n_frames):
        proc.stdin.write(frame_at(k / FPS).tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("FFmpeg story3d encode failed")

    subprocess.run(
        [
            ffmpeg_bin, "-y", "-v", "error",
            "-i", str(silent_mp4), "-i", str(mix_path),
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
            str(output_mp4),
        ],
        check=True,
    )

    probe = json.loads(
        subprocess.check_output([_find_ffprobe(), "-v", "error", "-show_entries", "format=duration,size", "-of", "json", str(output_mp4)], text=True)
    ).get("format", {})
    stats = {
        "duration_sec": round(float(probe.get("duration", total_dur)), 2),
        "size_mb": round(int(probe.get("size", output_mp4.stat().st_size)) / (1024 * 1024), 2),
        "frames": n_frames,
        "elapsed_sec": round(time.time() - t_start, 1),
        "tts_engine": tts_label,
        "render_engine": "story3d-whip",
        "qa_sheet_path": str(qa_sheet),
    }
    if on_progress:
        on_progress("render_done", f"{stats['duration_sec']}s • {stats['size_mb']} Mo")
    return stats
