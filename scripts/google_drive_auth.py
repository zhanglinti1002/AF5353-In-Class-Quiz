"""One-time Google Drive OAuth helper for AF5353 In-Class Quiz.

Prerequisites:
  1. Google Cloud project with Google Drive API enabled
  2. OAuth Client ID (Application type: Desktop app) -> client_id + client_secret
  3. A Google Drive folder created for uploads -> folder ID from its URL

Install once:
    pip install google-auth-oauthlib

Run (from the project folder):
    python scripts\\google_drive_auth.py --client-id YOUR_ID --client-secret YOUR_SECRET --folder-id YOUR_FOLDER_ID

A browser window opens -> sign in with your Google account -> Allow.
The script writes `.streamlit/gdrive_secrets_snippet.toml` containing the
Streamlit Cloud Secrets lines (client id/secret, refresh token, folder id).
Copy those lines into Streamlit Cloud -> Settings -> Secrets (keep DATABASE_URL too).
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / ".streamlit" / "gdrive_secrets_snippet.toml"
SCOPES = ["https://www.googleapis.com/auth/drive"]


def main():
    ap = argparse.ArgumentParser(description="Generate Google Drive refresh token for Streamlit Cloud")
    ap.add_argument("--client-id", default=None)
    ap.add_argument("--client-secret", default=None)
    ap.add_argument("--folder-id", default=None)
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    args = ap.parse_args()

    client_id = args.client_id or input("Google OAuth Client ID: ").strip()
    client_secret = args.client_secret or getpass.getpass("Google OAuth Client Secret (hidden): ").strip()
    folder_id = args.folder_id or input("Google Drive folder ID (from folder URL): ").strip()
    if not client_id or not client_secret:
        print("ERROR: client id and client secret are required.")
        sys.exit(1)

    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except Exception as exc:
        print("Missing package. Run: pip install google-auth-oauthlib")
        print("Details:", exc)
        sys.exit(1)

    cfg = {
        "installed": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["http://localhost"],
        }
    }
    print("\nOpening browser for Google sign-in / consent ...\n")
    flow = InstalledAppFlow.from_client_config(cfg, scopes=SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    if not creds or not creds.refresh_token:
        print("ERROR: no refresh token received. Try again and click Allow; remove previous app access "
              "at https://myaccount.google.com/permissions if needed.")
        sys.exit(1)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    esc = lambda s: str(s).replace('"', '\\"')
    snippet = (
        "# Paste these lines into Streamlit Cloud -> your app -> Settings -> Secrets\n"
        "# (keep your existing DATABASE_URL line too). Do NOT commit this file to GitHub.\n"
        f'GOOGLE_CLIENT_ID = "{esc(client_id)}"\n'
        f'GOOGLE_CLIENT_SECRET = "{esc(client_secret)}"\n'
        f'GOOGLE_REFRESH_TOKEN = "{esc(creds.refresh_token)}"\n'
        f'GDRIVE_FOLDER_ID = "{esc(folder_id)}"\n'
    )
    out.write_text(snippet, encoding="utf-8")
    print("SUCCESS — refresh token saved.")
    print("Secrets snippet saved to:", out)
    print("Open that file, copy ALL lines, paste into Streamlit Cloud -> Settings -> Secrets, Save, Reboot app.")
    print("(Do not paste the refresh token into chat or commit it to GitHub.)")


if __name__ == "__main__":
    main()
