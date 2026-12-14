"""Load COD reference data seen by a run: the COD versions. The P-codes of every version are in
pcodeppl_cod_pcode_master (pcode_master.py), the change table in pcodeppl_cod_change_pairs / _changes
(change_pairs.py)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
from sqlalchemy import select

from ...extensions import db
from .country_crosswalk import country_names
from .models import CodVersion


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- versions

VERSION_FIELDS = ["country_name", "status", "admin_levels", "admin_level_max", "valid_on", "valid_to",
                  "feature_counts", "issue"]


def load_versions(df: pd.DataFrame | None, run_id: str) -> dict:
    """df: the COD version table (staged/cod_versions.csv; build_cod_versions_hdx.build)."""
    if df is None:
        return {"versions": 0}
    df = df.fillna("").astype(str)
    existing = {(v.iso3, v.version): v for v in db.session.execute(select(CodVersion)).scalars()}
    names = country_names()
    new, changed = 0, 0
    for r in df.to_dict("records"):
        vals = {"country_name": r.get("country_name") or names.get(r["iso3"].upper()), "status": r.get("status") or None,
                "admin_levels": r.get("admin_levels") or None, "admin_level_max": _int(r.get("admin_level_max")),
                "valid_on": r.get("valid_on") or None, "valid_to": r.get("valid_to") or None,
                "feature_counts": (r.get("feature_counts") or "")[:400] or None,
                "issue": (r.get("issue") or "")[:1000] or None}
        key = (r["iso3"].upper(), r["version"])
        v = existing.get(key)
        if v is None:
            db.session.add(CodVersion(iso3=key[0], version=key[1], first_seen_run_id=run_id, last_seen_run_id=run_id,
                                      **vals))
            new += 1
            continue
        v.first_seen_run_id = min(v.first_seen_run_id or run_id, run_id)
        if run_id >= (v.last_seen_run_id or ""):   # an older run never overwrites newer state
            if (v.status, v.valid_to) != (vals["status"], vals["valid_to"]):
                v.status_changed_run_id = run_id
                changed += 1
            for k, val in vals.items():
                setattr(v, k, val)
            v.last_seen_run_id = run_id
    db.session.flush()
    return {"versions": len(df), "new_versions": new, "changed_versions": changed}


# ---------------------------------------------------------------- change table

def change_folder(manifest: dict, run_dir: Path) -> Path | None:
    ct = (manifest.get("sources") or {}).get("change_table")
    path = ct.get("path") if isinstance(ct, dict) else ct
    if not path:
        return None
    p = Path(path)
    folder = p.parent if p.suffix else p
    if not folder.exists():   # run folders moved: try relative to this run / output
        for cand in (run_dir / "cod_change", run_dir.parent.parent / folder.name):
            if cand.exists():
                return cand
        return None
    return folder


def load_cod_reference(versions: pd.DataFrame | None, run_id: str) -> dict:
    return load_versions(versions, run_id)
