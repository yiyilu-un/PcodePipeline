"""Current user. P1: local dev user from DEV_USER_EMAIL. Entra ID login comes in P4."""
from __future__ import annotations

from flask import current_app, has_request_context


def current_user_email() -> str:
    if not has_request_context():
        raise RuntimeError("no request")
    return current_app.config.get("DEV_USER_EMAIL", "dev@localhost")
