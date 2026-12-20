"""Publication to the official register where it lives: a revision-checked write, never a blind overwrite.

Used only in ``live`` register mode, for a project whose register owner approved
publication (``register.live_approved``), and only when a manager presses
publish. The rules, in the order they run:

1. Download the official workbook and the revision it is at.
2. If this request's number is already in it (a publish that succeeded before a
   crash), record that and stop: never a second row.
3. Write the row into the downloaded bytes, the same targeted write and cell-by-
   cell check the copy mode uses. A manual edit somebody made since the last
   publish is in those bytes and is kept.
4. Upload a backup of the downloaded revision next to the workbook.
5. Upload the new workbook *in place of exactly the revision downloaded*. If
   anyone saved the workbook in between, the store refuses, nothing is replaced,
   and the publish reports a conflict that a retry resolves by starting over
   from step 1. A newer workbook is never replaced by a stale copy.

The cloud folder is reached through its HTTP API with httpx; no SDK.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

logger = logging.getLogger(__name__)

TOKEN_URL = "https://api.dropboxapi.com/oauth2/token"
DOWNLOAD_URL = "https://content.dropboxapi.com/2/files/download"
UPLOAD_URL = "https://content.dropboxapi.com/2/files/upload"


class PublishError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class Downloaded:
    data: bytes
    rev: str


@dataclass
class DropboxPublisher:
    app_key: str
    app_secret: str
    refresh_token: str
    transport: httpx.AsyncBaseTransport | None = None
    timeout: float = 60.0
    _access_token: str | None = None

    async def _token(self, client: httpx.AsyncClient) -> str:
        if self._access_token:
            return self._access_token
        response = await client.post(
            TOKEN_URL,
            data={"grant_type": "refresh_token", "refresh_token": self.refresh_token},
            auth=(self.app_key, self.app_secret),
        )
        if response.status_code != 200:
            raise PublishError(
                "publisher_auth", f"The register store refused the credentials (HTTP {response.status_code})"
            )
        self._access_token = str(response.json().get("access_token") or "")
        if not self._access_token:
            raise PublishError("publisher_auth", "The register store returned no access token")
        return self._access_token

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self.transport, timeout=self.timeout)

    async def download(self, path: str) -> Downloaded:
        async with self._client() as client:
            token = await self._token(client)
            response = await client.post(
                DOWNLOAD_URL,
                headers={"Authorization": f"Bearer {token}", "Dropbox-API-Arg": json.dumps({"path": path})},
            )
        if response.status_code == 409:
            raise PublishError("register_not_found", "The official register was not found at the configured path")
        if response.status_code != 200:
            raise PublishError(
                "publisher_unavailable", f"The register could not be downloaded (HTTP {response.status_code})"
            )
        meta = json.loads(response.headers.get("Dropbox-API-Result") or "{}")
        rev = str(meta.get("rev") or "")
        if not rev:
            raise PublishError("publisher_unavailable", "The register store did not say which revision it sent")
        return Downloaded(data=response.content, rev=rev)

    async def upload(self, path: str, data: bytes, *, replace_rev: str | None) -> str:
        """Write ``data``. With ``replace_rev`` only over exactly that revision; without, only as a new file."""
        mode: dict[str, Any] = {".tag": "update", "update": replace_rev} if replace_rev else {".tag": "add"}
        arg = {"path": path, "mode": mode, "autorename": False, "mute": True, "strict_conflict": True}
        async with self._client() as client:
            token = await self._token(client)
            response = await client.post(
                UPLOAD_URL,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Dropbox-API-Arg": json.dumps(arg, ensure_ascii=True),
                    "Content-Type": "application/octet-stream",
                },
                content=data,
            )
        if response.status_code == 409:
            raise PublishError("publish_conflict", "The register changed since it was read; nothing was replaced")
        if response.status_code != 200:
            raise PublishError(
                "publisher_unavailable", f"The register could not be uploaded (HTTP {response.status_code})"
            )
        return str(response.json().get("rev") or "")


def publisher_from_settings(settings: Any) -> DropboxPublisher | None:
    key = str(getattr(settings, "iskania_dropbox_app_key", "") or "")
    secret = getattr(settings, "iskania_dropbox_app_secret", None)
    refresh = getattr(settings, "iskania_dropbox_refresh_token", None)
    if not key or secret is None or refresh is None:
        return None
    s, r = secret.get_secret_value(), refresh.get_secret_value()
    if not s or not r:
        return None
    return DropboxPublisher(app_key=key, app_secret=s, refresh_token=r)


def backup_path(path: str, rev: str) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    base, dot, ext = path.rpartition(".")
    if not dot:
        return f"{path}.backup-{stamp}-{rev[:8]}"
    return f"{base}.backup-{stamp}-{rev[:8]}.{ext}"
