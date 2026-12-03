"""Telegram Bot API helper for video approval, feedback loop, and notifications."""

from __future__ import annotations

import html
import json
import os
import pathlib
from typing import Any

import requests

from automation.schema import VideoStoryboard


def _creds() -> tuple[str, str]:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("Variables TELEGRAM_BOT_TOKEN et/ou TELEGRAM_CHAT_ID manquantes.")
    return token, chat_id


def send_message(text: str, parse_mode: str = "HTML", reply_markup: dict[str, Any] | None = None) -> dict[str, Any]:
    """Send a text message to the configured Telegram chat."""
    token, chat_id = _creds()
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload: dict[str, Any] = {
        "chat_id": chat_id,
        "text": text[:4000],
        "disable_web_page_preview": True,
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if reply_markup:
        payload["reply_markup"] = reply_markup
    resp = requests.post(url, json=payload, timeout=30)
    resp.raise_for_status()
    return resp.json()


def send_video_for_approval(
    video_path: pathlib.Path,
    storyboard: VideoStoryboard,
    render_stats: dict[str, Any] | None = None,
    feedback_applied: str | None = None,
) -> dict[str, Any]:
    """Send rendered MP4 to Telegram with [VID:<id>] tag and Publish/Modify/Reject buttons."""
    token, chat_id = _creds()
    url = f"https://api.telegram.org/bot{token}/sendVideo"

    mode_label = "Actu IA / Cyber / Tech" if storyboard.mode == "news" else "Concept Clé Tech"
    tags = " ".join(storyboard.social.hashtags[:6])
    dur_txt = f"{render_stats['duration_sec']} s ({render_stats['size_mb']} Mo)" if render_stats else ""

    lines = [
        f"<code>[VID:{html.escape(storyboard.video_id)}]</code> • <b>v{storyboard.version}</b> ({html.escape(mode_label)})",
        f"🎬 <b>{html.escape(storyboard.social.title)}</b>",
    ]
    if dur_txt:
        tts_txt = (
            f" • 🎙️ {html.escape(str(render_stats['tts_engine']))}"
            if render_stats and render_stats.get("tts_engine")
            else ""
        )
        lines.append(f"⏱️ {html.escape(dur_txt)} • {len(storyboard.scenes)} scènes{tts_txt}")
    if feedback_applied:
        fb_short = feedback_applied[:180] + ("…" if len(feedback_applied) > 180 else "")
        lines.append(f"🛠️ <i>Modif appliquée :</i> {html.escape(fb_short)}")
    lines.append("")
    cap_short = storyboard.social.caption[:340] + ("…" if len(storyboard.social.caption) > 340 else "")
    lines.append(html.escape(cap_short))
    if tags:
        lines.append(f"\n{html.escape(tags)}")
    lines.append("\n👇 <i>Clique sur un bouton ou réponds à ce message (texte ou vocal) pour modifier.</i>")

    caption_html = "\n".join(lines)
    if len(caption_html) > 990:
        caption_html = caption_html[:985] + "…"

    keyboard = {
        "inline_keyboard": [
            [
                {"text": "✅ Publier (4 réseaux)", "callback_data": f"pub:{storyboard.video_id}"},
                {"text": "✏️ Modifier", "callback_data": f"rev:{storyboard.video_id}"},
            ],
            [
                {"text": "❌ Rejeter", "callback_data": f"rej:{storyboard.video_id}"},
            ],
        ]
    }

    with open(video_path, "rb") as fh:
        resp = requests.post(
            url,
            data={
                "chat_id": chat_id,
                "caption": caption_html,
                "parse_mode": "HTML",
                "supports_streaming": "true",
                "width": "720",
                "height": "1280",
                "reply_markup": json.dumps(keyboard),
            },
            files={"video": (video_path.name, fh, "video/mp4")},
            timeout=180,
        )
    resp.raise_for_status()
    return resp.json()


def download_file(file_id: str, dest_path: pathlib.Path) -> pathlib.Path:
    """Download a Telegram file (e.g. voice note .ogg) using its file_id."""
    token, _ = _creds()
    meta_resp = requests.get(
        f"https://api.telegram.org/bot{token}/getFile",
        params={"file_id": file_id},
        timeout=30,
    )
    meta_resp.raise_for_status()
    file_path = meta_resp.json()["result"]["file_path"]
    dl_resp = requests.get(
        f"https://api.telegram.org/file/bot{token}/{file_path}",
        timeout=60,
    )
    dl_resp.raise_for_status()
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_bytes(dl_resp.content)
    return dest_path
