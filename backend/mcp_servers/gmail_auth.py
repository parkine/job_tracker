"""One-time local OAuth helper to generate a read-only Gmail token from credential.json.

Usage:
    python -m backend.mcp_servers.gmail_auth
"""

from __future__ import annotations

import os
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

from backend.mcp_servers.gmail_mcp import READONLY_SCOPES


def main() -> None:
    cred_path = Path(os.getenv("GMAIL_CREDENTIALS_PATH", "secrets/credential.json"))
    token_path = Path(os.getenv("GMAIL_TOKEN_PATH", "secrets/token.json"))

    if not cred_path.is_file():
        raise FileNotFoundError(
            f"OAuth client file not found at {cred_path}. "
            "Place your Google OAuth Desktop credential.json in secrets/credential.json."
        )

    token_path.parent.mkdir(parents=True, exist_ok=True)
    flow = InstalledAppFlow.from_client_secrets_file(str(cred_path), READONLY_SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    token_path.write_text(creds.to_json(), encoding="utf-8")
    os.chmod(token_path, 0o600)
    print(f"Saved read-only Gmail token to {token_path} (permissions 600).")


if __name__ == "__main__":
    main()
