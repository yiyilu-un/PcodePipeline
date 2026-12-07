"""SCD2 versioning over pipeline runs, shared by the master tables (pcodeppl_onegms_locations,
pcodeppl_hpc_severities, ...).

A versioned model has: <key column>, row_hash, change_type (added | changed), valid_from_run_id, valid_to_run_id.
Current rows: valid_to_run_id IS NULL. As of run R: valid_from_run_id <= R AND (valid_to_run_id IS NULL OR > R).

Merging the rows a run saw:
    new key            -> insert (added)
    same key, new hash -> close the current row (valid_to_run_id = run), insert (changed)
    key gone           -> close the current row (removed); `scope` limits which current rows can be closed
                          (e.g. a --fund run only holds its own funds)
"""
from __future__ import annotations

import hashlib

from sqlalchemy import delete, insert, select, update

from ..extensions import db


def row_hash(values) -> str:
    return hashlib.sha256("\x1f".join("" if v is None else str(v) for v in values).encode("utf-8")).hexdigest()


def as_of(model, run_id: str):
    """Filter: rows of model valid in run run_id."""
    return (model.valid_from_run_id <= run_id) & (
        model.valid_to_run_id.is_(None) | (model.valid_to_run_id > run_id))


def merge(model, key_attr: str, rows: list[dict], run_id: str, scope=None) -> tuple[int, int, int]:
    """rows: one dict per key with the model's columns, key_attr and row_hash. Returns (added, changed, removed)."""
    key_col = getattr(model, key_attr)
    stmt = select(model.id, key_col, model.row_hash).where(model.valid_to_run_id.is_(None))
    if scope is not None:
        stmt = stmt.where(scope)
    cur = {k: (i, h) for i, k, h in db.session.execute(stmt).all()}
    incoming = {r[key_attr]: r for r in rows}

    added = [k for k in incoming if k not in cur]
    changed = [k for k in incoming if k in cur and cur[k][1] != incoming[k]["row_hash"]]
    removed = [k for k in cur if k not in incoming]

    close_ids = [cur[k][0] for k in changed + removed]
    for i in range(0, len(close_ids), 1000):
        db.session.execute(update(model).where(model.id.in_(close_ids[i:i + 1000])).values(valid_to_run_id=run_id))

    out = [{**incoming[k], "change_type": "changed" if k in cur else "added",
            "valid_from_run_id": run_id, "valid_to_run_id": None} for k in added + changed]
    for i in range(0, len(out), 1000):
        db.session.execute(insert(model), out[i:i + 1000])
    return len(added), len(changed), len(removed)


def undo(model, run_id: str) -> None:
    """Remove what run_id applied to model (only valid while it is the newest applied run)."""
    db.session.execute(delete(model).where(model.valid_from_run_id == run_id))
    db.session.execute(update(model).where(model.valid_to_run_id == run_id).values(valid_to_run_id=None))
