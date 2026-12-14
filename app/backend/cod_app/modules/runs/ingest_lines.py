"""SCD2 master tables loaded per run: pcodeppl_onegms_locations (every OneGMS line, all columns) and
pcodeppl_hpc (HPC / JIAF severity). Versioning rules: orm/scd2.py.

pcodeppl_onegms_locations:

Source: staged/onegms_locations_levels.csv (the CBPF extract + OneGMS_AdminLevel / _PCode / _PCode_Upgraded /
_locationName), else curated/onegms_cod_mapped.csv, which has the same columns plus the mapping.
A line = LocationBeneficiaryId x ClusterId (unique in the extract). Only a --fund run holds part of OneGMS: it can only close lines of its own funds (a --iso3 run still extracts every
fund). History must be applied in run order: a run older than the newest run already applied is skipped here
(rebuild with `flask cod rebuild-lines`). The same order rule applies to pcodeppl_hpc and pcodeppl_onegms_location_master
(ingest.load_locations).
"""
from __future__ import annotations

import json
import re

import pandas as pd
from sqlalchemy import func, select

from ...extensions import db
from ...orm import scd2
from ..hpc.models import HPC_COLUMNS, HpcSeverity
from ..locations.models import LocationMaster, OnegmsLocation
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


MASTER_MODELS = [LocationMaster, OnegmsLocation, HpcSeverity]


def newest_loaded() -> str | None:
    return db.session.execute(select(func.max(Run.id)).where(Run.lines_loaded == True)).scalar()  # noqa: E712


def is_out_of_order(run: Run) -> bool:
    """History must be applied in run order: True when a newer run was already applied."""
    newest = newest_loaded()
    return bool(newest and newest > run.id)


def undo_masters(run_id: str) -> None:
    """Remove what run_id applied to every SCD2 master table (only while it is the newest applied run)."""
    for model in MASTER_MODELS:
        scd2.undo(model, run_id)


def load_lines(run: Run, levels: pd.DataFrame, location_ids: pd.Series) -> None:
    """levels: onegms_locations_levels (or onegms_cod_mapped) as str; location_ids: the finest-level location id per
    row (same index, NaN when the row has no P-code). The caller checks is_out_of_order first."""
    m = levels.copy()
    for c in CSV_COLUMNS:
        if c not in m:
            m[c] = ""
    m["location_id"] = location_ids
    m["line_key"] = m["LocationBeneficiaryId"].str.strip() + "|" + m["ClusterId"].str.strip()
    m = m.drop_duplicates("line_key")
    rows = []
    for r in m.to_dict("records"):
        loc = None if pd.isna(r["location_id"]) else int(r["location_id"])
        row = {attr: _convert(kind, r[csv]) for csv, attr, kind in ONEGMS_COLUMNS}
        row.update({"line_key": r["line_key"][:64], "iso3": iso3_from_code(r["CHFProjectCode"])[:3] or None,
                    "location_id": loc,
                    "row_hash": scd2.row_hash([*(str(r[c]).strip() for c in CSV_COLUMNS), loc])})
        rows.append(row)
    scope = None
    if json.loads(run.params_json or "{}").get("fund"):   # --fund run: only its own funds can lose lines
        funds = sorted({r["pooled_fund_id"] for r in rows if r["pooled_fund_id"] is not None})
        scope = OnegmsLocation.pooled_fund_id.in_(funds)
    run.lines_added, run.lines_changed, run.lines_removed = scd2.merge(OnegmsLocation, "line_key", rows, run.id, scope)


def load_hpc(run: Run, hpc: pd.DataFrame) -> None:
    """hpc.csv as str. Key plan_year|Pcode|Cluster."""
    h = hpc.copy()
    for c, _, _ in HPC_COLUMNS:
        if c not in h:
            h[c] = ""
    h["row_key"] = h["plan_year"].str.strip() + "|" + h["Pcode"].str.strip() + "|" + h["Cluster"].str.strip()
    h = h.drop_duplicates("row_key")
    rows = []
    for r in h.to_dict("records"):
        row = {attr: _convert(kind, r[csv]) for csv, attr, kind in HPC_COLUMNS}
        row.update({"row_key": r["row_key"][:200],
                    "row_hash": scd2.row_hash(str(r[c]).strip() for c, _, _ in HPC_COLUMNS)})
        rows.append(row)
    run.hpc_added, run.hpc_changed, run.hpc_removed = scd2.merge(HpcSeverity, "row_key", rows, run.id)


def lines_as_of(run_id: str):
    """Filter for pcodeppl_onegms_locations rows valid in run run_id."""
    return scd2.as_of(OnegmsLocation, run_id)
