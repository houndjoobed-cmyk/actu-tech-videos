"""Command-line entrypoint for cloud workflows and local video rendering."""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import pathlib
import shutil
from typing import Any

import requests

from automation.publish import format_publish_report_html, publish_all
from automation.qa_gate import (
    audit_contact_sheet_vision,
    audit_media_metrics,
    audit_storyboard_rules,
)
from automation.render_pipeline import _find_ffmpeg, render_video
from automation.schema import VideoStoryboard
from automation.storyboard_gen import generate_storyboard, revise_storyboard, transcribe_telegram_voice
from automation.telegram_bot import (
    TelegramStepReporter,
    download_file,
    send_message,
    send_video_for_approval,
)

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


def _format_rules_detail(rules_res: dict[str, Any]) -> str:
    n_fix = len(rules_res.get("auto_fixed") or [])
    n_warn = len(rules_res.get("warnings") or [])
    n_blk = len(rules_res.get("blocking") or [])
    if n_blk:
        return f"{n_blk} alerte(s), {n_fix} correction(s)"
    if n_fix and n_warn:
        return f"{n_fix} correction(s) auto, {n_warn} remarque(s)"
    if n_fix:
        return f"{n_fix} correction(s) auto appliquée(s)"
    if n_warn:
        return f"OK ({n_warn} remarque)"
    return "OK — aucune anomalie"


def _render_with_qa_loop(
    storyboard: VideoStoryboard,
    brand: dict[str, Any],
    sb_path: pathlib.Path,
    mp4_path: pathlib.Path,
    reporter: TelegramStepReporter,
) -> tuple[VideoStoryboard, dict[str, Any], dict[str, Any]]:
    """Run deterministic rules QA, audio+video rendering, media+Vision QA, and at most 1 auto-fix."""
    reporter.update("rules_qa", "running", "Vérification cohérence & données…")
    rules_res = audit_storyboard_rules(storyboard, brand)
    sb_path.write_text(storyboard.model_dump_json(indent=2) + "\n", encoding="utf-8")
    reporter.update(
        "rules_qa",
        "warn" if rules_res["blocking"] else "done",
        _format_rules_detail(rules_res),
    )

    def _on_render_progress(stage: str, detail: str) -> None:
        if stage == "audio_start":
            reporter.update("audio", "running", detail)
        elif stage == "audio_done":
            reporter.update("audio", "done", detail)
        elif stage == "render_start":
            reporter.update("render", "running", detail)
        elif stage == "render_done":
            reporter.update("render", "done", detail)

    stats = render_video(storyboard, brand, WORK_DIR, mp4_path, on_progress=_on_render_progress)

    reporter.update("vision_qa", "running", "Analyse planche scènes & audio…")
    ffmpeg_bin = _find_ffmpeg()
    media_qa = audit_media_metrics(mp4_path, stats, ffmpeg_bin, mode=storyboard.mode)
    qa_sheet = pathlib.Path(stats.get("qa_sheet_path") or (mp4_path.parent / "qa_sheet.jpg"))
    vision_qa = audit_contact_sheet_vision(qa_sheet, storyboard)

    combined_blocking = list(rules_res["blocking"]) + list(media_qa["blocking"]) + list(vision_qa["blocking_issues"])
    combined_warnings = list(rules_res["warnings"]) + list(media_qa["warnings"]) + list(vision_qa["minor_notes"])
    score = vision_qa.get("score")
    auto_retried = False

    if (not vision_qa["passed"] or not media_qa["passed"] or rules_res["blocking"]) and combined_blocking:
        issue_summary = "; ".join(combined_blocking)[:110]
        reporter.update("vision_qa", "warn", f"{len(combined_blocking)} anomalie(s) : {issue_summary}")
        reporter.add_step_after(
            "vision_qa",
            "qa_fix",
            "Auto-correction & 2ᵉ rendu",
            status="running",
            detail="Correction ciblée en cours…",
        )
        fix_prompt = vision_qa.get("fix_instructions") or "\n".join(combined_blocking)
        if media_qa["blocking"]:
            fix_prompt = f"{fix_prompt}\nProblèmes techniques : {', '.join(media_qa['blocking'])}".strip()

        try:
            storyboard, _ = revise_storyboard(
                storyboard=storyboard,
                feedback_text=fix_prompt,
                brand=brand,
                qa_mode=True,
            )
            auto_retried = True
            rules_res_2 = audit_storyboard_rules(storyboard, brand)
            sb_path.write_text(storyboard.model_dump_json(indent=2) + "\n", encoding="utf-8")
            stats = render_video(storyboard, brand, WORK_DIR, mp4_path)
            media_qa_2 = audit_media_metrics(mp4_path, stats, ffmpeg_bin, mode=storyboard.mode)
            qa_sheet_2 = pathlib.Path(stats.get("qa_sheet_path") or (mp4_path.parent / "qa_sheet.jpg"))
            vision_qa_2 = audit_contact_sheet_vision(qa_sheet_2, storyboard)

            combined_blocking = (
                list(rules_res_2["blocking"]) + list(media_qa_2["blocking"]) + list(vision_qa_2["blocking_issues"])
            )
            combined_warnings = (
                list(rules_res_2["warnings"]) + list(media_qa_2["warnings"]) + list(vision_qa_2["minor_notes"])
            )
            score = vision_qa_2.get("score")
            score_txt = f" ({score}/10)" if score is not None else ""
            if combined_blocking:
                reporter.update("qa_fix", "warn", f"2ᵉ rendu OK{score_txt}, {len(combined_blocking)} alerte restante")
            else:
                reporter.update("qa_fix", "done", f"Corrigé & validé{score_txt} ({stats['duration_sec']}s)")
        except Exception as exc:
            reporter.update("qa_fix", "warn", f"Auto-fix ignoré ({str(exc)[:60]})")
    else:
        db_txt = f", {media_qa['mean_volume_db']:.1f} dB" if media_qa.get("mean_volume_db") is not None else ""
        if vision_qa.get("available"):
            score_txt = f"{score}/10" if score is not None else "OK"
            reporter.update("vision_qa", "done", f"Validé {score_txt}{db_txt}")
        else:
            reporter.update("vision_qa", "warn", f"Audio OK{db_txt} (Vision indisponible)")

    qa_summary = {
        "passed": len(combined_blocking) == 0,
        "score": score,
        "auto_retried": auto_retried,
        "auto_fixed": rules_res.get("auto_fixed") or [],
        "blocking": combined_blocking,
        "warnings": combined_warnings,
        "mean_volume_db": media_qa.get("mean_volume_db"),
    }
    return storyboard, stats, qa_summary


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


def _fetch_worker_brief(brief_id: str) -> dict[str, Any]:
    token = _worker_bearer()
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    resp = requests.get(f"{_brief_api_url()}/{brief_id}", headers=headers, timeout=30)
    resp.raise_for_status()
    return resp.json()


def _notify_worker_last_video(storyboard: VideoStoryboard) -> None:
    token = _worker_bearer()
    if not token:
        return
    try:
        requests.post(
            f"{_brief_api_url()}/last-video",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={
                "video_id": storyboard.video_id,
                "mode": storyboard.mode,
                "title": storyboard.social.title,
            },
            timeout=15,
        )
    except Exception as exc:
        print(f"[cli] last-video notify skipped: {exc}", flush=True)


def _extract_docx_text(docx_path: pathlib.Path) -> str:
    """Extract readable paragraph text from a .docx archive using stdlib zipfile + XML."""
    import xml.etree.ElementTree as ET
    import zipfile

    with zipfile.ZipFile(docx_path, "r") as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    paragraphs: list[str] = []
    for p in root.iter():
        if p.tag.endswith("}p"):
            chunks = [el.text for el in p.iter() if el.tag.endswith("}t") and el.text]
            line = "".join(chunks).strip()
            if line:
                paragraphs.append(line)
    return "\n".join(paragraphs).strip()


def purge_work_dir(work_dir: pathlib.Path) -> None:
    """Remove any leftover media, PDFs, or HTML artifacts from a previous local run."""
    if not work_dir.exists():
        return
    for sub in ("user_assets", "user_docs", "media", "media3d"):
        shutil.rmtree(work_dir / sub, ignore_errors=True)
    for pattern in (
        "user_media.*",
        "rush_input.*",
        "topic_voice_*.*",
        "composition_*.html",
        "concept.html",
        "silent.mp4",
        "mix.wav",
    ):
        for p in work_dir.glob(pattern):
            try:
                p.unlink()
            except OSError:
                pass


def cmd_generate(args: argparse.Namespace) -> None:
    brand = _load_json(BRAND_PATH, {})
    topics_cfg = _load_json(TOPICS_PATH, {"priority_queue": [], "concept_bank": []})
    history = _load_json(HISTORY_PATH, {"videos": []})

    topic_txt = str(getattr(args, "topic", "") or "").strip()
    brief_id = str(getattr(args, "brief_id", "") or "").strip()
    brief: dict[str, Any] = _fetch_worker_brief(brief_id) if brief_id else {}
    if brief:
        brief_topic = str(brief.get("topic") or "").strip()
        if brief_topic and not topic_txt:
            topic_txt = brief_topic
        elif not topic_txt and brief.get("user_script"):
            topic_txt = str(brief["user_script"]).strip().splitlines()[0][:160]

    reporter = TelegramStepReporter(mode=args.mode, action="generate", topic_hint=topic_txt)
    reporter.start("storyboard", "Préparation média & écriture scénario…")

    try:
        purge_work_dir(WORK_DIR)
        WORK_DIR.mkdir(parents=True, exist_ok=True)
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        context_assets: dict[str, Any] = {}
        aspect = str(getattr(args, "aspect", "") or brief.get("aspect") or "").strip()
        if aspect in ("9:16", "16:9"):
            context_assets["aspect_ratio"] = aspect

        if brief.get("user_script"):
            raw_us = str(brief["user_script"]).strip()
            import re as _re

            if not (
                brief.get("script_docs")
                and _re.fullmatch(r"\[.*(?:pdf|document|extrait|script|fichier).*\]", raw_us, _re.IGNORECASE)
            ):
                context_assets["user_script"] = raw_us
        if brief.get("creative_notes"):
            context_assets["creative_notes"] = str(brief["creative_notes"]).strip()
        if brief.get("reference_spec"):
            context_assets["reference_spec"] = brief["reference_spec"]

        raw_docs = list(brief.get("script_docs") or [])
        if raw_docs:
            docs_dir = WORK_DIR / "user_docs"
            docs_dir.mkdir(parents=True, exist_ok=True)
            user_pdfs: list[dict[str, Any]] = []
            extracted_texts: list[str] = []
            for idx, doc_item in enumerate(raw_docs[:4], 1):
                fid = str(doc_item.get("file_id") or "").strip()
                if not fid:
                    continue
                fname = str(doc_item.get("filename") or f"script_{idx}.pdf").strip()
                ext_guess = pathlib.Path(fname).suffix.lower() or ".pdf"
                local_doc = download_file(
                    fid,
                    docs_dir / f"doc_{idx:02d}{ext_guess}",
                    max_mb=20,
                    preserve_ext=True,
                )
                suffix = local_doc.suffix.lower()
                if suffix in (".txt", ".md"):
                    txt_val = local_doc.read_text(encoding="utf-8", errors="replace").strip()
                    if txt_val:
                        extracted_texts.append(f"[{fname}]\n{txt_val}")
                elif suffix == ".docx":
                    docx_val = _extract_docx_text(local_doc)
                    if docx_val:
                        extracted_texts.append(f"[{fname}]\n{docx_val}")
                elif suffix == ".pdf":
                    user_pdfs.append(
                        {
                            "index": len(user_pdfs) + 1,
                            "path": str(local_doc),
                            "filename": fname,
                            "mime": "application/pdf",
                        }
                    )
            if extracted_texts:
                prev_script = str(context_assets.get("user_script") or "").strip()
                merged_txt = "\n\n".join(extracted_texts)
                context_assets["user_script"] = f"{prev_script}\n\n{merged_txt}".strip() if prev_script else merged_txt
            if user_pdfs:
                context_assets["user_pdfs"] = user_pdfs
            if not topic_txt:
                first_name = pathlib.Path(str(raw_docs[0].get("filename") or "Script PDF")).stem
                topic_txt = first_name[:120]
                reporter.set_topic(topic_txt)

        voice_fids: list[str] = list(brief.get("voice_file_ids") or [])
        single_voice = str(getattr(args, "voice_file_id", "") or "").strip()
        if single_voice and single_voice not in voice_fids:
            voice_fids.append(single_voice)

        voice_notes: list[str] = []
        for idx, vfid in enumerate(voice_fids, 1):
            vp = WORK_DIR / f"topic_voice_{idx}.ogg"
            download_file(vfid, vp)
            transcribed = transcribe_telegram_voice(vp)
            if transcribed:
                voice_notes.append(transcribed)
        if voice_notes:
            joined_voice = "\n".join(voice_notes)
            topic_txt = f"{topic_txt}\n{joined_voice}".strip() if topic_txt else joined_voice
            if context_assets.get("user_script"):
                context_assets["creative_notes"] = (
                    f"{context_assets.get('creative_notes', '')}\n[Note vocale] : {joined_voice}".strip()
                )
            reporter.set_topic(topic_txt)

        user_screenshots: list[dict[str, Any]] = []
        user_icons: list[dict[str, Any]] = []
        raw_assets = list(brief.get("assets") or [])
        if raw_assets:
            from PIL import Image

            assets_dir = WORK_DIR / "user_assets"
            assets_dir.mkdir(parents=True, exist_ok=True)
            for idx, item in enumerate(raw_assets[:16], 1):
                fid = str(item.get("file_id") or "").strip()
                if not fid:
                    continue
                kind = "icon" if item.get("kind") == "icon" else "screenshot"
                local_path = download_file(
                    fid,
                    assets_dir / f"asset_{idx:02d}.jpg",
                    preserve_ext=True,
                )
                if kind != "icon":
                    try:
                        with Image.open(local_path) as im:
                            w, h = im.size
                        if w > 0 and h > 0 and max(w, h) <= 640 and 0.85 <= (w / h) <= 1.18:
                            kind = "icon"
                    except Exception:
                        pass
                entry = {
                    "index": len(user_icons) + 1 if kind == "icon" else len(user_screenshots) + 1,
                    "path": str(local_path),
                    "caption": str(item.get("caption") or "").strip(),
                    "filename": str(item.get("filename") or local_path.name),
                    "kind": kind,
                }
                if kind == "icon":
                    user_icons.append(entry)
                else:
                    user_screenshots.append(entry)
            if user_screenshots:
                context_assets["user_screenshots"] = user_screenshots
                context_assets["user_media_path"] = user_screenshots[0]["path"]
            if user_icons:
                context_assets["user_icons"] = user_icons
                if "user_media_path" not in context_assets:
                    context_assets["user_media_path"] = user_icons[0]["path"]

        media_fid = str(getattr(args, "media_file_id", "") or "").strip()
        if media_fid and "user_media_path" not in context_assets:
            mp = download_file(media_fid, WORK_DIR / "user_media.jpg", preserve_ext=True)
            context_assets["user_media_path"] = str(mp)
            context_assets["media_file_id"] = media_fid
            context_assets["user_screenshots"] = [{"index": 1, "path": str(mp), "caption": "", "filename": mp.name}]

        rush_fid = str(getattr(args, "rush_file_id", "") or brief.get("rush_file_id") or "").strip()
        rush_url = str(getattr(args, "rush_url", "") or brief.get("rush_url") or "").strip()
        if rush_fid:
            rp = WORK_DIR / "rush_input.mp4"
            download_file(rush_fid, rp, max_mb=25)
            context_assets["rush_local_path"] = str(rp)
            context_assets["rush_file_id"] = rush_fid
        elif rush_url:
            from automation.html_utils import download_url_file

            rp = WORK_DIR / "rush_input.mp4"
            download_url_file(rush_url, rp, max_mb=250)
            context_assets["rush_local_path"] = str(rp)
            context_assets["rush_url"] = rush_url

        if args.mode == "montage" and "rush_local_path" not in context_assets:
            raise RuntimeError("Aucune vidéo brute reçue pour le format 'montage'.")

        storyboard, topic_id = generate_storyboard(
            mode=args.mode,
            brand=brand,
            topics_cfg=topics_cfg,
            history=history,
            topic_override=topic_txt or None,
            context_assets=context_assets,
        )
        reporter.set_topic(storyboard.topic)
        reporter.update("storyboard", "done", f"{storyboard.topic} ({len(storyboard.scenes)} scènes)")

        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        sb_path = OUTPUT_DIR / "storyboard.json"
        mp4_path = OUTPUT_DIR / "video.mp4"
        meta_path = OUTPUT_DIR / "meta.json"

        storyboard, stats, qa_summary = _render_with_qa_loop(
            storyboard=storyboard,
            brand=brand,
            sb_path=sb_path,
            mp4_path=mp4_path,
            reporter=reporter,
        )

        reporter.update("publish_bot", "running", "Upload GitHub Releases & envoi…")
        meta = {
            "video_id": storyboard.video_id,
            "release_tag": f"video-{storyboard.video_id}",
            "title": storyboard.social.title,
            "mode": storyboard.mode,
            "version": storyboard.version,
            "stats": stats,
            "qa": qa_summary,
            "telegram_reporter_state": reporter.to_dict(),
        }
        _save_json(meta_path, meta)

        _upsert_history(
            history,
            storyboard,
            status="pending_approval",
            topic_id=topic_id,
            extra={"stats": stats, "qa": qa_summary},
        )
        _save_json(HISTORY_PATH, history)

        if args.send_telegram:
            send_video_for_approval(mp4_path, storyboard, render_stats=stats, qa_report=qa_summary)
            reporter.update("publish_bot", "done", "Vidéo prête et envoyée ci-dessous")
            _notify_worker_last_video(storyboard)

        print(json.dumps(meta, ensure_ascii=False))
    except Exception as exc:
        reporter.mark_active_error(str(exc))
        raise


def cmd_notify(args: argparse.Namespace) -> None:
    sb_path = pathlib.Path(args.storyboard)
    mp4_path = pathlib.Path(args.video)
    meta_path = OUTPUT_DIR / "meta.json"
    storyboard = VideoStoryboard.model_validate_json(sb_path.read_text(encoding="utf-8"))
    meta = _load_json(meta_path, {})
    stats = meta.get("stats")
    qa_report = meta.get("qa")
    fb_applied = args.feedback_applied or meta.get("feedback_applied") or None

    send_video_for_approval(
        mp4_path,
        storyboard,
        render_stats=stats,
        feedback_applied=fb_applied,
        qa_report=qa_report,
    )

    rep_state = meta.get("telegram_reporter_state")
    if isinstance(rep_state, dict):
        reporter = TelegramStepReporter.from_state(rep_state)
        reporter.update("publish_bot", "done", "Archivé & vidéo envoyée ci-dessous")
    _notify_worker_last_video(storyboard)

    print(f"Telegram notification sent for {storyboard.video_id}")


def cmd_revise(args: argparse.Namespace) -> None:
    brand = _load_json(BRAND_PATH, {})
    history = _load_json(HISTORY_PATH, {"videos": []})
    sb_path = pathlib.Path(args.storyboard)
    mp4_path = pathlib.Path(args.video)
    storyboard = VideoStoryboard.model_validate_json(sb_path.read_text(encoding="utf-8"))

    reporter = TelegramStepReporter(mode=storyboard.mode, action="revise", topic_hint=storyboard.topic)
    reporter.start("storyboard", "Lecture du retour & réécriture JSON…")

    try:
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
        reporter.update("storyboard", "done", f"v{updated_sb.version} prête ({len(updated_sb.scenes)} scènes)")

        updated_sb, stats, qa_summary = _render_with_qa_loop(
            storyboard=updated_sb,
            brand=brand,
            sb_path=sb_path,
            mp4_path=mp4_path,
            reporter=reporter,
        )

        reporter.update("publish_bot", "running", "Upload GitHub Releases & envoi…")
        meta = {
            "video_id": updated_sb.video_id,
            "release_tag": f"video-{updated_sb.video_id}",
            "title": updated_sb.social.title,
            "mode": updated_sb.mode,
            "version": updated_sb.version,
            "stats": stats,
            "qa": qa_summary,
            "feedback_applied": effective_feedback,
            "telegram_reporter_state": reporter.to_dict(),
        }
        _save_json(OUTPUT_DIR / "meta.json", meta)

        _upsert_history(
            history,
            updated_sb,
            status="pending_approval",
            extra={"stats": stats, "qa": qa_summary, "last_feedback": effective_feedback},
        )
        _save_json(HISTORY_PATH, history)

        if args.send_telegram:
            send_video_for_approval(
                mp4_path,
                updated_sb,
                render_stats=stats,
                feedback_applied=effective_feedback,
                qa_report=qa_summary,
            )
            reporter.update("publish_bot", "done", f"v{updated_sb.version} envoyée ci-dessous")

        print(json.dumps(meta, ensure_ascii=False))
    except Exception as exc:
        reporter.mark_active_error(str(exc))
        raise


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


def cmd_analyze_reference(args: argparse.Namespace) -> None:
    from automation.reference_analyzer import run_reference_analysis

    res = run_reference_analysis(
        brief_id=str(getattr(args, "brief_id", "") or "").strip(),
        rush_file_id=str(getattr(args, "rush_file_id", "") or "").strip(),
        rush_url=str(getattr(args, "rush_url", "") or "").strip(),
        instructions=str(getattr(args, "instructions", "") or "").strip(),
    )
    print(json.dumps(res, ensure_ascii=False))


def cmd_render_local(args: argparse.Namespace) -> None:
    brand = _load_json(BRAND_PATH, {})
    sb_path = pathlib.Path(args.storyboard)
    out_mp4 = pathlib.Path(args.out)
    storyboard = VideoStoryboard.model_validate_json(sb_path.read_text(encoding="utf-8"))
    rules_res = audit_storyboard_rules(storyboard, brand)
    print(json.dumps({"rules_qa": rules_res}, ensure_ascii=False))
    stats = render_video(storyboard, brand, WORK_DIR, out_mp4)
    print(json.dumps(stats, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser(description="Actu Tech / IA & Cybersécurité Cloud Video CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_gen = sub.add_parser("generate")
    p_gen.add_argument(
        "--mode",
        choices=["news", "concept", "chibi", "story3d", "pop", "docu", "saas", "montage"],
        required=True,
    )
    p_gen.add_argument("--topic", default="")
    p_gen.add_argument("--brief-id", default="")
    p_gen.add_argument("--media-file-id", default="")
    p_gen.add_argument("--rush-file-id", default="")
    p_gen.add_argument("--rush-url", default="")
    p_gen.add_argument("--voice-file-id", default="")
    p_gen.add_argument("--aspect", choices=["", "9:16", "16:9"], default="")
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

    p_ref = sub.add_parser("analyze-reference")
    p_ref.add_argument("--brief-id", default="")
    p_ref.add_argument("--rush-file-id", default="")
    p_ref.add_argument("--rush-url", default="")
    p_ref.add_argument("--instructions", default="")
    p_ref.set_defaults(func=cmd_analyze_reference)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
