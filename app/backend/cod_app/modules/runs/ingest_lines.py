"""OneGMS line history (cod_line, SCD2).

A line = LocationBeneficiaryId x ClusterId (unique in the CBPF extract). Each run's curated/onegms_cod_mapped.csv
is compared with the current cod_line rows:
    new key            -> insert (change_type added)
    same key, new hash -> close the current row (valid_to_run_id = run), insert (changed)
    key gone           -> close the current row (removed)
Partial runs only touch the funds they contain. History must be applied in run order: a run older than the newest
run already applied is skipped here (rebuild with `flask cod rebuild-lines`).
"""
from __future__ import annotations

import hashlib

import pandas as pd
from sqlalchemy import delete, func, insert, select, update

from ...extensions import db
from ..locations.models import Line
from .models import Run

HASH_COLUMNS = ["CHFId", "CHFProjectCode", "OrganizationName", "AllocationTypeName", "AllocationYear", "ProjectStatus",
                "ProjectBudget", "ClusterName", "LocationPath", "LocationMappedCode",
                *[f"Location{i}{f}" for i in range(1, 7) for f in ("Name", "Longitude", "Latitude", "PCode")],
                "BudgetPercent", "BudgetAmount"]


def _h(values) -> str:
    return hashlib.sha256("\x1f".join(values).encode("utf-8")).hexdigest()


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce")


def newest_loaded() -> str | None:
    return db.session.execute(select(func.max(Run.id)).where(Run.lines_loaded == True)).scalar()  # noqa: E712


def undo_lines(run_id: str) -> None:
    """Remove what run_id applied (only valid while it is the newest applied run)."""
    db.session.execute(delete(Line).where(Line.valid_from_run_id == run_id))
    db.session.execute(update(Line).where(Line.valid_to_run_id == run_id).values(valid_to_run_id=None))


def load_lines(run: Run, mapped: pd.DataFrame, location_ids: pd.Series) -> bool:
    """mapped: curated/onegms_cod_mapped.csv as str; location_ids: the finest-level location id per row (same
    index, NaN when the row has no P-code). Returns False when skipped (run older than the newest applied)."""
    newest = newest_loaded()
    if newest and newest > run.id:
        run.lines_loaded = False
        run.lines_added = run.lines_changed = run.lines_removed = None
        return False

    m = mapped.copy()
    for c in HASH_COLUMNS + ["LocationBeneficiaryId", "ClusterId", "PooledFundId"]:
        if c not in m:
            m[c] = ""
    m["location_id"] = location_ids
    m["line_key"] = m["LocationBeneficiaryId"].str.strip() + "|" + m["ClusterId"].str.strip()
    m = m.drop_duplicates("line_key")
    loc_txt = m["location_id"].map(lambda v: "" if pd.isna(v) else str(int(v)))
    m["row_hash"] = [_h(v) for v in zip(*(m[c] for c in HASH_COLUMNS), loc_txt)]
    funds = set(_num(m["PooledFundId"]).dropna().astype(int))

    cur_stmt = select(Line.id, Line.line_key, Line.row_hash).where(Line.valid_to_run_id.is_(None))
    current = db.session.execute(cur_stmt).all()
    if not run.is_full:   # partial run: only its own funds can lose lines
        fund_of = dict(db.session.execute(select(Line.id, Line.pooled_fund_id)
                                          .where(Line.valid_to_run_id.is_(None))).all())
        current = [c for c in current if fund_of.get(c.id) in funds]
    cur = {c.line_key: (c.id, c.row_hash) for c in current}

    incoming = dict(zip(m["line_key"], m["row_hash"]))
    added = [k for k in incoming if k not in cur]
    changed = [k for k in incoming if k in cur and cur[k][1] != incoming[k]]
    removed = [k for k in cur if k not in incoming]

    close_ids = [cur[k][0] for k in changed + removed]
    for i in range(0, len(close_ids), 1000):
        db.session.execute(update(Line).where(Line.id.in_(close_ids[i:i + 1000])).values(valid_to_run_id=run.id))

    write = m[m["line_key"].isin(set(added) | set(changed))]
    ctype = write["line_key"].map(lambda k: "changed" if k in cur else "added")
    yr, pct, amt, fund = (_num(write[c]) for c in ("AllocationYear", "BudgetPercent", "BudgetAmount", "PooledFundId"))
    rows = [{
        "line_key": k[:64], "location_id": None if pd.isna(loc) else int(loc),
        "pooled_fund_id": None if pd.isna(f) else int(f), "chf_id": chf or None, "chf_project_code": code or None,
        "organization": org or None, "allocation_year": None if pd.isna(y) else int(y),
        "allocation_type": at or None, "project_status": ps or None, "cluster_name": cl or None,
        "location_path": (lp or "").strip()[:1000] or None, "budget_percent": None if pd.isna(p) else float(p),
        "budget_amount": None if pd.isna(a) else round(float(a), 2), "row_hash": h, "change_type": t,
        "valid_from_run_id": run.id, "valid_to_run_id": None,
    } for k, loc, f, chf, code, org, y, at, ps, cl, lp, p, a, h, t in zip(
        write["line_key"], write["location_id"], fund, write["CHFId"], write["CHFProjectCode"],
        write["OrganizationName"], yr, write["AllocationTypeName"], write["ProjectStatus"], write["ClusterName"],
        write["LocationPath"], pct, amt, write["row_hash"], ctype)]
    for i in range(0, len(rows), 2000):
        db.session.execute(insert(Line), rows[i:i + 2000])

    run.lines_loaded = True
    run.lines_added, run.lines_changed, run.lines_removed = len(added), len(changed), len(removed)
    return True


def lines_as_of(run_id: str):
    """Filter for cod_line rows valid in run run_id."""
    return (Line.valid_from_run_id <= run_id) & (Line.valid_to_run_id.is_(None) | (Line.valid_to_run_id > run_id))
