"""Upload a finished clip to your own YouTube channel as a Short."""
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
ROOT = Path(__file__).resolve().parent.parent


def _service():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    secret = ROOT / "client_secret.json"
    token = ROOT / "token.json"
    if not secret.exists():
        raise SystemExit("client_secret.json not found next to clipper.py. "
                         "See README section 'YouTube upload setup'.")
    creds = Credentials.from_authorized_user_file(str(token), SCOPES) if token.exists() else None
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:  # opens your browser once to sign in to your channel
            creds = InstalledAppFlow.from_client_secrets_file(str(secret), SCOPES).run_local_server(port=0)
        token.write_text(creds.to_json())
    return build("youtube", "v3", credentials=creds)


def upload(path: Path, title: str, description: str = "", tags=None,
           privacy: str = "private") -> str:
    from googleapiclient.http import MediaFileUpload

    if "#shorts" not in (title + description).lower():
        description = (description + "\n\n#Shorts").strip()
    body = {
        "snippet": {"title": title[:100], "description": description[:5000],
                    "tags": tags or [], "categoryId": "24"},  # 24 = Entertainment
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
    }
    req = _service().videos().insert(
        part="snippet,status", body=body,
        media_body=MediaFileUpload(str(path), chunksize=8 * 1024 * 1024, resumable=True))
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
        if status:
            print(f"\r  uploading {int(status.progress() * 100)}%", end="", flush=True)
    print()
    url = f"https://youtube.com/shorts/{resp['id']}"
    print(f"  uploaded ({privacy}): {url}")
    return url
