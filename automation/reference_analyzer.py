"""Background reference-video analyzer: extracts contact sheet & audio and guides user on required assets."""

from __future__ import annotations

import html
import json
import os
import pathlib
import subprocess
from typing import Any

import requests
from google.genai import types

from automation.render_pipeline import _find_ffmpeg, _find_ffprobe
from automation.schema import VIDEO_MODE_LABELS
from automation.storyboard_gen import _call_gemini_with_retry, _extract_json, _get_client
from automation.telegram_bot import download_file, edit_message, send_message


def _brief_api_url() -> str:
    return (
        os.environ.get("BRIEF_API_URL", "").strip()
        or "https://actu-tech-telegram-webhook.houndjoobed.workers.dev/brief"
    ).rstrip("/")


def _worker_bearer() -> str:
    return (
        os.environ.get("IMAGE_API_SECRET", "").strip()
        or os.environ.get("RUNNER_API_SECRET", "").strip()
        or os.environ.get("TELEGRAM_WEBHOOK_SECRET", "").strip()
    )


def _probe_video(video_path: pathlib.Path, ffprobe_bin: str) -> tuple[float, int, int]:
    out = subprocess.check_output(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height:format=duration",
            "-of",
            "json",
            str(video_path),
        ],
        text=True,
    )
    info = json.loads(out or "{}")
    fmt_dur = float((info.get("format") or {}).get("duration") or 10.0)
    streams = info.get("streams") or [{}]
    w = int(streams[0].get("width") or 720)
    h = int(streams[0].get("height") or 1280)
    return max(1.0, fmt_dur), w, h


def _build_reference_sheet(
    video_path: pathlib.Path,
    ffmpeg_bin: str,
    duration: float,
    out_jpg: pathlib.Path,
) -> pathlib.Path:
    fps_val = max(0.05, 12.0 / max(2.0, duration))
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-v",
            "error",
            "-i",
            str(video_path),
            "-vf",
            f"fps={fps_val:.4f},scale=320:-1,tile=4x3:padding=6:margin=6:color=0x111827",
            "-frames:v",
            "1",
            str(out_jpg),
        ],
        check=True,
    )
    return out_jpg


def _extract_reference_audio(
    video_path: pathlib.Path,
    ffmpeg_bin: str,
    out_mp3: pathlib.Path,
) -> pathlib.Path | None:
    try:
        subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-i",
                str(video_path),
                "-t",
                "60",
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-b:a",
                "48k",
                str(out_mp3),
            ],
            check=True,
        )
        if out_mp3.is_file() and out_mp3.stat().st_size > 1024:
            return out_mp3
    except Exception:
        pass
    return None


def _save_reference_to_worker(brief_id: str, chat_id: str, spec: dict[str, Any]) -> None:
    token = _worker_bearer()
    if not token or not brief_id:
        return
    try:
        requests.post(
            f"{_brief_api_url()}/{brief_id}/reference",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"chat_id": chat_id, "reference_spec": spec},
            timeout=20,
        ).raise_for_status()
    except Exception as exc:
        print(f"[reference_analyzer] Worker sync warning: {exc}", flush=True)


def run_reference_analysis(
    brief_id: str = "",
    rush_file_id: str = "",
    rush_url: str = "",
    instructions: str = "",
) -> dict[str, Any]:
    """Analyze a reference video with FFmpeg + Gemini Multimodal and ask user for needed inputs."""
    work_dir = pathlib.Path("output/work/ref_analysis")
    work_dir.mkdir(parents=True, exist_ok=True)

    chat_id = ""
    brief: dict[str, Any] = {}
    if brief_id:
        token = _worker_bearer()
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        resp = requests.get(f"{_brief_api_url()}/{brief_id}", headers=headers, timeout=30)
        if resp.ok:
            brief = resp.json()
            chat_id = str(brief.get("chat_id") or "")
            rush_file_id = rush_file_id or str(brief.get("reference_video_file_id") or "")
            rush_url = rush_url or str(brief.get("reference_video_url") or "")
            instructions = instructions or "\n".join(
                x for x in (str(brief.get("topic") or ""), str(brief.get("creative_notes") or "")) if x
            )

    progress_msg_id: int | None = None
    try:
        sent = send_message("🔎 <b>Analyse de ta vidéo modèle en cours…</b>\nExtraction des plans et du rythme…")
        progress_msg_id = int((sent.get("result") or {}).get("message_id") or 0) or None
    except Exception:
        pass

    video_path = work_dir / "reference.mp4"
    if rush_file_id:
        video_path = download_file(rush_file_id, video_path, max_mb=25)
    elif rush_url:
        from automation.html_utils import download_url_file

        video_path = download_url_file(rush_url, video_path, max_mb=250)
    else:
        raise RuntimeError("Aucune vidéo modèle reçue (fichier Telegram ou lien).")

    ff = _find_ffmpeg()
    ffprobe = _find_ffprobe()
    duration, width, height = _probe_video(video_path, ffprobe)
    aspect = "16:9" if width > height else "9:16"

    sheet_path = _build_reference_sheet(video_path, ff, duration, work_dir / "ref_sheet.jpg")
    audio_path = _extract_reference_audio(video_path, ff, work_dir / "ref_audio.mp3")

    if progress_msg_id:
        edit_message(progress_msg_id, "🔎 <b>Analyse IA multimodale de la vidéo modèle…</b>")

    prompt = f"""Tu es le directeur artistique de « Actu Tech IA & Cybersécurité ».
Analyse cette vidéo modèle ({width}x{height}, {duration:.1f}s) à partir de sa planche de 12 images (et de son audio si joint).
Consignes de l'utilisateur : « {instructions or 'Reproduire ce style de vidéo sur un sujet tech/IA'} »

Nos 8 moteurs de rendu disponibles dans le studio :
- `news` : Actu cinéma plein écran avec sous-titres karaoké
- `concept` : Cartes UI claires style Apple / Notion + schémas
- `chibi` : Tuto script + grille papier + personnage chibi + pilules indigo + fenêtres/terminaux
- `story3d` : Scènes 3D cutaway style Zack D Films
- `pop` : Infographie pop néo-brutaliste colorée + mascotte + badges
- `docu` : Documentaire éditorial institutionnel (noir/crème/rouge/jaune) chapitré
- `saas` : Motion design Apple/Linear dark glass + cobalt + daylight + toggle
- `montage` : Montage de rush face-cam réel avec zooms et sous-titres dynamiques

Retourne STRICTEMENT un JSON :
{{
  "style_summary_fr": "Résumé clair en 2 phrases du style visuel, typographie, couleurs, sous-titres et montage du modèle",
  "recommended_mode": "news|concept|chibi|story3d|pop|docu|saas|montage",
  "aspect_ratio": "{aspect}",
  "palette": {{
    "bg": "#...",
    "accent": "#...",
    "text": "#...",
    "highlight": "#..."
  }},
  "pacing": "Description précise du rythme (durée moyenne des plans, cuts, type de voix off, musique/SFX)",
  "visual_playbook": "Instructions concrètes à suivre lors de la génération JSON pour reproduire fidèlement l'esprit et les animations de ce modèle",
  "needed_from_user": [
    "Liste de 2 à 4 choses précises à demander à l'utilisateur pour réaliser la vidéo (ex: son sujet ou script, captures d'écran, logo, rush face-cam...)"
  ],
  "honest_limitations": "Phrase honnête s'il y a un élément impossible à cloner à l'identique (ex: tournage acteur réel / 3D Blender sur mesure), sinon chaîne vide"
}}"""

    contents: list[Any] = [
        prompt,
        types.Part.from_bytes(data=sheet_path.read_bytes(), mime_type="image/jpeg"),
    ]
    if audio_path and audio_path.is_file():
        contents.append(types.Part.from_bytes(data=audio_path.read_bytes(), mime_type="audio/mpeg"))

    client = _get_client()
    resp = _call_gemini_with_retry(
        client=client,
        contents=contents,
        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.25),
    )
    spec = _extract_json(resp.text or "{}")
    if spec.get("recommended_mode") not in VIDEO_MODE_LABELS:
        spec["recommended_mode"] = "chibi" if aspect == "9:16" else "saas"
    spec["aspect_ratio"] = "16:9" if spec.get("aspect_ratio") == "16:9" else "9:16"

    _save_reference_to_worker(brief_id, chat_id, spec)

    mode_key = spec["recommended_mode"]
    mode_lbl = VIDEO_MODE_LABELS.get(mode_key, mode_key)
    needed_list = "\n".join(f"• {html.escape(str(item))}" for item in (spec.get("needed_from_user") or [])[:5])
    limit_txt = str(spec.get("honest_limitations") or "").strip()

    msg_lines = [
        "🎯 <b>Analyse de ta vidéo modèle terminée !</b>",
        "",
        f"🎨 <b>Style détecté :</b> {html.escape(str(spec.get('style_summary_fr') or ''))}",
        f"⚙️ <b>Moteur recommandé :</b> <code>{html.escape(mode_key)}</code> — {html.escape(mode_lbl)} ({spec['aspect_ratio']})",
        f"⏱️ <b>Rythme :</b> {html.escape(str(spec.get('pacing') or ''))}",
    ]
    if limit_txt:
        msg_lines.append(f"⚠️ <b>À noter :</b> {html.escape(limit_txt)}")
    if needed_list:
        msg_lines.extend(["", "📥 <b>De quoi j'ai besoin de toi pour lancer :</b>", needed_list])
    msg_lines.extend(
        [
            "",
            "Envoie-moi ces éléments ici (script, captures, icônes ou notes) — j'ai déjà enregistré ce style dans ton dossier !",
        ]
    )

    if progress_msg_id:
        edit_message(progress_msg_id, "✅ Analyse vidéo modèle terminée !")

    keyboard = {
        "inline_keyboard": [
            [{"text": f"🚀 Lancer ({mode_lbl})", "callback_data": "p_launch"}],
            [
                {"text": "🎨 Changer format", "callback_data": "p_modes"},
                {"text": "🧹 Annuler", "callback_data": "p_reset"},
            ],
        ]
    }
    send_message("\n".join(msg_lines), parse_mode="HTML", reply_markup=keyboard)
    return spec
