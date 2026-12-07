"""Master table pcodeppl_onegms_locations: every OneGMS line with all columns, versioned over runs (SCD2).

Source: staged/onegms_locations_levels.csv (the CBPF extract + OneGMS_AdminLevel / _PCode / _PCode_Upgraded /
_locationName), else curated/onegms_cod_mapped.csv, which has the same columns plus the mapping.
A line = LocationBeneficiaryId x ClusterId (unique in the extract). Compared with the current rows:
    new key            -> insert (change_type added)
    same key, new hash -> close the current row (valid_to_run_id = run), insert (changed)
    key gone           -> close the current row (removed)
Only a --fund run holds part of OneGMS: it can only close lines of its own funds (a --iso3 run still extracts every
fund). History must be applied in run order: a run older than the newest run already applied is skipped here
(rebuild with `flask cod rebuild-lines`).
"""
from __future__ import annotations

import hashlib
import json
import re

import pandas as pd
from sqlalchemy import delete, func, insert, select, update

from ...extensions import db
from ..locations.models import OnegmsLocation
from ..locations.onegms_columns import ONEGMS_COLUMNS
from .models import Run

CSV_COLUMNS = [c for c, _, _ in ONEGMS_COLUMNS]

# scripts/build_onegms_cod_candidate_mapping.py: CODE_TOKEN_TO_ISO3 / iso3_from_code
CODE_TOKEN_TO_ISO3 = {"CAR": "CAF", "DRC": "COD", "LEB": "LBN", "SUD": "SDN", "OPT": "PSE", "MM": "MMR", "TUR": "SYR"}
PROJECT_CODE_RE = re.compile(r"^[A-Za-z]+-([A-Za-z]{2,3})-")


def iso3_from_code(project_code: str) -> str:
    m = PROJECT_CODE_RE.match(str(project_code or "").strip())
    tok = m[1].upper() if m else ""
    return CODE_TOKEN_TO_ISO3.get(tok, tok)


def _h(values) -> str:
    return hashlib.sha256("\x1f".join(values).encode("utf-8")).hexdigest()


def _convert(kind: str, v: str):
    v = (v or "").strip()
    if not v:
        return None
    if kind == "int":
        try:
            return int(float(v))
        except ValueError:
            return None
    if kind in ("money", "float"):
        try:
            x = float(v)
        except ValueError:
            return None
        return round(x, 2) if kind == "money" else x
    return v[:int(kind[3:])]


def newest_loaded() -> str | None:
    return db.session.execute(select(func.max(Run.id)).where(Run.lines_loaded == True)).scalar()  # noqa: E712


def undo_lines(run_id: str) -> None:
    """Remove what run_id applied (only valid while it is the newest applied run)."""
    T = OnegmsLocation
    db.session.execute(delete(T).where(T.valid_from_run_id == run_id))
    db.session.execute(update(T).where(T.valid_to_run_id == run_id).values(valid_to_run_id=None))


def load_lines(run: Run, levels: pd.DataFrame, location_ids: pd.Series) -> bool:
    """levels: onegms_locations_levels (or onegms_cod_mapped) as str; location_ids: the finest-level location id per
    row (same index, NaN when the row has no P-code). Returns False when skipped (older than the newest applied)."""
    T = OnegmsLocation
    newest = newest_loaded()
    if newest and newest > run.id:
        run.lines_loaded = False
        run.lines_added = run.lines_changed = run.lines_removed = None
        return False

    m = levels.copy()
    for c in CSV_COLUMNS:
        if c not in m:
            m[c] = ""
    m["location_id"] = location_ids
    m["line_key"] = m["LocationBeneficiaryId"].str.strip() + "|" + m["ClusterId"].str.strip()
    m = m.drop_duplicates("line_key")
    loc_txt = m["location_id"].map(lambda v: "" if pd.isna(v) else str(int(v)))
    m["row_hash"] = [_h(v) for v in zip(*(m[c].str.strip() for c in CSV_COLUMNS), loc_txt)]

    current = db.session.execute(select(T.id, T.line_key, T.row_hash, T.pooled_fund_id)
                                 .where(T.valid_to_run_id.is_(None))).all()
    if json.loads(run.params_json or "{}").get("fund"):   # --fund run: only its own funds can lose lines
        funds = set(pd.to_numeric(m["PooledFundId"], errors="coerce").dropna().astype(int))
        current = [c for c in current if c.pooled_fund_id in funds]
    cur = {c.line_key: (c.id, c.row_hash) for c in current}

    incoming = dict(zip(m["line_key"], m["row_hash"]))
    added = [k for k in incoming if k not in cur]
    changed = [k for k in incoming if k in cur and cur[k][1] != incoming[k]]
    removed = [k for k in cur if k not in incoming]

    close_ids = [cur[k][0] for k in changed + removed]
    for i in range(0, len(close_ids), 1000):
        db.session.execute(update(T).where(T.id.in_(close_ids[i:i + 1000])).values(valid_to_run_id=run.id))

    write = m[m["line_key"].isin(set(added) | set(changed))]
    rows = []
    for r in write.to_dict("records"):
        row = {attr: _convert(kind, r[csv]) for csv, attr, kind in ONEGMS_COLUMNS}
        loc = r["location_id"]
        row.update({
            "line_key": r["line_key"][:64], "iso3": iso3_from_code(r["CHFProjectCode"])[:3] or None,
            "location_id": None if pd.isna(loc) else int(loc), "row_hash": r["row_hash"],
            "change_type": "changed" if r["line_key"] in cur else "added",
            "valid_from_run_id": run.id, "valid_to_run_id": None,
        })
        rows.append(row)
    for i in range(0, len(rows), 1000):
        db.session.execute(insert(T), rows[i:i + 1000])

    run.lines_loaded = True
    run.lines_added, run.lines_changed, run.lines_removed = len(added), len(changed), len(removed)
    return True


def lines_as_of(run_id: str):
    """Filter for pcodeppl_onegms_locations rows valid in run run_id."""
    T = OnegmsLocation
    return (T.valid_from_run_id <= run_id) & (T.valid_to_run_id.is_(None) | (T.valid_to_run_id > run_id))
