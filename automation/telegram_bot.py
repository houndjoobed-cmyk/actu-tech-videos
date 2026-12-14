"""Telegram Bot API helper for live pipeline reporting, approval, and feedback."""

from __future__ import annotations

import html
import json
import os
import pathlib
from typing import Any

import requests

from automation.schema import VIDEO_MODE_LABELS, VideoStoryboard


def _creds() -> tuple[str, str]:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("Variables TELEGRAM_BOT_TOKEN et/ou TELEGRAM_CHAT_ID manquantes.")
    return token, chat_id


def _has_creds() -> bool:
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN", "").strip() and os.environ.get("TELEGRAM_CHAT_ID", "").strip())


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


def edit_message(
    message_id: int,
    text: str,
    parse_mode: str = "HTML",
) -> dict[str, Any] | None:
    """Edit an existing Telegram message in place without failing on unchanged content."""
    if not _has_creds() or not message_id:
        return None
    token, chat_id = _creds()
    url = f"https://api.telegram.org/bot{token}/editMessageText"
    payload: dict[str, Any] = {
        "chat_id": chat_id,
        "message_id": int(message_id),
        "text": text[:4000],
        "disable_web_page_preview": True,
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode
    try:
        resp = requests.post(url, json=payload, timeout=20)
        if resp.status_code == 400 and "message is not modified" in resp.text.lower():
            return None
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:
        print(f"[telegram] edit_message skipped: {exc}", flush=True)
        return None


_DEFAULT_GENERATE_STEPS: list[tuple[str, str]] = [
    ("storyboard", "Sujet & storyboard"),
    ("rules_qa", "Contrôle règles & données"),
    ("audio", "Voix off, SFX & mixage audio"),
    ("render", "Rendu vidéo HD & planche QA"),
    ("vision_qa", "Contrôle qualité visuel IA & audio"),
    ("publish_bot", "Archivage & envoi pour validation"),
]

_DEFAULT_REVISE_STEPS: list[tuple[str, str]] = [
    ("storyboard", "Analyse du retour & mise à jour"),
    ("rules_qa", "Contrôle règles & données"),
    ("audio", "Voix off, SFX & mixage audio"),
    ("render", "Rendu vidéo HD & planche QA"),
    ("vision_qa", "Contrôle qualité visuel IA & audio"),
    ("publish_bot", "Archivage & envoi pour validation"),
]

_STATUS_ICON: dict[str, str] = {
    "pending": "⬜",
    "running": "🔄",
    "done": "✅",
    "warn": "⚠️",
    "error": "❌",
}


class TelegramStepReporter:
    """Maintains a single live-updating Telegram progress message across all pipeline steps."""

    def __init__(
        self,
        mode: str,
        action: str = "generate",
        topic_hint: str = "",
        steps: list[tuple[str, str]] | None = None,
    ) -> None:
        self.mode = mode
        self.action = action
        self.topic_hint = topic_hint.strip()
        base_steps = steps or (_DEFAULT_REVISE_STEPS if action == "revise" else _DEFAULT_GENERATE_STEPS)
        self.steps: list[dict[str, str]] = [
            {"key": k, "label": lbl, "status": "pending", "detail": ""}
            for k, lbl in base_steps
        ]
        self.message_id: int | None = None
        self.enabled: bool = _has_creds()

    def _render_html(self) -> str:
        mode_lbl = VIDEO_MODE_LABELS.get(self.mode, self.mode)
        action_lbl = "Révision en cours" if self.action == "revise" else "Production en cours"
        if all(s["status"] in ("done", "warn") for s in self.steps):
            action_lbl = "Production terminée" if self.action != "revise" else "Révision terminée"
        elif any(s["status"] == "error" for s in self.steps):
            action_lbl = "Production interrompue"

        lines = [f"🎬 <b>{html.escape(action_lbl)}</b> • {html.escape(mode_lbl)}"]
        if self.topic_hint:
            short_t = self.topic_hint[:90] + ("…" if len(self.topic_hint) > 90 else "")
            lines.append(f"📌 <i>{html.escape(short_t)}</i>")
        lines.append("━━━━━━━━━━━━━━━━━━━━")

        for idx, st in enumerate(self.steps, 1):
            icon = _STATUS_ICON.get(st["status"], "⬜")
            lbl = html.escape(st["label"])
            det = str(st.get("detail") or "").strip()
            det_clean = det[:120] + ("…" if len(det) > 120 else "")
            suffix = "…" if st["status"] == "running" and not det_clean else ""
            det_part = f" — {html.escape(det_clean)}" if det_clean else suffix
            lines.append(f"{icon} <b>{idx}. {lbl}</b>{det_part}")

        return "\n".join(lines)[:3950]

    def start(self, initial_key: str = "storyboard", initial_detail: str = "") -> None:
        """Post the initial step checklist to Telegram."""
        if self.steps:
            for st in self.steps:
                if st["key"] == initial_key:
                    st["status"] = "running"
                    if initial_detail:
                        st["detail"] = initial_detail
                    break
        if not self.enabled:
            return
        try:
            res = send_message(self._render_html(), parse_mode="HTML")
            self.message_id = int(res["result"]["message_id"])
        except Exception as exc:
            print(f"[telegram] step reporter start failed: {exc}", flush=True)

    def _sync(self) -> None:
        if not self.enabled:
            return
        if self.message_id:
            edit_message(self.message_id, self._render_html(), parse_mode="HTML")
        else:
            try:
                res = send_message(self._render_html(), parse_mode="HTML")
                self.message_id = int(res["result"]["message_id"])
            except Exception as exc:
                print(f"[telegram] step reporter sync failed: {exc}", flush=True)

    def update(self, step_key: str, status: str, detail: str = "") -> None:
        """Update one step's status and refresh the Telegram message."""
        for st in self.steps:
            if st["key"] == step_key:
                st["status"] = status
                if detail:
                    st["detail"] = detail
                break
        print(f"[step:{step_key}] {status}" + (f" — {detail}" if detail else ""), flush=True)
        self._sync()

    def set_topic(self, topic: str) -> None:
        if topic and topic.strip():
            self.topic_hint = topic.strip()

    def add_step_after(
        self,
        after_key: str,
        step_key: str,
        label: str,
        status: str = "running",
        detail: str = "",
    ) -> None:
        """Insert a dynamic step (e.g. QA auto-fix) if not already present."""
        for st in self.steps:
            if st["key"] == step_key:
                st["status"] = status
                if detail:
                    st["detail"] = detail
                self._sync()
                return
        new_step = {"key": step_key, "label": label, "status": status, "detail": detail}
        idx = next((i for i, s in enumerate(self.steps) if s["key"] == after_key), len(self.steps) - 1)
        self.steps.insert(idx + 1, new_step)
        print(f"[step:{step_key}] {status}" + (f" — {detail}" if detail else ""), flush=True)
        self._sync()

    def mark_active_error(self, error_detail: str) -> None:
        """Mark the currently running step (or first non-done step) as failed and notify."""
        target = next((s for s in self.steps if s["status"] == "running"), None)
        if target is None:
            target = next((s for s in self.steps if s["status"] == "pending"), None)
        if target is not None:
            target["status"] = "error"
            target["detail"] = error_detail[:120]
            self._sync()

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "action": self.action,
            "topic_hint": self.topic_hint,
            "message_id": self.message_id,
            "steps": self.steps,
        }

    @classmethod
    def from_state(cls, state: dict[str, Any]) -> "TelegramStepReporter":
        rep = cls(
            mode=str(state.get("mode") or "news"),
            action=str(state.get("action") or "generate"),
            topic_hint=str(state.get("topic_hint") or ""),
        )
        msg_id = state.get("message_id")
        rep.message_id = int(msg_id) if msg_id else None
        if isinstance(state.get("steps"), list) and state["steps"]:
            rep.steps = [
                {
                    "key": str(s.get("key") or ""),
                    "label": str(s.get("label") or ""),
                    "status": str(s.get("status") or "pending"),
                    "detail": str(s.get("detail") or ""),
                }
                for s in state["steps"]
            ]
        return rep


def _format_qa_caption_line(qa_report: dict[str, Any] | None) -> str:
    if not qa_report:
        return ""
    score = qa_report.get("score")
    score_txt = f" ({score}/10)" if score is not None else ""
    auto_retried = bool(qa_report.get("auto_retried"))
    warnings = qa_report.get("warnings") or []
    blocking = qa_report.get("blocking") or []

    if blocking:
        return f"⚠️ QA : {len(blocking)} alerte(s){score_txt} — {blocking[0][:90]}"
    if auto_retried:
        return f"🛡️ QA : Auto-corrigé &amp; validé{score_txt}"
    if warnings:
        return f"🛡️ QA : Validé{score_txt} • {len(warnings)} remarque(s)"
    return f"🛡️ QA : Validé{score_txt}"


def send_video_for_approval(
    video_path: pathlib.Path,
    storyboard: VideoStoryboard,
    render_stats: dict[str, Any] | None = None,
    feedback_applied: str | None = None,
    qa_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Send rendered MP4 to Telegram with [VID:<id>] tag and Publish/Modify/Reject buttons."""
    token, chat_id = _creds()
    url = f"https://api.telegram.org/bot{token}/sendVideo"

    mode_label = VIDEO_MODE_LABELS.get(storyboard.mode, storyboard.mode)
    is_landscape = storyboard.aspect_ratio == "16:9"
    vw, vh = ("1280", "720") if is_landscape else ("720", "1280")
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
    qa_line = _format_qa_caption_line(qa_report)
    if qa_line:
        lines.append(qa_line)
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
                "width": vw,
                "height": vh,
                "reply_markup": json.dumps(keyboard),
            },
            files={"video": (video_path.name, fh, "video/mp4")},
            timeout=180,
        )
    resp.raise_for_status()
    return resp.json()


def download_file(
    file_id: str,
    dest_path: pathlib.Path,
    max_mb: int = 25,
    preserve_ext: bool = False,
) -> pathlib.Path:
    """Download a Telegram file (voice note, photo, or <=20 MB video rush) using its file_id."""
    token, _ = _creds()
    meta_resp = requests.get(
        f"https://api.telegram.org/bot{token}/getFile",
        params={"file_id": file_id},
        timeout=30,
    )
    meta_resp.raise_for_status()
    file_path = meta_resp.json()["result"]["file_path"]
    if preserve_ext:
        real_ext = pathlib.Path(file_path).suffix.lower()
        if real_ext and len(real_ext) <= 6:
            dest_path = dest_path.with_suffix(real_ext)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    max_bytes = int(max_mb) * 1024 * 1024
    written = 0
    with requests.get(
        f"https://api.telegram.org/file/bot{token}/{file_path}",
        stream=True,
        timeout=180,
    ) as dl_resp:
        dl_resp.raise_for_status()
        with open(dest_path, "wb") as fh:
            for chunk in dl_resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                written += len(chunk)
                if written > max_bytes:
                    raise RuntimeError(f"Fichier Telegram trop volumineux (> {max_mb} Mo).")
                fh.write(chunk)
    return dest_path
