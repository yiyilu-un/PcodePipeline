"""Load COD reference data seen by a run: versions, P-codes (per iso3 x version x level, once) and the change table
the run used (once per change-table folder). Inputs are the run's DataFrames (from the pipeline in memory, or read
from an old run folder); the change table is read from its folder, which is a file cache shared by runs."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import insert, select

from ...config import PROJECT_DIR
from ...extensions import db
from .country_crosswalk import country_names
from .models import CodChange, CodChangeBuild, CodPcode, CodVersion


def _read(path: Path, **kw) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False, na_filter=False, encoding="utf-8-sig", **kw)


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _insert(model, rows: list[dict], n: int = 2000) -> None:
    for i in range(0, len(rows), n):
        db.session.execute(insert(model), rows[i:i + n])


OUTPUT_DIR = PROJECT_DIR / "output"   # change-table builds are keyed by their path relative to this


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


# ---------------------------------------------------------------- P-codes

def load_pcodes(df: pd.DataFrame | None, global_pcodes: pd.DataFrame | None, run_id: str) -> dict:
    """df: P-codes per iso3 x version x level (staged/cod_pcodes.csv; build_onegms_cod_candidate_mapping.collect_pcodes).
    global_pcodes: HDX global_pcodes (raw/global_pcodes.csv.gz), only for the parent P-codes."""
    if df is None:
        return {"pcodes_loaded": 0}
    df = df.fillna("").astype(str)
    df["iso3"] = df["iso3"].str.upper()
    have = set(db.session.execute(select(CodPcode.iso3, CodPcode.version, CodPcode.level).distinct()).all())
    df["_lvl"] = pd.to_numeric(df["level"], errors="coerce")
    df = df[df["_lvl"].notna()]
    df["_lvl"] = df["_lvl"].astype(int)
    todo = df[[(i, v, l) not in have for i, v, l in zip(df["iso3"], df["version"], df["_lvl"])]]
    todo = todo.drop_duplicates(["iso3", "version", "_lvl", "pcode"])
    if todo.empty:
        return {"pcodes_loaded": 0}

    parents: dict = {}
    if global_pcodes is not None:
        g = global_pcodes.fillna("").astype(str)
        parents = {(a.upper(), v, _int(l), p): pp for a, l, p, pp, v in
                   zip(g["Location"], g["Admin Level"], g["P-Code"], g["Parent P-Code"], g["Version"])}
    rows = [{"iso3": i[:3], "version": v, "level": int(l), "pcode": p[:100], "name": (n or "")[:1000] or None,
             "parent_pcode": parents.get((i, v, int(l), p)) or None, "first_seen_run_id": run_id}
            for i, v, l, p, n in zip(todo["iso3"], todo["version"], todo["_lvl"], todo["pcode"], todo["names"])]
    _insert(CodPcode, rows, 5000)
    return {"pcodes_loaded": len(rows)}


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


def _build_key(folder: Path, output_dir: Path) -> str:
    try:
        return folder.resolve().relative_to(output_dir.resolve()).as_posix()
    except ValueError:
        return folder.resolve().as_posix()


def load_change_build(folder: Path | None, run_id: str) -> tuple[int | None, dict]:
    """folder: the change-table folder the run used (cod_change_master.csv inside)."""
    if folder is None or not (folder / "cod_change_master.csv").exists():
        return None, {"change_build": "not found"}
    key = _build_key(folder, OUTPUT_DIR)
    b = db.session.execute(select(CodChangeBuild).where(CodChangeBuild.path == key)).scalar_one_or_none()
    if b:
        b.first_used_run_id = min(b.first_used_run_id or run_id, run_id)
        return b.id, {"change_build": key, "change_rows_loaded": 0}

    info = {}
    if (folder / "run_info.json").exists():
        info = json.loads((folder / "run_info.json").read_text(encoding="utf-8"))
    dt = lambda v: datetime.fromisoformat(v) if v else None  # noqa: E731
    df = _read(folder / "cod_change_master.csv")
    b = CodChangeBuild(path=key, started_at=dt(info.get("started")), finished_at=dt(info.get("finished")),
                       tau_match=_float(info.get("tau_match")), tau_same=_float(info.get("tau_same")),
                       only_compare_with_latest=_int(info.get("only_compare_with_latest")),
                       topo_tools_version=info.get("topo_tools_version"), countries=_int(info.get("countries")),
                       n_rows=len(df), run_info_json=json.dumps(info, ensure_ascii=False), first_used_run_id=run_id)
    db.session.add(b)
    db.session.flush()
    g = lambda c: df[c] if c in df else pd.Series("", index=df.index)  # noqa: E731
    rows = [{"build_id": b.id, "iso3": i.upper()[:3], "adm_level": _int(l), "old_version": ov or None,
             "new_version": nv or None, "comparison_type": ct or None, "old_valid_on": ovo or None,
             "new_valid_on": nvo or None, "old_code": (oc or "")[:100] or None, "old_name": (on or "")[:400] or None,
             "new_code": (nc or "")[:100] or None, "new_name": (nn or "")[:400] or None,
             "relationship_class": rc or None, "match_method": mm or None, "a_in_b": _float(a),
             "b_in_a": _float(bb), "similarity": _float(s)}
            for i, l, ov, nv, ct, ovo, nvo, oc, on, nc, nn, rc, mm, a, bb, s in zip(
                g("iso3"), g("adm_level"), g("old_version"), g("new_version"), g("comparison_type"),
                g("old_valid_on"), g("new_valid_on"), g("old_code"), g("old_name"), g("new_code"), g("new_name"),
                g("relationship_class"), g("match_method"), g("a_in_b"), g("b_in_a"), g("similarity"))]
    _insert(CodChange, rows, 5000)
    return b.id, {"change_build": key, "change_rows_loaded": len(rows)}


def load_cod_reference(versions: pd.DataFrame | None, pcodes: pd.DataFrame | None,
                       global_pcodes: pd.DataFrame | None, change_dir: Path | None,
                       run_id: str) -> tuple[int | None, dict]:
    out = {}
    out.update(load_versions(versions, run_id))
    out.update(load_pcodes(pcodes, global_pcodes, run_id))
    build_id, info = load_change_build(change_dir, run_id)
    out.update(info)
    return build_id, out
