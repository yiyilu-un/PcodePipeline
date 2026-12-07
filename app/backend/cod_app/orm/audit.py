"""Stamp created_by / updated_by on every ORM flush with the acting user.

The actor is the request user, or whatever acting_as() set (CLI, background work).
Bulk inserts (session.execute(insert(...))) bypass this and must stamp themselves.
"""
from __future__ import annotations

import contextvars
from contextlib import contextmanager

from sqlalchemy import event
from sqlalchemy.orm import Session

from .base import TimestampMixin

_actor: contextvars.ContextVar[str | None] = contextvars.ContextVar("cod_actor", default=None)


@contextmanager
def acting_as(actor: str):
    token = _actor.set(actor)
    try:
        yield
    finally:
        _actor.reset(token)


def current_actor() -> str:
    a = _actor.get()
    if a:
        return a
    try:
        from ..common.auth import current_user_email
        return current_user_email()
    except RuntimeError:  # outside a request
        return "system"


def register_audit() -> None:
    @event.listens_for(Session, "before_flush")
    def _stamp(session, _ctx, _instances):
        actor = current_actor()
        for obj in session.new:
            if isinstance(obj, TimestampMixin):
                obj.created_by = obj.created_by or actor
                obj.updated_by = actor
        for obj in session.dirty:
            if isinstance(obj, TimestampMixin) and session.is_modified(obj):
                obj.updated_by = actor
