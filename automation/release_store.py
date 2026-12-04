"""GitHub Releases asset storage and history sync helper for CircleCI jobs."""

from __future__ import annotations

import argparse
import base64
import mimetypes
import os
import pathlib
from typing import Any

API_BASE = "https://api.github.com"
UPLOADS_BASE = "https://uploads.github.com"
REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _resolve_repo() -> str:
    explicit = os.environ.get("GITHUB_REPO", "").strip()
    if explicit:
        return explicit
    owner = os.environ.get("CIRCLE_PROJECT_USERNAME", "").strip()
    name = os.environ.get("CIRCLE_PROJECT_REPONAME", "").strip()
    if owner and name:
        return f"{owner}/{name}"
    raise RuntimeError(
        "Impossible de déterminer le dépôt GitHub (GITHUB_REPO ou CIRCLE_PROJECT_USERNAME/REPONAME)."
    )


def _token() -> str:
    tok = os.environ.get("GITHUB_PAT", "").strip() or os.environ.get("GH_TOKEN", "").strip()
    if not tok:
        raise RuntimeError("Variable GITHUB_PAT manquante.")
    return tok


def _headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    hdrs = {
        "Authorization": f"Bearer {_token()}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "actu-tech-release-store",
    }
    if extra:
        hdrs.update(extra)
    return hdrs


def _content_type(path: pathlib.Path) -> str:
    ext = path.suffix.lower()
    if ext == ".mp4":
        return "video/mp4"
    if ext == ".json":
        return "application/json"
    if ext == ".png":
        return "image/png"
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def _get_or_create_release(repo: str, tag: str, title: str, notes: str) -> dict[str, Any]:
    import requests

    url = f"{API_BASE}/repos/{repo}/releases/tags/{tag}"
    resp = requests.get(url, headers=_headers(), timeout=30)
    if resp.status_code == 200:
        return resp.json()
    if resp.status_code != 404:
        raise RuntimeError(f"GitHub GET release {tag} échoué ({resp.status_code}): {resp.text[:300]}")

    create_resp = requests.post(
        f"{API_BASE}/repos/{repo}/releases",
        headers=_headers(),
        json={
            "tag_name": tag,
            "name": title or tag,
            "body": notes or "",
            "draft": False,
            "prerelease": False,
        },
        timeout=30,
    )
    if not create_resp.ok:
        raise RuntimeError(
            f"GitHub create release {tag} échoué ({create_resp.status_code}): {create_resp.text[:300]}"
        )
    return create_resp.json()


def cmd_upload(args: argparse.Namespace) -> None:
    import requests

    repo = _resolve_repo()
    files = [pathlib.Path(p) for p in args.files if pathlib.Path(p).is_file()]
    if not files:
        raise RuntimeError("Aucun fichier existant à téléverser.")

    release = _get_or_create_release(repo, args.tag, args.title or args.tag, args.notes or "")
    existing_assets = {a["name"]: a["id"] for a in release.get("assets", [])}
    release_id = release["id"]

    for file_path in files:
        asset_name = file_path.name
        if asset_name in existing_assets:
            del_resp = requests.delete(
                f"{API_BASE}/repos/{repo}/releases/assets/{existing_assets[asset_name]}",
                headers=_headers(),
                timeout=30,
            )
            if not del_resp.ok and del_resp.status_code != 404:
                raise RuntimeError(
                    f"Suppression ancien asset {asset_name} échouée ({del_resp.status_code}): {del_resp.text[:200]}"
                )

        upload_url = f"{UPLOADS_BASE}/repos/{repo}/releases/{release_id}/assets"
        with open(file_path, "rb") as fh:
            up_resp = requests.post(
                upload_url,
                headers=_headers({"Content-Type": _content_type(file_path)}),
                params={"name": asset_name},
                data=fh,
                timeout=300,
            )
        if not up_resp.ok:
            raise RuntimeError(
                f"Upload {asset_name} échoué ({up_resp.status_code}): {up_resp.text[:300]}"
            )
        print(f"Uploaded {asset_name} -> {up_resp.json().get('browser_download_url', '')}")


def cmd_download(args: argparse.Namespace) -> None:
    import requests

    repo = _resolve_repo()
    out_dir = pathlib.Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    resp = requests.get(
        f"{API_BASE}/repos/{repo}/releases/tags/{args.tag}",
        headers=_headers(),
        timeout=30,
    )
    if not resp.ok:
        raise RuntimeError(f"Release {args.tag} introuvable ({resp.status_code}): {resp.text[:300]}")

    assets = {a["name"]: a for a in resp.json().get("assets", [])}
    for name in args.files:
        asset = assets.get(name)
        if not asset:
            raise FileNotFoundError(f"Asset {name!r} absent de la release {args.tag}.")
        dl_url = asset.get("url") or asset["browser_download_url"]
        dl_resp = requests.get(
            dl_url,
            headers=_headers({"Accept": "application/octet-stream"}),
            stream=True,
            timeout=180,
        )
        if not dl_resp.ok:
            raise RuntimeError(f"Téléchargement {name} échoué ({dl_resp.status_code}).")
        dest = out_dir / name
        with open(dest, "wb") as fh:
            for chunk in dl_resp.iter_content(chunk_size=65536):
                if chunk:
                    fh.write(chunk)
        print(f"Downloaded {name} -> {dest}")


def cmd_delete(args: argparse.Namespace) -> None:
    import requests

    repo = _resolve_repo()
    resp = requests.get(
        f"{API_BASE}/repos/{repo}/releases/tags/{args.tag}",
        headers=_headers(),
        timeout=30,
    )
    if resp.status_code == 200:
        rel_id = resp.json()["id"]
        del_resp = requests.delete(
            f"{API_BASE}/repos/{repo}/releases/{rel_id}",
            headers=_headers(),
            timeout=30,
        )
        if not del_resp.ok and del_resp.status_code != 404:
            raise RuntimeError(f"Suppression release {args.tag} échouée ({del_resp.status_code}).")
        print(f"Deleted release {args.tag}")
    elif resp.status_code != 404:
        raise RuntimeError(f"Lecture release {args.tag} échouée ({resp.status_code}): {resp.text[:200]}")

    ref_resp = requests.delete(
        f"{API_BASE}/repos/{repo}/git/refs/tags/{args.tag}",
        headers=_headers(),
        timeout=30,
    )
    if ref_resp.status_code in (200, 204):
        print(f"Deleted tag {args.tag}")
    elif ref_resp.status_code not in (404, 422):
        raise RuntimeError(f"Suppression tag {args.tag} échouée ({ref_resp.status_code}).")


def cmd_sync_history(args: argparse.Namespace) -> None:
    import requests

    repo = _resolve_repo()
    branch = os.environ.get("GITHUB_BRANCH", "main").strip() or "main"
    local_path = pathlib.Path(args.path)
    if not local_path.is_file():
        raise FileNotFoundError(f"Fichier introuvable : {local_path}")

    try:
        rel_path = local_path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        rel_path = local_path.as_posix().lstrip("./")

    content_b64 = base64.b64encode(local_path.read_bytes()).decode("ascii")
    url = f"{API_BASE}/repos/{repo}/contents/{rel_path}"

    sha: str | None = None
    get_resp = requests.get(url, headers=_headers(), params={"ref": branch}, timeout=30)
    if get_resp.status_code == 200:
        existing = get_resp.json()
        sha = existing.get("sha")
        remote_b64 = (existing.get("content") or "").replace("\n", "")
        if remote_b64 == content_b64:
            print(f"{rel_path} unchanged; skip sync.")
            return
    elif get_resp.status_code != 404:
        raise RuntimeError(f"Lecture {rel_path} échouée ({get_resp.status_code}): {get_resp.text[:200]}")

    msg = args.message.strip() or f"chore: update {rel_path} [skip ci]"
    if "[skip ci]" not in msg:
        msg = f"{msg} [skip ci]"

    payload: dict[str, Any] = {
        "message": msg,
        "content": content_b64,
        "branch": branch,
    }
    if sha:
        payload["sha"] = sha

    put_resp = requests.put(url, headers=_headers(), json=payload, timeout=30)
    if not put_resp.ok:
        raise RuntimeError(f"Sync {rel_path} échoué ({put_resp.status_code}): {put_resp.text[:300]}")
    print(f"Synced {rel_path} on {branch}")


def main() -> None:
    parser = argparse.ArgumentParser(description="GitHub Release & history sync helper")
    sub = parser.add_subparsers(dest="command", required=True)

    p_up = sub.add_parser("upload")
    p_up.add_argument("--tag", required=True)
    p_up.add_argument("--title", default="")
    p_up.add_argument("--notes", default="")
    p_up.add_argument("files", nargs="+")
    p_up.set_defaults(func=cmd_upload)

    p_dl = sub.add_parser("download")
    p_dl.add_argument("--tag", required=True)
    p_dl.add_argument("--out", default="output")
    p_dl.add_argument("--files", nargs="+", required=True)
    p_dl.set_defaults(func=cmd_download)

    p_del = sub.add_parser("delete")
    p_del.add_argument("--tag", required=True)
    p_del.set_defaults(func=cmd_delete)

    p_sync = sub.add_parser("sync-history")
    p_sync.add_argument("--path", default="data/history.json")
    p_sync.add_argument("--message", default="")
    p_sync.set_defaults(func=cmd_sync_history)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
