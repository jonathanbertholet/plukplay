"""Local credentials and serialization shared by the dashboard and MCP routes."""

import os
import secrets
import threading
from pathlib import Path

from fastapi import HTTPException, Request

TOKEN_PATH = Path(__file__).resolve().parents[2] / ".cache" / "lelab-mcp.token"
control_start_lock = threading.RLock()


def initialize_token() -> None:
    TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(TOKEN_PATH, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        TOKEN_PATH.chmod(0o600)
        return
    with os.fdopen(descriptor, "w") as stream:
        stream.write(secrets.token_urlsafe(32))


def require_local_mcp(request: Request) -> None:
    # Browser scripts cannot authenticate with cookies or the dashboard token.
    if (
        request.client is None
        or request.client.host not in {"127.0.0.1", "::1"}
        or request.headers.get("host") not in {"localhost:8000", "127.0.0.1:8000"}
        or request.headers.get("origin")
    ):
        raise HTTPException(403, "MCP access requires a direct localhost client")
    try:
        expected = "Bearer " + TOKEN_PATH.read_text().strip()
    except OSError as error:
        raise HTTPException(503, "Restart LeLab to initialize MCP access") from error
    if not secrets.compare_digest(request.headers.get("authorization", ""), expected):
        raise HTTPException(401, "Invalid LeLab MCP credential")
