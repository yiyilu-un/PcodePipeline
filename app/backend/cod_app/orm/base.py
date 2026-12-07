"""Model base pieces: audit columns, filled by the before_flush listener in audit.py."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Unicode

from ..extensions import db  # noqa: F401  (re-export for models)


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class TimestampMixin:
    created_at = Column(DateTime, nullable=False, default=utcnow)
    created_by = Column(Unicode(256))
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)
    updated_by = Column(Unicode(256))
