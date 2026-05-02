"""Authentication and resumable upload helpers for the YouTube Data API v3."""

from __future__ import annotations

import json
import logging
import random
import time
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import Resource, build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
CLIENT_SECRETS_FILE = Path("client_secrets.json")
TOKEN_FILE = Path("token.json")

DEFAULT_CATEGORY_ID = "22"  # People & Blogs
PRIVACY_STATUS = "unlisted"

RETRYABLE_STATUS = {429, 500, 502, 503, 504}
MAX_RETRIES = 5

log = logging.getLogger(__name__)


def get_authenticated_service() -> Resource:
    creds: Credentials | None = None
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)

    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except Exception as exc:
            log.warning("Token refresh failed (%s); re-running consent flow.", exc)
            creds = None

    if not creds or not creds.valid:
        if not CLIENT_SECRETS_FILE.exists():
            raise FileNotFoundError(
                f"{CLIENT_SECRETS_FILE} not found. Download an OAuth 2.0 Desktop "
                "client from Google Cloud Console (with YouTube Data API v3 "
                "enabled) and save it next to this script."
            )
        flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRETS_FILE), SCOPES)
        creds = flow.run_local_server(port=0)
        TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
        log.info("Saved new OAuth token to %s", TOKEN_FILE)

    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def load_metadata(video_path: Path) -> dict[str, Any]:
    metadata: dict[str, Any] = {
        "title": video_path.stem,
        "description": "",
        "tags": [],
        "categoryId": DEFAULT_CATEGORY_ID,
    }
    sidecar = video_path.with_suffix(".json")
    if not sidecar.exists():
        return metadata
    try:
        data = json.loads(sidecar.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        log.warning("Could not parse %s (%s); using defaults.", sidecar, exc)
        return metadata
    for key in ("title", "description", "tags", "categoryId"):
        if key in data and data[key] is not None:
            metadata[key] = data[key]
    return metadata


def upload_video(youtube: Resource, video_path: Path, metadata: dict[str, Any]) -> str:
    body = {
        "snippet": {
            "title": metadata["title"],
            "description": metadata["description"],
            "tags": metadata["tags"],
            "categoryId": str(metadata["categoryId"]),
        },
        "status": {
            "privacyStatus": PRIVACY_STATUS,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(str(video_path), chunksize=-1, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    retry = 0
    while response is None:
        try:
            status, response = request.next_chunk()
            if status:
                log.info("Uploading %s: %.1f%%", video_path.name, status.progress() * 100)
        except HttpError as exc:
            if exc.resp.status in RETRYABLE_STATUS and retry < MAX_RETRIES:
                retry += 1
                sleep = (2 ** retry) + random.random()
                log.warning(
                    "Transient HTTP %s on %s; retry %d/%d in %.1fs",
                    exc.resp.status, video_path.name, retry, MAX_RETRIES, sleep,
                )
                time.sleep(sleep)
                continue
            raise

    video_id = response["id"]
    log.info("Uploaded %s as https://youtu.be/%s", video_path.name, video_id)
    return video_id
