"""The legacy COD reference (old P-codes such as AF0101, versions v01, v02, ...), frozen in the database.

HDX switched to new P-codes (AFG.001.001, version 1) in December 2026; the old format is no longer updated, and the
pipeline keeps mapping OneGMS to the newest OLD-format version of each country. What it needs from HDX is kept in the
database once, from the last HDX files in the old format (an earlier run's raw/ folder):
    - the version table (versions, valid_on / valid_to, admin levels)      -> pcodeppl_cod_versions
    - the P-codes of the newest old version at the admin levels that source.coop does not have (e.g. MMR admin4-5)
                                                                           -> pcodeppl_cod_pcode_master, source HDX_LEGACY
The older versions themselves come from source.coop (pcode_master.py, source SOURCECOOP); the change table compares
with source.coop's `latest` folder, which is the newest old-format version.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import select

from ...extensions import db
from ...orm import scd2
from ...orm.base import utcnow
from .ingest_cod import load_versions
from .models import CodPcodeMaster as M
from .models import CodVersion
from .pcode_master import _rows
from .sync import _hdx_builder

SOURCE = "HDX_LEGACY"
VERSION = r"^v\d+$"


def freeze_legacy_cod(raw_dir: Path) -> dict:
    """Load the frozen legacy reference from a folder holding the last old-format HDX files (global_pcodes.csv.gz,
    global_admin_boundaries_metadata_historic.csv). Loading the same files again changes nothing. Does not commit."""
    hdx = _hdx_builder()
    raw_dir = Path(raw_dir)
    table = hdx.build(from_dir=raw_dir)                 # stops when the files are not in the old format
    sync_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_legacy"
    info = load_versions(table, sync_id)

    pcodes = pd.read_csv(raw_dir / hdx.LATEST_FILE, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    pcodes = pcodes[pcodes["Admin Level"].str.strip().str.isdigit()].copy()
    pcodes["level"] = pcodes["Admin Level"].str.strip().astype(int)
    pcodes = pcodes[pcodes["level"] >= 1]                # like source.coop: admin1 and below
    # admin levels that source.coop already has for that version are not repeated
    have = set(db.session.execute(select(M.iso3, M.version, M.level).distinct().where(
        M.source == "SOURCECOOP", M.valid_to_run_id.is_(None))).all())
    now = utcnow()
    incoming, gaps = [], []
    for (iso3, version, level), g in pcodes.groupby(["Location", "Version", "level"], sort=True):
        iso3 = iso3.upper()
        if (iso3, version, level) in have:
            continue
        gaps.append(f"{iso3} {version} admin{level}")
        valid_on = (g["Valid from date"].iloc[0] or "")[:10] or None
        units = {r["P-Code"]: {"level": level, "pcode": r["P-Code"][:100], "name": (r["Name"] or "")[:400] or None,
                               "parent_pcode": r.get("Parent P-Code") or None, "srcid": None, "pcode_format": "LEGACY",
                               "version": version, "valid_on": valid_on, "valid_to": None}
                 for r in g.to_dict("records") if r["P-Code"]}
        incoming += _rows(iso3, list(units.values()), None, None, SOURCE, False, None, now)
    added, changed, removed = scd2.merge(M, "row_key", incoming, sync_id, M.source == SOURCE)
    return {**info, "sync_id": sync_id, "versions_in_table": len(table), "countries": int(table["iso3"].nunique()),
            "legacy_pcodes_added": added, "legacy_pcodes_changed": changed, "legacy_pcodes_removed": removed,
            "levels_not_on_sourcecoop": gaps}


def version_table() -> pd.DataFrame:
    """The legacy version table as the pipeline uses it (build_cod_versions_hdx.COLUMNS)."""
    V = CodVersion
    rows = db.session.execute(select(V).order_by(V.iso3, V.version)).scalars().all()
    out = pd.DataFrame([{
        "iso3": v.iso3, "country_name": v.country_name or "", "version": v.version, "status": v.status or "",
        "admin_levels": v.admin_levels or "", "admin_level_max": "" if v.admin_level_max is None else v.admin_level_max,
        "valid_on": v.valid_on or "", "valid_to_source": v.valid_to or "", "valid_to": v.valid_to or "",
        "valid_to_filled": "", "feature_counts": v.feature_counts or "", "issue": v.issue or ""} for v in rows],
        columns=_hdx_builder().COLUMNS)
    return out[out["version"].str.fullmatch(VERSION)].reset_index(drop=True)
