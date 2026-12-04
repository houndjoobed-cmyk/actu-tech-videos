"""HTTP runner for Hugging Face Spaces (Docker) with background queue and MP4 hosting."""

from __future__ import annotations

import datetime as dt
import hmac
import html
import json
import os
import pathlib
import queue
import re
import shutil
import threading
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import unquote, urlsplit

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
BRAND_PATH = REPO_ROOT / "config" / "brand.json"
TOPICS_PATH = REPO_ROOT / "config" / "topics.json"
HISTORY_PATH = REPO_ROOT / "data" / "history.json"
OUTPUT_DIR = REPO_ROOT / "output"
VIDEOS_DIR = OUTPUT_DIR / "videos"
VIDEO_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{3,80}$")
MEDIA_PATH_RE = re.compile(r"^/media/([^/]+)/video\.mp4$")
MAX_BODY_BYTES = 256 * 1024
CHUNK_SIZE = 64 * 1024

JOB_QUEUE: queue.Queue[dict[str, Any]] = queue.Queue()
_STATE_LOCK = threading.Lock()
_WORKER_STARTED = False
_STATE: dict[str, Any] = {
    "started_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    "current_job": None,
    "last_job": None,
}


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _get_api_secret() -> str:
    return (
        os.environ.get("API_SECRET", "").strip()
        or os.environ.get("TELEGRAM_WEBHOOK_SECRET", "").strip()
    )


def _public_base_url() -> str:
    base = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if base:
        return base
    space_host = os.environ.get("SPACE_HOST", "").strip().strip("/")
    if space_host:
        if space_host.startswith(("http://", "https://")):
            return space_host
        return f"https://{space_host}"
    return ""


def _validate_video_id(video_id: str) -> bool:
    return bool(VIDEO_ID_RE.match(video_id or ""))


def _video_dir(video_id: str) -> pathlib.Path:
    if not _validate_video_id(video_id):
        raise ValueError(f"Identifiant vidéo invalide : {video_id!r}")
    return VIDEOS_DIR / video_id


def _run_generate(job: dict[str, Any]) -> dict[str, Any]:
    from automation.cli import _load_json, _save_json, _upsert_history
    from automation.render_pipeline import render_video
    from automation.storyboard_gen import generate_storyboard
    from automation.telegram_bot import send_video_for_approval

    mode = str(job.get("mode") or "news")
    topic = str(job.get("topic") or "").strip()
    send_tg = bool(job.get("send_telegram", True))

    brand = _load_json(BRAND_PATH, {})
    topics_cfg = _load_json(TOPICS_PATH, {"priority_queue": [], "concept_bank": []})
    history = _load_json(HISTORY_PATH, {"videos": []})

    storyboard, topic_id = generate_storyboard(
        mode=mode,
        brand=brand,
        topics_cfg=topics_cfg,
        history=history,
        topic_override=topic or None,
    )

    vid_dir = _video_dir(storyboard.video_id)
    vid_dir.mkdir(parents=True, exist_ok=True)
    sb_path = vid_dir / "storyboard.json"
    mp4_path = vid_dir / "video.mp4"
    meta_path = vid_dir / "meta.json"
    work_dir = vid_dir / "work"

    sb_path.write_text(storyboard.model_dump_json(indent=2) + "\n", encoding="utf-8")
    try:
        stats = render_video(storyboard, brand, work_dir, mp4_path)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)

    meta = {
        "video_id": storyboard.video_id,
        "title": storyboard.social.title,
        "mode": storyboard.mode,
        "version": storyboard.version,
        "stats": stats,
    }
    _save_json(meta_path, meta)

    _upsert_history(
        history,
        storyboard,
        status="pending_approval",
        topic_id=topic_id,
        extra={"stats": stats},
    )
    _save_json(HISTORY_PATH, history)

    if send_tg:
        send_video_for_approval(mp4_path, storyboard, render_stats=stats)

    return meta


def _run_revise(job: dict[str, Any]) -> dict[str, Any]:
    from automation.cli import _load_json, _save_json, _upsert_history
    from automation.render_pipeline import render_video
    from automation.schema import VideoStoryboard
    from automation.storyboard_gen import revise_storyboard
    from automation.telegram_bot import download_file, send_message, send_video_for_approval

    video_id = str(job.get("video_id") or "").strip()
    feedback_text = str(job.get("feedback_text") or "").strip()
    voice_file_id = str(job.get("voice_file_id") or "").strip()
    send_tg = bool(job.get("send_telegram", True))

    vid_dir = _video_dir(video_id)
    sb_path = vid_dir / "storyboard.json"
    mp4_path = vid_dir / "video.mp4"
    meta_path = vid_dir / "meta.json"
    work_dir = vid_dir / "work"

    if not sb_path.exists():
        send_message(
            f"⚠️ La vidéo <code>{html.escape(video_id)}</code> n'est plus en mémoire sur le serveur "
            "(le Space a probablement redémarré).\nEnvoie <code>/new_news</code> ou <code>/new_concept</code> "
            "pour en générer une nouvelle.",
            parse_mode="HTML",
        )
        return {"video_id": video_id, "missing": True}

    brand = _load_json(BRAND_PATH, {})
    history = _load_json(HISTORY_PATH, {"videos": []})
    storyboard = VideoStoryboard.model_validate_json(sb_path.read_text(encoding="utf-8"))

    voice_path: pathlib.Path | None = None
    if voice_file_id:
        voice_path = vid_dir / "feedback_voice.ogg"
        download_file(voice_file_id, voice_path)

    updated_sb, effective_feedback = revise_storyboard(
        storyboard=storyboard,
        feedback_text=feedback_text,
        brand=brand,
        voice_audio_path=voice_path,
    )

    sb_path.write_text(updated_sb.model_dump_json(indent=2) + "\n", encoding="utf-8")
    try:
        stats = render_video(updated_sb, brand, work_dir, mp4_path)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
        if voice_path and voice_path.exists():
            voice_path.unlink(missing_ok=True)

    meta = {
        "video_id": updated_sb.video_id,
        "title": updated_sb.social.title,
        "mode": updated_sb.mode,
        "version": updated_sb.version,
        "stats": stats,
        "feedback_applied": effective_feedback,
    }
    _save_json(meta_path, meta)

    _upsert_history(
        history,
        updated_sb,
        status="pending_approval",
        extra={"stats": stats, "last_feedback": effective_feedback},
    )
    _save_json(HISTORY_PATH, history)

    if send_tg:
        send_video_for_approval(
            mp4_path,
            updated_sb,
            render_stats=stats,
            feedback_applied=effective_feedback,
        )

    return meta


def _run_publish(job: dict[str, Any]) -> dict[str, Any]:
    from automation.cli import _load_json, _save_json, _upsert_history
    from automation.publish import format_publish_report_html, publish_all
    from automation.schema import VideoStoryboard
    from automation.telegram_bot import send_message

    video_id = str(job.get("video_id") or "").strip()
    vid_dir = _video_dir(video_id)
    sb_path = vid_dir / "storyboard.json"
    mp4_path = vid_dir / "video.mp4"

    if not sb_path.exists() or not mp4_path.exists():
        send_message(
            f"⚠️ Fichiers introuvables pour <code>{html.escape(video_id)}</code> "
            "(le Space a peut-être redémarré). Relance <code>/new_news</code> ou <code>/new_concept</code>.",
            parse_mode="HTML",
        )
        return {"video_id": video_id, "missing": True}

    history = _load_json(HISTORY_PATH, {"videos": []})
    storyboard = VideoStoryboard.model_validate_json(sb_path.read_text(encoding="utf-8"))
    base = _public_base_url()
    public_url = f"{base}/media/{video_id}/video.mp4" if base else None

    results = publish_all(mp4_path, storyboard, public_video_url=public_url)
    _upsert_history(history, storyboard, status="published", extra={"publish_results": results})
    _save_json(HISTORY_PATH, history)

    report_html = format_publish_report_html(storyboard, results)
    send_message(report_html, parse_mode="HTML")
    return {"video_id": video_id, "results": results}


def _run_reject(job: dict[str, Any]) -> dict[str, Any]:
    from automation.cli import _load_json, _save_json
    from automation.telegram_bot import send_message

    video_id = str(job.get("video_id") or "").strip()
    vid_dir = _video_dir(video_id)
    history = _load_json(HISTORY_PATH, {"videos": []})
    now_iso = _now_iso()

    found = False
    for entry in history.get("videos", []):
        if entry.get("video_id") == video_id:
            entry["status"] = "rejected"
            entry["updated_at"] = now_iso
            found = True
            break
    if not found:
        history.setdefault("videos", []).append(
            {"video_id": video_id, "status": "rejected", "updated_at": now_iso}
        )
    _save_json(HISTORY_PATH, history)
    shutil.rmtree(vid_dir, ignore_errors=True)
    send_message(f"🗑️ Vidéo <code>{html.escape(video_id)}</code> rejetée et supprimée.", parse_mode="HTML")
    return {"video_id": video_id, "rejected": True}


def _execute_job(job: dict[str, Any]) -> dict[str, Any]:
    kind = job["type"]
    if kind == "generate":
        return _run_generate(job)
    if kind == "revise":
        return _run_revise(job)
    if kind == "publish":
        return _run_publish(job)
    if kind == "reject":
        return _run_reject(job)
    raise ValueError(f"Type de tâche inconnu : {kind}")


def _worker_loop() -> None:
    while True:
        job = JOB_QUEUE.get()
        kind = str(job.get("type") or "unknown")
        with _STATE_LOCK:
            _STATE["current_job"] = {
                "type": kind,
                "video_id": job.get("video_id"),
                "mode": job.get("mode"),
                "started_at": _now_iso(),
            }
        status = "completed"
        err_msg: str | None = None
        try:
            _execute_job(job)
        except Exception as exc:
            status = "failed"
            err_msg = str(exc)
            traceback.print_exc()
            try:
                from automation.telegram_bot import send_message

                send_message(
                    f"⚠️ Erreur ({html.escape(kind)}) : <code>{html.escape(err_msg[:600])}</code>",
                    parse_mode="HTML",
                )
            except Exception:
                traceback.print_exc()
        finally:
            with _STATE_LOCK:
                _STATE["last_job"] = {
                    "type": kind,
                    "video_id": job.get("video_id"),
                    "mode": job.get("mode"),
                    "status": status,
                    "error": err_msg[:300] if err_msg else None,
                    "finished_at": _now_iso(),
                }
                _STATE["current_job"] = None
            JOB_QUEUE.task_done()


def start_worker() -> None:
    global _WORKER_STARTED
    with _STATE_LOCK:
        if not _WORKER_STARTED:
            t = threading.Thread(target=_worker_loop, name="video-job-worker", daemon=True)
            t.start()
            _WORKER_STARTED = True


def _parse_range_header(header_val: str, total_size: int) -> tuple[int, int] | None:
    if not header_val.lower().startswith("bytes="):
        return None
    spec = header_val[6:].strip()
    if "," in spec or "-" not in spec:
        return None
    start_s, end_s = spec.split("-", 1)
    if start_s == "":
        if not end_s.isdigit():
            return None
        suffix_len = int(end_s)
        if suffix_len <= 0:
            return None
        start = max(0, total_size - suffix_len)
        end = total_size - 1
    else:
        if not start_s.isdigit():
            return None
        start = int(start_s)
        if end_s == "":
            end = total_size - 1
        elif end_s.isdigit():
            end = min(int(end_s), total_size - 1)
        else:
            return None
    if start < 0 or start > end or start >= total_size:
        return None
    return start, end


class RunnerHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        print(f"[server] {self.address_string()} - {format % args}", flush=True)

    def _send_json(self, status: int, payload: dict[str, Any], head_only: bool = False) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any] | None:
        raw_len = self.headers.get("Content-Length", "").strip()
        if not raw_len:
            return {}
        if not raw_len.isdigit():
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid Content-Length"})
            return None
        length = int(raw_len)
        if length > MAX_BODY_BYTES:
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"ok": False, "error": "Payload too large"})
            return None
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid JSON body"})
            return None
        if not isinstance(data, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "JSON object expected"})
            return None
        return data

    def _check_auth(self) -> bool:
        expected = _get_api_secret()
        if not expected:
            self._send_json(
                HTTPStatus.SERVICE_UNAVAILABLE,
                {"ok": False, "error": "API_SECRET not configured"},
            )
            return False
        auth = self.headers.get("Authorization", "").strip()
        if not auth.startswith("Bearer "):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "Unauthorized"})
            return False
        token = auth[7:].strip()
        if not hmac.compare_digest(token, expected):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "Unauthorized"})
            return False
        return True

    def _handle_health(self, head_only: bool = False) -> None:
        with _STATE_LOCK:
            payload = {
                "ok": True,
                "service": "actu-tech-video-runner",
                "queue_size": JOB_QUEUE.qsize(),
                "started_at": _STATE["started_at"],
                "current_job": _STATE["current_job"],
                "last_job": _STATE["last_job"],
                "public_base_url": _public_base_url() or None,
            }
        self._send_json(HTTPStatus.OK, payload, head_only=head_only)

    def _handle_media(self, path: str, head_only: bool = False) -> None:
        m = MEDIA_PATH_RE.match(path)
        if not m:
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"}, head_only=head_only)
            return
        raw_id = unquote(m.group(1))
        if not _validate_video_id(raw_id):
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid video_id"}, head_only=head_only)
            return
        mp4_path = VIDEOS_DIR / raw_id / "video.mp4"
        if not mp4_path.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Video not found"}, head_only=head_only)
            return

        total_size = mp4_path.stat().st_size
        range_hdr = self.headers.get("Range")
        start, end = 0, max(0, total_size - 1)
        status = HTTPStatus.OK

        if range_hdr and total_size > 0:
            parsed = _parse_range_header(range_hdr, total_size)
            if parsed is None:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{total_size}")
                self.send_header("Content-Length", "0")
                self.send_header("Connection", "close")
                self.end_headers()
                return
            start, end = parsed
            status = HTTPStatus.PARTIAL_CONTENT

        content_len = (end - start + 1) if total_size > 0 else 0
        self.send_response(status)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(content_len))
        if status == HTTPStatus.PARTIAL_CONTENT:
            self.send_header("Content-Range", f"bytes {start}-{end}/{total_size}")
        self.send_header("Cache-Control", "public, max-age=3600")
        self.send_header("Connection", "close")
        self.end_headers()

        if head_only or content_len == 0:
            return

        remaining = content_len
        with open(mp4_path, "rb") as fh:
            fh.seek(start)
            while remaining > 0:
                chunk = fh.read(min(CHUNK_SIZE, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def do_HEAD(self) -> None:
        path = urlsplit(self.path).path
        if path in ("/", "/health"):
            self._handle_health(head_only=True)
            return
        if path.startswith("/media/"):
            self._handle_media(path, head_only=True)
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"}, head_only=True)

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path in ("/", "/health"):
            self._handle_health(head_only=False)
            return
        if path.startswith("/media/"):
            self._handle_media(path, head_only=False)
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        if not path.startswith("/api/"):
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})
            return
        if not self._check_auth():
            return
        body = self._read_json_body()
        if body is None:
            return

        if path == "/api/generate":
            mode = str(body.get("mode") or "news").strip()
            if mode not in ("news", "concept"):
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid mode"})
                return
            job = {
                "type": "generate",
                "mode": mode,
                "topic": str(body.get("topic") or "").strip(),
                "send_telegram": bool(body.get("send_telegram", True)),
            }
        elif path == "/api/revise":
            video_id = str(body.get("video_id") or "").strip()
            if not _validate_video_id(video_id):
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid video_id"})
                return
            feedback_text = str(body.get("feedback_text") or "").strip()
            voice_file_id = str(body.get("voice_file_id") or "").strip()
            if not feedback_text and not voice_file_id:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Feedback required"})
                return
            job = {
                "type": "revise",
                "video_id": video_id,
                "feedback_text": feedback_text,
                "voice_file_id": voice_file_id,
                "send_telegram": bool(body.get("send_telegram", True)),
            }
        elif path == "/api/publish":
            video_id = str(body.get("video_id") or "").strip()
            if not _validate_video_id(video_id):
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid video_id"})
                return
            job = {"type": "publish", "video_id": video_id}
        elif path == "/api/reject":
            video_id = str(body.get("video_id") or "").strip()
            if not _validate_video_id(video_id):
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid video_id"})
                return
            job = {"type": "reject", "video_id": video_id}
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Unknown API endpoint"})
            return

        JOB_QUEUE.put(job)
        self._send_json(
            HTTPStatus.ACCEPTED,
            {
                "ok": True,
                "queued": True,
                "job": job["type"],
                "queue_size": JOB_QUEUE.qsize(),
            },
        )


def create_server(host: str = "0.0.0.0", port: int = 7860) -> ThreadingHTTPServer:
    """Create and return the runner HTTP server and ensure the background worker is running."""
    VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
    start_worker()
    return ThreadingHTTPServer((host, port), RunnerHandler)


def main() -> None:
    port = int(os.environ.get("PORT", "7860"))
    server = create_server("0.0.0.0", port)
    print(f"Actu Tech Video Runner listening on 0.0.0.0:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
