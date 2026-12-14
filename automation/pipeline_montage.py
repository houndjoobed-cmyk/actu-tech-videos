"""Studio Montage automated pipeline: Gemini audio rush analysis, best-take trimming, ASS captions & music."""

from __future__ import annotations

import datetime as dt
import json
import math
import pathlib
import re
import subprocess
import time
from typing import Any, Callable

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from automation.schema import SceneSpec, SocialMetadata, VideoStoryboard

W, H, FPS = 720, 1280, 30


def _ffprobe_duration(video_path: pathlib.Path, ffprobe_bin: str) -> float:
    out = subprocess.check_output(
        [ffprobe_bin, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(video_path)],
        text=True,
    ).strip()
    return max(0.5, float(out or "1.0"))


def analyze_rush_with_gemini(
    rush_path: pathlib.Path,
    instructions: str,
    brand: dict[str, Any],
    context_assets: dict[str, Any] | None = None,
) -> VideoStoryboard:
    """Analyze a raw spoken video rush via Gemini audio multimodal to pick clean segments & word captions."""
    from google.genai import types
    from automation.render_pipeline import _find_ffmpeg, _find_ffprobe
    from automation.storyboard_gen import _call_gemini_with_retry, _extract_json, _get_client

    ff = _find_ffmpeg()
    ffprobe = _find_ffprobe()
    raw_dur = _ffprobe_duration(rush_path, ffprobe)
    audio_mp3 = rush_path.with_suffix(".analysis.mp3")

    has_audio = True
    try:
        subprocess.run(
            [ff, "-y", "-v", "error", "-i", str(rush_path), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k", str(audio_mp3)],
            check=True,
        )
        if not audio_mp3.is_file() or audio_mp3.stat().st_size < 1024:
            has_audio = False
    except Exception:
        has_audio = False

    keep_segments: list[dict[str, Any]] = []
    captions: list[dict[str, Any]] = []
    hook_title = "À REGARDER JUSQU'AU BOUT"
    social_dict = {
        "title": "Montage vidéo rapide #Shorts",
        "caption": instructions or "Nouvelle vidéo montée automatiquement.",
        "hashtags": ["#Tech", "#IA", "#Astuce", "#Shorts"],
        "sources": [],
    }

    ctx_in = dict(context_assets or {})
    user_script_note = str(ctx_in.get("user_script") or "").strip()
    creative_note = str(ctx_in.get("creative_notes") or "").strip()
    extra_notes = "\n".join(
        part
        for part in (
            instructions.strip(),
            f"Script référence utilisateur :\n{user_script_note[:1500]}" if user_script_note else "",
            f"Notes créatives :\n{creative_note[:500]}" if creative_note else "",
        )
        if part
    )

    if has_audio:
        try:
            client = _get_client()
            prompt = f"""Tu es monteur vidéo expert (méthode Studio Montage).
Durée totale du rush brut : {raw_dur:.2f} secondes.
Consignes de l'utilisateur : « {extra_notes or 'Garde la meilleure prise, supprime les silences et hésitations, ajoute sous-titres mot à mot.'} ».

Écoute cet enregistrement audio et retourne STRICTEMENT un JSON :
{{
  "hook_title": "COURT TITRE ACCROCHE <= 26 CARACTÈRES EN MAJUSCULES",
  "keep_segments": [
    {{"start": 0.2, "end": 5.4, "label": "Hook", "zoom": 1.0}}
  ],
  "captions": [
    {{"text": "groupe de 2 à 4 mots", "start": 0.2, "end": 1.1, "highlight": "mot_clé"}}
  ],
  "social": {{
    "title": "Titre court accrocheur #Shorts",
    "caption": "Description engageante en français + question finale",
    "hashtags": ["#Tech", "#IA", "#Productivity"]
  }}
}}

RÈGLES :
1. Garde uniquement les meilleures prises complètes (supprime faux départs, "euh", longs silences > 0.35s).
2. Respecte strictement `0 <= start < end <= {raw_dur:.2f}` sans chevauchement entre segments.
3. Renseigne `zoom`: alterne `1.0` et `1.08` sur les cuts clés pour garder un rythme dynamique."""

            resp = _call_gemini_with_retry(
                client=client,
                contents=[
                    types.Part.from_bytes(data=audio_mp3.read_bytes(), mime_type="audio/mpeg"),
                    prompt,
                ],
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.15),
                retries=2,
            )
            parsed = _extract_json(resp.text or "{}")
            hook_title = str(parsed.get("hook_title") or hook_title).strip()[:30].upper()
            for seg in parsed.get("keep_segments") or []:
                s = max(0.0, float(seg.get("start", 0.0)))
                e = min(raw_dur, float(seg.get("end", raw_dur)))
                if e > s + 0.35:
                    keep_segments.append({
                        "start": round(s, 3),
                        "end": round(e, 3),
                        "label": str(seg.get("label") or "Plan")[:24],
                        "zoom": float(seg.get("zoom") or 1.0),
                    })
            for cap in parsed.get("captions") or []:
                txt = str(cap.get("text") or "").strip()
                if txt:
                    captions.append({
                        "text": txt,
                        "start": round(max(0.0, float(cap.get("start", 0.0))), 3),
                        "end": round(min(raw_dur, float(cap.get("end", 0.0))), 3),
                        "highlight": str(cap.get("highlight") or "").strip(),
                    })
            if isinstance(parsed.get("social"), dict):
                social_dict["title"] = str(parsed["social"].get("title") or social_dict["title"])[:95]
                social_dict["caption"] = str(parsed["social"].get("caption") or social_dict["caption"])[:1100]
                if parsed["social"].get("hashtags"):
                    social_dict["hashtags"] = list(parsed["social"]["hashtags"])[:8]
        except Exception as exc:
            print(f"[montage] Gemini audio analysis fallback ({exc})", flush=True)
        finally:
            audio_mp3.unlink(missing_ok=True)

    if not keep_segments:
        keep_segments = [{"start": 0.0, "end": round(raw_dur, 3), "label": "Rush complet", "zoom": 1.04}]

    ctx = dict(context_assets or {})
    ctx.update({
        "rush_local_path": str(rush_path),
        "keep_segments": keep_segments,
        "captions": captions,
        "hook_title": hook_title,
        "instructions": instructions,
    })

    scenes = [
        SceneSpec(
            id=f"s{i+1:02d}",
            type="shot",
            tts=seg.get("label") or f"Segment {i+1}",
            display=seg.get("label") or f"Segment {i+1}",
            kicker=hook_title if i == 0 else seg.get("label", ""),
            data={"start": seg["start"], "end": seg["end"], "zoom": seg.get("zoom", 1.0)},
        )
        for i, seg in enumerate(keep_segments[:14])
    ]

    now = dt.datetime.now(dt.timezone.utc)
    return VideoStoryboard(
        video_id=now.strftime("%Y%m%d-%H%M%S") + "-mon",
        mode="montage",
        aspect_ratio="9:16",
        topic=(instructions or "Montage Studio automatique")[:250],
        version=1,
        created_at=now.isoformat(),
        social=SocialMetadata.model_validate(social_dict),
        context_assets=ctx,
        scenes=scenes,
    )


def _sec_to_ass_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = int(round((sec - math.floor(sec)) * 100)) % 100
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def render_montage_video(
    storyboard: VideoStoryboard,
    brand: dict[str, Any],
    work_dir: pathlib.Path,
    output_mp4: pathlib.Path,
    on_progress: Callable[[str, str], None] | None = None,
) -> dict[str, Any]:
    """Cut keep_segments from user rush video, reframe 9:16, denoise/normalize, add ASS captions + BGM."""
    from automation.html_utils import download_url_file
    from automation.render_pipeline import _find_ffmpeg, _find_ffprobe
    from automation.telegram_bot import download_file

    t_start = time.time()
    work_dir.mkdir(parents=True, exist_ok=True)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    ff = _find_ffmpeg()
    ffprobe = _find_ffprobe()

    ctx = storyboard.context_assets or {}
    rush_path_str = str(ctx.get("rush_local_path") or "").strip()
    rush_path = pathlib.Path(rush_path_str) if rush_path_str else (work_dir / "rush_input.mp4")

    if not rush_path.is_file():
        if ctx.get("rush_file_id"):
            download_file(str(ctx["rush_file_id"]), rush_path, max_mb=25)
        elif ctx.get("rush_url"):
            download_url_file(str(ctx["rush_url"]), rush_path, max_mb=250)
        else:
            raise FileNotFoundError("Aucun rush vidéo fourni pour le mode Montage.")

    if on_progress:
        on_progress("audio_start", "Découpe silences & calibration voix…")

    keep_segments = list(ctx.get("keep_segments") or [])
    if not keep_segments:
        dur_r = _ffprobe_duration(rush_path, ffprobe)
        keep_segments = [{"start": 0.0, "end": dur_r, "label": "Rush", "zoom": 1.0}]

    probe_json = json.loads(
        subprocess.check_output(
            [ffprobe, "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type", "-of", "json", str(rush_path)],
            text=True,
        )
    )
    has_audio_stream = bool(probe_json.get("streams"))

    clip_paths: list[pathlib.Path] = []
    timeline_map: list[tuple[float, float, float]] = []  # (orig_a, orig_b, new_a)
    new_cursor = 0.0

    for i, seg in enumerate(keep_segments):
        sa = float(seg["start"])
        sb = float(seg["end"])
        zoom = float(seg.get("zoom") or 1.0)
        seg_d = max(0.25, sb - sa)
        clip_p = work_dir / f"seg_{i:02d}.mp4"
        zw = int(round(W * zoom))
        zh = int(round(H * zoom))
        vf = (
            f"scale={zw}:{zh}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H}:(iw-{W})/2:(ih-{H})/3,"
            f"fps={FPS},format=yuv420p"
        )
        cmd = [ff, "-y", "-v", "error", "-ss", f"{sa:.3f}", "-t", f"{seg_d:.3f}", "-i", str(rush_path), "-vf", vf]
        if has_audio_stream:
            af = f"highpass=f=85,afade=t=in:st=0:d=0.015,afade=t=out:st={max(0.02, seg_d - 0.015):.3f}:d=0.015"
            cmd += ["-af", af, "-c:a", "aac", "-ar", "44100", "-ac", "2"]
        else:
            cmd += ["-f", "lavfi", "-t", f"{seg_d:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100", "-map", "0:v", "-map", "1:a", "-shortest"]
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", str(clip_p)]
        subprocess.run(cmd, check=True)
        real_d = _ffprobe_duration(clip_p, ffprobe)
        timeline_map.append((sa, sb, new_cursor))
        new_cursor += real_d
        clip_paths.append(clip_p)

    concat_list = work_dir / "concat.txt"
    concat_list.write_text("\n".join(f"file '{p.name}'" for p in clip_paths), encoding="utf-8")
    merged_raw = work_dir / "merged_raw.mp4"
    subprocess.run(
        [ff, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(merged_raw)],
        cwd=str(work_dir),
        check=True,
    )

    if on_progress:
        on_progress("audio_done", f"{len(clip_paths)} plans gardés ({new_cursor:.1f}s)")
        on_progress("render_start", "Sous-titres safe-zone & normalisation…")

    def remap_t(orig_t: float) -> float:
        for oa, ob, na in timeline_map:
            if orig_t <= oa:
                return max(0.0, na)
            if orig_t <= ob:
                return min(new_cursor, na + (orig_t - oa))
        _, _, last_na = timeline_map[-1]
        return min(new_cursor, last_na)

    hook_title = str(ctx.get("hook_title") or "").strip()
    captions = list(ctx.get("captions") or [])

    ass_lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {W}",
        f"PlayResY: {H}",
        "WrapStyle: 2",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Cap,DejaVu Sans,46,&H00FFFFFF,&H0000D7FF,&H00121212,&H80000000,-1,0,0,0,100,100,0,0,1,4,2,2,42,42,320,1",
        "Style: Hook,DejaVu Sans,42,&H0000D7FF,&H00FFFFFF,&H00121212,&HB0000000,-1,0,0,0,100,100,0,0,3,8,0,8,40,40,145,1",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    if hook_title:
        ass_lines.append(f"Dialogue: 1,0:00:00.00,{_sec_to_ass_time(min(3.2, new_cursor))},Hook,,0,0,0,,{hook_title}")

    for cap in captions:
        na = remap_t(float(cap["start"]))
        nb = max(na + 0.20, remap_t(float(cap["end"])))
        txt = str(cap["text"]).replace("{", "").replace("}", "")
        hi = str(cap.get("highlight") or "").strip()
        if hi and hi.lower() in txt.lower():
            txt = re.sub(rf"\b({re.escape(hi)})\b", r"{\\c&H0000D7FF&}\1{\\c&H00FFFFFF&}", txt, count=1, flags=re.IGNORECASE)
        ass_lines.append(f"Dialogue: 0,{_sec_to_ass_time(na)},{_sec_to_ass_time(nb)},Cap,,0,0,0,,{txt}")

    ass_path = work_dir / "captions.ass"
    ass_path.write_text("\n".join(ass_lines), encoding="utf-8")

    # Burn captions (relative path inside work_dir) + broadcast loudness normalization
    subprocess.run(
        [
            ff, "-y", "-v", "error",
            "-i", str(merged_raw),
            "-vf", "ass=captions.ass",
            "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            str(output_mp4),
        ],
        cwd=str(work_dir),
        check=True,
    )

    # Extract 4 evenly spaced verification frames for QA & preview sheets
    qa_sheet = output_mp4.parent / "qa_sheet.jpg"
    preview_sheet = output_mp4.parent / "preview_sheet.png"
    tiles: list[np.ndarray] = []
    cap_cv = cv2.VideoCapture(str(output_mp4))
    total_f = max(1, int(cap_cv.get(cv2.CAP_PROP_FRAME_COUNT) or 30))
    for i_s in range(4):
        f_idx = min(total_f - 1, int(round((i_s + 0.4) * total_f / 4.2)))
        cap_cv.set(cv2.CAP_PROP_POS_FRAMES, f_idx)
        ok, bgr = cap_cv.read()
        if ok and bgr is not None:
            tiles.append(cv2.resize(bgr[:, :, ::-1], (360, 640), interpolation=cv2.INTER_AREA))
    cap_cv.release()

    if tiles:
        grid = np.hstack(tiles)
        cv2.imwrite(str(preview_sheet), grid[:, :, ::-1])
        cv2.imwrite(str(qa_sheet), grid[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, 88])

    probe = json.loads(
        subprocess.check_output([ffprobe, "-v", "error", "-show_entries", "format=duration,size", "-of", "json", str(output_mp4)], text=True)
    ).get("format", {})
    final_dur = round(float(probe.get("duration", new_cursor)), 2)
    stats = {
        "duration_sec": final_dur,
        "size_mb": round(int(probe.get("size", output_mp4.stat().st_size)) / (1024 * 1024), 2),
        "frames": int(round(final_dur * FPS)),
        "elapsed_sec": round(time.time() - t_start, 1),
        "tts_engine": "rush-original",
        "render_engine": "studio-montage-ffmpeg",
        "qa_sheet_path": str(qa_sheet),
    }
    if on_progress:
        on_progress("render_done", f"{stats['duration_sec']}s • {stats['size_mb']} Mo")
    return stats
