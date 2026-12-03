"""Helper script to obtain a YouTube OAuth2 refresh token locally."""

from __future__ import annotations

import os
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def main() -> None:
    client_id = os.environ.get("YOUTUBE_CLIENT_ID") or input("YOUTUBE_CLIENT_ID: ").strip()
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET") or input("YOUTUBE_CLIENT_SECRET: ").strip()

    client_config = {
        "installed": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["http://localhost"],
        }
    }

    flow = InstalledAppFlow.from_client_config(client_config, scopes=SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    print("\n=== YOUTUBE_REFRESH_TOKEN (copie dans GitHub Secrets) ===")
    print(creds.refresh_token)


if __name__ == "__main__":
    main()
