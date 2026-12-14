"""Multi-platform publisher using free official APIs (YouTube Shorts, Facebook Reels, Instagram Reels, TikTok)."""

from __future__ import annotations

import html
import os
import pathlib
import time
from typing import Any

import requests
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from automation.schema import VideoStoryboard


def _build_full_caption(storyboard: VideoStoryboard) -> str:
    tags = " ".join(storyboard.social.hashtags)
    base = storyboard.social.caption.strip()
    return f"{base}\n\n{tags}".strip() if tags else base


def publish_youtube(video_path: pathlib.Path, storyboard: VideoStoryboard) -> dict[str, Any]:
    """Upload vertical video as YouTube Short via YouTube Data API v3."""
    cid = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    csec = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    rtok = os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip()
    if not (cid and csec and rtok):
        return {"status": "skipped", "reason": "Secrets YouTube non configurés"}

    creds = Credentials(
        token=None,
        refresh_token=rtok,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=cid,
        client_secret=csec,
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
    )
    creds.refresh(Request())
    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)

    title = storyboard.social.title.strip()
    if "#shorts" not in title.lower():
        if len(title) <= 92:
            title = f"{title} #Shorts"
        else:
            title = title[:92].rstrip() + " #Shorts"

    privacy = os.environ.get("YOUTUBE_PRIVACY", "public").strip() or "public"
    description = _build_full_caption(storyboard)
    if "#shorts" not in description.lower():
        description = f"{description}\n#Shorts"

    tags = [t.lstrip("#") for t in storyboard.social.hashtags][:12]
    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:4900],
            "tags": tags,
            "categoryId": "28",  # Science & Technology
            "defaultLanguage": "fr",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(str(video_path), chunksize=4 * 1024 * 1024, resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        _, response = request.next_chunk()

    vid_id = response.get("id", "")
    return {
        "status": "published",
        "id": vid_id,
        "url": f"https://youtube.com/shorts/{vid_id}" if vid_id else "",
    }


def publish_facebook_reels(video_path: pathlib.Path, storyboard: VideoStoryboard) -> dict[str, Any]:
    """Publish Reel to a Facebook Page via Meta Graph API v21.0 (3-step upload)."""
    page_id = os.environ.get("META_PAGE_ID", "").strip()
    token = os.environ.get("META_PAGE_ACCESS_TOKEN", "").strip()
    if not (page_id and token):
        return {"status": "skipped", "reason": "Secrets Facebook Page non configurés"}

    base_url = f"https://graph.facebook.com/v21.0/{page_id}/video_reels"
    start_resp = requests.post(
        base_url,
        data={"upload_phase": "start", "access_token": token},
        timeout=30,
    )
    start_resp.raise_for_status()
    start_data = start_resp.json()
    fb_video_id = start_data["video_id"]
    upload_url = start_data.get("upload_url") or f"https://rupload.facebook.com/video-upload/v21.0/{fb_video_id}"

    file_size = video_path.stat().st_size
    with open(video_path, "rb") as fh:
        up_resp = requests.post(
            upload_url,
            headers={
                "Authorization": f"OAuth {token}",
                "offset": "0",
                "file_size": str(file_size),
                "Content-Type": "application/octet-stream",
            },
            data=fh,
            timeout=180,
        )
    up_resp.raise_for_status()

    finish_resp = requests.post(
        base_url,
        data={
            "upload_phase": "finish",
            "video_id": fb_video_id,
            "video_state": "PUBLISHED",
            "description": _build_full_caption(storyboard)[:2000],
            "access_token": token,
        },
        timeout=60,
    )
    finish_resp.raise_for_status()
    return {
        "status": "published",
        "id": fb_video_id,
        "url": f"https://www.facebook.com/reel/{fb_video_id}",
    }


def publish_instagram_reels(public_video_url: str | None, storyboard: VideoStoryboard) -> dict[str, Any]:
    """Publish Reel to an Instagram Professional account via Meta Graph API v21.0."""
    ig_user_id = os.environ.get("META_IG_USER_ID", "").strip()
    token = os.environ.get("META_PAGE_ACCESS_TOKEN", "").strip()
    if not (ig_user_id and token):
        return {"status": "skipped", "reason": "Secrets Instagram non configurés"}
    if not public_video_url:
        return {"status": "skipped", "reason": "URL publique MP4 absente (nécessaire pour Instagram Graph API)"}

    create_resp = requests.post(
        f"https://graph.facebook.com/v21.0/{ig_user_id}/media",
        data={
            "media_type": "REELS",
            "video_url": public_video_url,
            "caption": _build_full_caption(storyboard)[:2200],
            "share_to_feed": "true",
            "access_token": token,
        },
        timeout=60,
    )
    create_resp.raise_for_status()
    creation_id = create_resp.json()["id"]

    # Poll container status until FINISHED
    for _ in range(36):
        time.sleep(5)
        st_resp = requests.get(
            f"https://graph.facebook.com/v21.0/{creation_id}",
            params={"fields": "status_code,status", "access_token": token},
            timeout=30,
        )
        st_resp.raise_for_status()
        st_data = st_resp.json()
        code = st_data.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram media container failed: {st_data}")
    else:
        raise TimeoutError("Instagram media container processing timed out after 180s.")

    pub_resp = requests.post(
        f"https://graph.facebook.com/v21.0/{ig_user_id}/media_publish",
        data={"creation_id": creation_id, "access_token": token},
        timeout=60,
    )
    pub_resp.raise_for_status()
    media_id = pub_resp.json().get("id", creation_id)
    return {
        "status": "published",
        "id": media_id,
    }


def _worker_brief_url() -> str:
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


def _load_kv_tiktok_refresh_token() -> str:
    token = _worker_bearer()
    if not token:
        return ""
    try:
        resp = requests.get(
            f"{_worker_brief_url()}/tiktok-token",
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
        )
        if resp.ok:
            return str(resp.json().get("refresh_token") or "").strip()
    except Exception:
        pass
    return ""


def _save_kv_tiktok_refresh_token(new_rt: str) -> None:
    token = _worker_bearer()
    if not token or not new_rt.strip():
        return
    try:
        requests.post(
            f"{_worker_brief_url()}/tiktok-token",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"refresh_token": new_rt.strip()},
            timeout=10,
        )
    except Exception as exc:
        print(f"[publish] failed to persist rotated TikTok refresh token to KV: {exc}", flush=True)


def _refresh_tiktok_token_if_needed() -> str:
    access_token = os.environ.get("TIKTOK_ACCESS_TOKEN", "").strip()
    client_key = os.environ.get("TIKTOK_CLIENT_KEY", "").strip()
    client_secret = os.environ.get("TIKTOK_CLIENT_SECRET", "").strip()
    refresh_token = _load_kv_tiktok_refresh_token() or os.environ.get("TIKTOK_REFRESH_TOKEN", "").strip()

    if client_key and client_secret and refresh_token:
        resp = requests.post(
            "https://open.tiktokapis.com/v2/oauth/token/",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "client_key": client_key,
                "client_secret": client_secret,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
            timeout=30,
        )
        try:
            data = resp.json()
        except Exception:
            data = {}
        if resp.ok and data.get("access_token"):
            new_rt = str(data.get("refresh_token") or "").strip()
            if new_rt and new_rt != refresh_token:
                _save_kv_tiktok_refresh_token(new_rt)
            return str(data["access_token"])
        err_code = data.get("error") or resp.status_code
        err_desc = data.get("error_description") or data.get("message") or resp.text[:160]
        raise RuntimeError(f"TikTok OAuth ({err_code}): {err_desc}")
    return access_token


def _poll_tiktok_publish_status(
    token: str,
    publish_id: str,
    timeout_sec: int = 60,
    interval_sec: int = 4,
) -> dict[str, Any]:
    """Poll TikTok publish status/fetch until a terminal state or timeout."""
    deadline = time.monotonic() + max(0, timeout_sec)
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=UTF-8",
    }
    last_data: dict[str, Any] = {}
    while True:
        try:
            resp = requests.post(
                "https://open.tiktokapis.com/v2/post/publish/status/fetch/",
                headers=headers,
                json={"publish_id": publish_id},
                timeout=20,
            )
            if resp.ok:
                payload = resp.json()
                data = payload.get("data") or {}
                if isinstance(data, dict) and data:
                    last_data = data
                    st = str(data.get("status") or "").upper()
                    if st in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE", "FAILED"):
                        return last_data
        except Exception:
            pass
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return last_data
        time.sleep(min(interval_sec, max(0.0, remaining)))


def publish_tiktok(video_path: pathlib.Path, storyboard: VideoStoryboard) -> dict[str, Any]:
    """Upload video to TikTok via Content Posting API v2 (inbox draft by default, or direct)."""
    token = _refresh_tiktok_token_if_needed()
    if not token:
        return {"status": "skipped", "reason": "Secrets TikTok non configurés"}

    mode = (os.environ.get("TIKTOK_PUBLISH_MODE", "inbox") or "inbox").strip().lower()
    file_size = video_path.stat().st_size
    if file_size <= 64 * 1024 * 1024:
        chunk_size = file_size
        total_chunks = 1
    else:
        chunk_size = 10 * 1024 * 1024
        total_chunks = max(1, file_size // chunk_size)

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=UTF-8",
    }

    privacy_level = ""
    if mode == "direct":
        endpoint = "https://open.tiktokapis.com/v2/post/publish/video/init/"
        is_sandbox = os.environ.get("TIKTOK_CLIENT_KEY", "").strip().startswith("sb")
        default_privacy = "SELF_ONLY" if is_sandbox else "PUBLIC_TO_EVERYONE"
        privacy_level = (os.environ.get("TIKTOK_PRIVACY_LEVEL", "") or default_privacy).strip()
        payload: dict[str, Any] = {
            "post_info": {
                "title": _build_full_caption(storyboard)[:2100],
                "privacy_level": privacy_level,
                "disable_duet": False,
                "disable_comment": False,
                "disable_stitch": False,
            },
            "source_info": {
                "source": "FILE_UPLOAD",
                "video_size": file_size,
                "chunk_size": chunk_size,
                "total_chunk_count": total_chunks,
            },
        }
    else:
        endpoint = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
        payload = {
            "source_info": {
                "source": "FILE_UPLOAD",
                "video_size": file_size,
                "chunk_size": chunk_size,
                "total_chunk_count": total_chunks,
            }
        }

    init_resp = requests.post(endpoint, headers=headers, json=payload, timeout=30)
    try:
        init_json = init_resp.json()
    except Exception:
        init_json = {}
    err = init_json.get("error", {}) if isinstance(init_json, dict) else {}
    err_code = str(err.get("code") or "")
    if err_code and err_code != "ok":
        err_msg = str(err.get("message") or "")
        if err_code == "unaudited_client_can_only_post_to_private_accounts":
            raise RuntimeError(
                "TikTok Sandbox Direct Post exige que le compte TikTok lui-même soit en mode Privé "
                "(Paramètres → Confidentialité → Compte privé) tant que l'app n'est pas auditée."
            )
        raise RuntimeError(f"TikTok init error ({err_code}): {err_msg}")
    init_resp.raise_for_status()

    data = init_json["data"]
    upload_url = data["upload_url"]
    publish_id = data.get("publish_id", "")

    with open(video_path, "rb") as fh:
        offset = 0
        for idx in range(total_chunks):
            read_size = (file_size - offset) if idx == total_chunks - 1 else chunk_size
            chunk = fh.read(read_size)
            end = offset + len(chunk) - 1
            put_resp = requests.put(
                upload_url,
                headers={
                    "Content-Range": f"bytes {offset}-{end}/{file_size}",
                    "Content-Length": str(len(chunk)),
                    "Content-Type": "video/mp4",
                },
                data=chunk,
                timeout=180,
            )
            put_resp.raise_for_status()
            offset += len(chunk)

    poll_timeout = int(os.environ.get("TIKTOK_STATUS_POLL_SECONDS", "60") or "60")
    status_data = (
        _poll_tiktok_publish_status(token, publish_id, timeout_sec=poll_timeout, interval_sec=4)
        if publish_id
        else {}
    )
    tk_status = str(status_data.get("status") or "").upper()
    if tk_status == "FAILED":
        fail_reason = str(status_data.get("fail_reason") or "raison inconnue")
        raise RuntimeError(f"TikTok FAILED ({fail_reason})")
    if tk_status == "PUBLISH_COMPLETE":
        return {
            "status": "published",
            "id": publish_id,
            "tiktok_status": tk_status,
            "mode": mode,
            "privacy_level": privacy_level if mode == "direct" else "",
            "post_ids": status_data.get("publicaly_available_post_id") or [],
        }
    if tk_status == "SEND_TO_USER_INBOX":
        return {
            "status": "draft_inbox",
            "id": publish_id,
            "tiktok_status": tk_status,
            "mode": mode,
        }
    return {
        "status": "processing_tiktok",
        "id": publish_id,
        "tiktok_status": tk_status or "PROCESSING_UPLOAD",
        "uploaded_bytes": int(status_data.get("uploaded_bytes") or file_size),
        "file_size": file_size,
        "mode": mode,
    }


def publish_all(
    video_path: pathlib.Path,
    storyboard: VideoStoryboard,
    public_video_url: str | None = None,
    platforms: list[str] | None = None,
    already_published: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Attempt publishing across requested platforms with anti-duplicate guard for already-published ones."""
    runners = {
        "youtube": lambda: publish_youtube(video_path, storyboard),
        "facebook": lambda: publish_facebook_reels(video_path, storyboard),
        "instagram": lambda: publish_instagram_reels(public_video_url, storyboard),
        "tiktok": lambda: publish_tiktok(video_path, storyboard),
    }
    requested = [p.strip().lower() for p in (platforms or []) if p.strip()]
    already = already_published or {}
    results: dict[str, dict[str, Any]] = {}
    for name, fn in runners.items():
        if requested and name not in requested:
            continue
        prev = already.get(name) if isinstance(already.get(name), dict) else {}
        if not requested and prev.get("status") == "published":
            results[name] = {
                "status": "skipped",
                "reason": "Déjà publié (anti-doublon)",
                "url": str(prev.get("url") or ""),
            }
            continue
        try:
            results[name] = fn()
        except Exception as exc:
            results[name] = {"status": "error", "reason": str(exc)[:300]}
    return results


def format_publish_report_html(storyboard: VideoStoryboard, results: dict[str, dict[str, Any]]) -> str:
    """Format a readable French Telegram summary of the multi-network publish attempt."""
    labels = {
        "youtube": "YouTube Shorts",
        "facebook": "Facebook Reels",
        "instagram": "Instagram Reels",
        "tiktok": "TikTok",
    }
    lines = [
        f"🚀 <b>Rapport de publication — v{storyboard.version}</b>",
        f"🎬 {html.escape(storyboard.social.title)}",
        f"<code>[VID:{html.escape(storyboard.video_id)}]</code>\n",
    ]
    for key in ("youtube", "facebook", "instagram", "tiktok"):
        if key not in results:
            continue
        res = results.get(key, {"status": "skipped", "reason": "non exécuté"})
        st = res.get("status")
        lbl = labels[key]
        if st == "published":
            if key == "tiktok" and res.get("privacy_level") == "SELF_ONLY":
                lines.append(
                    f"✅ <b>{lbl}</b> : Publié directement sur ton profil en <b>Privé 🔒</b> "
                    "(onglet cadenas de ton profil TikTok — passe-la en Public en 2 clics)."
                )
            else:
                url = res.get("url")
                extra = f' — <a href="{html.escape(url)}">Voir</a>' if url else ""
                lines.append(f"✅ <b>{lbl}</b> : Publié{extra}")
        elif st == "draft_inbox":
            lines.append(
                f"📥 <b>{lbl}</b> : Traitement TikTok confirmé (<code>SEND_TO_USER_INBOX</code>) → ouvre "
                "<b>Boîte de réception → Notifications système</b> dans l'app TikTok du compte Sandbox "
                "(pas dans Profil → Brouillons)."
            )
        elif st == "processing_tiktok":
            tk_st = html.escape(str(res.get("tiktok_status") or "PROCESSING_UPLOAD"))
            lines.append(
                f"⏳ <b>{lbl}</b> : Vidéo bien reçue à 100 % par TikTok, mais toujours en file de traitement "
                f"(<code>{tk_st}</code>) côté TikTok Sandbox — la notification <b>Boîte de réception → Notifications système</b> "
                "n'apparaîtra qu'une fois le traitement TikTok terminé (parfois 15–60 min en Sandbox ; max 5 brouillons en attente)."
            )
        elif st == "skipped":
            lines.append(f"⏭️ <b>{lbl}</b> : Ignoré ({html.escape(str(res.get('reason', '')))})")
        else:
            lines.append(f"❌ <b>{lbl}</b> : Erreur — {html.escape(str(res.get('reason', 'inconnue')))}")
    return "\n".join(lines)
