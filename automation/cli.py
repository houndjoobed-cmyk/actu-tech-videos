"""Command-line entrypoint for cloud workflows and local video rendering."""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import pathlib
from typing import Any

from automation.publish import format_publish_report_html, publish_all
from automation.render_pipeline import render_video
from automation.schema import VideoStoryboard
from automation.storyboard_gen import generate_storyboard, revise_storyboard
from automation.telegram_bot import download_file, send_message, send_video_for_approval

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
BRAND_PATH = REPO_ROOT / "config" / "brand.json"
TOPICS_PATH = REPO_ROOT / "config" / "topics.json"
HISTORY_PATH = REPO_ROOT / "data" / "history.json"
OUTPUT_DIR = REPO_ROOT / "output"
WORK_DIR = OUTPUT_DIR / "work"


def _load_json(path: pathlib.Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _save_json(path: pathlib.Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _upsert_history(
    history: dict[str, Any],
    storyboard: VideoStoryboard,
    status: str,
    topic_id: str | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    videos = history.setdefault("videos", [])
    existing = next((v for v in videos if v.get("video_id") == storyboard.video_id), None)
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()

    if existing is None:
        entry: dict[str, Any] = {
            "video_id": storyboard.video_id,
            "mode": storyboard.mode,
            "topic": storyboard.topic,
            "title": storyboard.social.title,
            "version": storyboard.version,
            "status": status,
            "created_at": storyboard.created_at,
            "updated_at": now_iso,
        }
        if topic_id:
            entry["topic_id"] = topic_id
        if extra:
            entry.update(extra)
        videos.append(entry)
    else:
        existing["title"] = storyboard.social.title
        existing["topic"] = storyboard.topic
        existing["version"] = storyboard.version
        existing["status"] = status
        existing["updated_at"] = now_iso
        if extra:
            existing.update(extra)


def cmd_generate(args: argparse.Namespace) -> None:
    brand = _load_json(BRAND_PATH, {})
    topics_cfg = _load_json(TOPICS_PATH, {"priority_queue": [], "concept_bank": []})
    history = _load_json(HISTORY_PATH, {"videos": []})

    storyboard, topic_id = generate_storyboard(
        mode=args.mode,
        brand=brand,
        topics_cfg=topics_cfg,
        history=history,
        topic_override=args.topic or None,
    )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    sb_path = OUTPUT_DIR / "storyboard.json"
    mp4_path = OUTPUT_DIR / "video.mp4"
    meta_path = OUTPUT_DIR / "meta.json"

    sb_path.write_text(storyboard.model_dump_json(indent=2) + "\n", encoding="utf-8")
    stats = render_video(storyboard, brand, WORK_DIR, mp4_path)

    meta = {
        "video_id": storyboard.video_id,
        "release_tag": f"video-{storyboard.video_id}",
        "title": storyboard.social.title,
        "mode": storyboard.mode,
        "version": storyboard.version,
        "stats": stats,
    }
    _save_json(meta_path, meta)

    _upsert_history(history, storyboard, status="pending_approval", topic_id=topic_id, extra={"stats": stats})
    _save_json(HISTORY_PATH, history)

    if args.send_telegram:
        send_video_for_approval(mp4_path, storyboard, render_stats=stats)

    print(json.dumps(meta, ensure_ascii=False))


def cmd_notify(args: argparse.Namespace) -> None:
    sb_path = pathlib.Path(args.storyboard)
    mp4_path = pathlib.Path(args.video)
    meta_path = OUTPUT_DIR / "meta.json"
    storyboard = VideoStoryboard.model_validate_json(sb_path.read_text(encoding="utf-8"))
    meta = _load_json(meta_path, {})
    stats = meta.get("stats")
    fb_applied = args.feedback_applied or meta.get("feedback_applied") or None
    send_video_for_approval(mp4_path, storyboard, render_stats=stats, feedback_applied=fb_applied)
    print(f"Telegram notification sent for {storyboard.video_id}")


def cmd_revise(args: argparse.Namespace) -> None:
    brand = _load_json(BRAND_PATH, {})
    history = _load_json(HISTORY_PATH, {"videos": []})
    sb_path = pathlib.Path(args.storyboard)
    mp4_path = pathlib.Path(args.video)
    storyboard = VideoStoryboard.model_validate_json(sb_path.read_text(encoding="utf-8"))

    voice_path: pathlib.Path | None = None
    if args.voice_file_id:
        voice_path = OUTPUT_DIR / "feedback_voice.ogg"
        download_file(args.voice_file_id, voice_path)

    updated_sb, effective_feedback = revise_storyboard(
        storyboard=storyboard,
        feedback_text=args.feedback_text or "",
        brand=brand,
        voice_audio_path=voice_path,
    )

    sb_path.write_text(updated_sb.model_dump_json(indent=2) + "\n", encoding="utf-8")
    stats = render_video(updated_sb, brand, WORK_DIR, mp4_path)

    meta = {
        "video_id": updated_sb.video_id,
        "release_tag": f"video-{updated_sb.video_id}",
        "title": updated_sb.social.title,
        "mode": updated_sb.mode,
        "version": updated_sb.version,
        "stats": stats,
        "feedback_applied": effective_feedback,
    }
    _save_json(OUTPUT_DIR / "meta.json", meta)

    _upsert_history(
        history,
        updated_sb,
        status="pending_approval",
        extra={"stats": stats, "last_feedback": effective_feedback},
    )
    _save_json(HISTORY_PATH, history)

    if args.send_telegram:
        send_video_for_approval(mp4_path, updated_sb, render_stats=stats, feedback_applied=effective_feedback)

    print(json.dumps(meta, ensure_ascii=False))


def cmd_publish(args: argparse.Namespace) -> None:
    history = _load_json(HISTORY_PATH, {"videos": []})
    sb_path = pathlib.Path(args.storyboard)
    mp4_path = pathlib.Path(args.video)
    storyboard = VideoStoryboard.model_validate_json(sb_path.read_text(encoding="utf-8"))

    results = publish_all(mp4_path, storyboard, public_video_url=args.public_url or None)
    _upsert_history(history, storyboard, status="published", extra={"publish_results": results})
    _save_json(HISTORY_PATH, history)

    report_html = format_publish_report_html(storyboard, results)
    send_message(report_html, parse_mode="HTML")
    print(json.dumps(results, ensure_ascii=False))


def cmd_reject(args: argparse.Namespace) -> None:
    history = _load_json(HISTORY_PATH, {"videos": []})
    vid = args.video_id.strip()
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    found = False
    for entry in history.get("videos", []):
        if entry.get("video_id") == vid:
            entry["status"] = "rejected"
            entry["updated_at"] = now_iso
            found = True
            break
    if not found:
        history.setdefault("videos", []).append(
            {"video_id": vid, "status": "rejected", "updated_at": now_iso}
        )
    _save_json(HISTORY_PATH, history)
    send_message(f"🗑️ Vidéo <code>{html.escape(vid)}</code> rejetée et archivée.", parse_mode="HTML")
    print(f"Rejected {vid}")


def cmd_render_local(args: argparse.Namespace) -> None:
    brand = _load_json(BRAND_PATH, {})
    sb_path = pathlib.Path(args.storyboard)
    out_mp4 = pathlib.Path(args.out)
    storyboard = VideoStoryboard.model_validate_json(sb_path.read_text(encoding="utf-8"))
    stats = render_video(storyboard, brand, WORK_DIR, out_mp4)
    print(json.dumps(stats, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser(description="Actu Tech / IA & Cybersécurité Cloud Video CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_gen = sub.add_parser("generate")
    p_gen.add_argument("--mode", choices=["news", "concept"], required=True)
    p_gen.add_argument("--topic", default="")
    p_gen.add_argument("--send-telegram", action="store_true")
    p_gen.set_defaults(func=cmd_generate)

    p_not = sub.add_parser("notify")
    p_not.add_argument("--storyboard", default=str(OUTPUT_DIR / "storyboard.json"))
    p_not.add_argument("--video", default=str(OUTPUT_DIR / "video.mp4"))
    p_not.add_argument("--feedback-applied", default="")
    p_not.set_defaults(func=cmd_notify)

    p_rev = sub.add_parser("revise")
    p_rev.add_argument("--storyboard", default=str(OUTPUT_DIR / "storyboard.json"))
    p_rev.add_argument("--video", default=str(OUTPUT_DIR / "video.mp4"))
    p_rev.add_argument("--feedback-text", default="")
    p_rev.add_argument("--voice-file-id", default="")
    p_rev.add_argument("--send-telegram", action="store_true")
    p_rev.set_defaults(func=cmd_revise)

    p_pub = sub.add_parser("publish")
    p_pub.add_argument("--storyboard", default=str(OUTPUT_DIR / "storyboard.json"))
    p_pub.add_argument("--video", default=str(OUTPUT_DIR / "video.mp4"))
    p_pub.add_argument("--public-url", default="")
    p_pub.set_defaults(func=cmd_publish)

    p_rej = sub.add_parser("reject")
    p_rej.add_argument("--video-id", required=True)
    p_rej.set_defaults(func=cmd_reject)

    p_loc = sub.add_parser("render-local")
    p_loc.add_argument("--storyboard", required=True)
    p_loc.add_argument("--out", default=str(OUTPUT_DIR / "local_test.mp4"))
    p_loc.set_defaults(func=cmd_render_local)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
