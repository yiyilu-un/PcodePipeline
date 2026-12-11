"""Write what a pipeline run produced into the database.

load_results(run, RunFrames) takes the run's DataFrames: scripts/run_pipeline.py passes them directly (through
publish.RunRecorder); ingest_run() reads them from an old run folder written by pipeline versions that produced CSV.
It writes pcodeppl_onegms_locations_distinct (new identities only), pcodeppl_run_location_results / _candidates,
pcodeppl_run_template_versions, the COD reference (cod.ingest_cod), the SCD2 master tables (ingest_lines) and the
diff against the previous full run (diff).
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import delete, insert, select, update

from ...extensions import db
from ...orm.base import utcnow
from ..locations.models import Location, LocationCandidate, LocationResult
from .diff import expected_previous, relink_all, store_diff
from .models import Run, RunDiff, RunStep, TemplateVersion

# extract_onegms_distinct_locations.KEY
KEY = ["PooledFundId", "LocationMappedCode", "LocationName", "LocationLongitude", "LocationLatitude",
       "LocationPCode", "adminLevel"]
MULTI = ["new_code", "new_name", "relationship_class", "match_method", "a_in_b", "b_in_a", "similarity"]
HASHED = ["OneGMS_PCode_Upgraded", "COD_SourceVersion", "COD_LatestVersion", "COD_OldPCode", "old_name", *MULTI,
          "COD_SplitPCode", "COD_SplitName", "COD_SplitMethod", "COD_ManualReview"]

# COD_ManualReview text (map_onegms_pcodes_to_latest.map_distinct, resolve_splits.resolve) -> reason code.
# Order matters: first match per "; "-separated part wins.
REASONS: list[tuple[str, re.Pattern]] = [
    ("NAME_MATCH", re.compile(r"^matched by name: ")),   # before NOT_IN_LATEST / NO_CHANGE_ROW: its text has both
    ("NO_COD", re.compile(r"^no COD for ")),
    ("NO_PCODE", re.compile(r"^no P-code in the row")),
    ("NO_SOURCE_VERSION", re.compile(r"^no final_cod_version")),
    ("VERSION_CONFLICT", re.compile(r"^final_cod_version differs")),
    ("LEVEL_MISSING", re.compile(r"^admin\d+ does not exist in latest")),
    ("NOT_IN_LATEST", re.compile(r" not in latest COD ")),
    ("NO_COMPARISON", re.compile(r"^no comparison ")),
    ("NO_CHANGE_ROW", re.compile(r" not in change table ")),
    ("REMOVED", re.compile(r"^removed")),
    ("MERGE", re.compile(r"^merge")),
    ("SPLIT_UNRESOLVED", re.compile(r"^split")),
    ("COMPLEX", re.compile(r"^complex")),
    ("NAME_DIFF", re.compile(r"^name differs")),
    ("LARGEST_AREA_HINT", re.compile(r"^largest area share")),
]


def _split_reasons(text: str) -> list[str]:
    """Split on ';' outside parentheses: split reasons carry '(...; it falls in X)'."""
    parts, buf, depth = [], [], 0
    for ch in text or "":
        depth += (ch == "(") - (ch == ")")
        if ch == ";" and depth <= 0:
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf).strip())
    return [p for p in parts if p]


def reason_codes(text: str) -> list[str]:
    out: list[str] = []
    for part in _split_reasons(text):
        code = next((c for c, rx in REASONS if rx.search(part)), "OTHER")
        if code == "LARGEST_AREA_HINT":   # second half of a split reason, not a reason of its own
            continue
        if code not in out:
            out.append(code)
    return out


_NUM = re.compile(r"^-?\d+(\.\d+)?$")


def _canon(v) -> str:
    """Identity value: trimmed; numbers without trailing zeros ('34.1531947000' == '34.1531947', '1.0' == '1').
    Run folders differ in how they write coordinates."""
    t = "" if v is None else str(v).strip()
    if "." in t and _NUM.match(t):   # decimals only: leading zeros of P-codes like '0101' matter
        t = t.rstrip("0").rstrip(".")
        if t in ("", "-", "-0"):
            t = "0"
    return t


def key_hash(values) -> str:
    """Location identity: hash of the canonical KEY values."""
    return _hash(_canon(v) for v in values)


def _hash(values) -> str:
    return hashlib.sha256("\x1f".join("" if v is None else str(v) for v in values).encode("utf-8")).hexdigest()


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


def _dt(v):
    try:
        return datetime.fromisoformat(v) if v else None
    except ValueError:
        return None


def _read(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False, na_filter=False, encoding="utf-8-sig")


def read_levels(run_dir: Path) -> pd.DataFrame | None:
    """Every OneGMS line of the run: staged/onegms_locations_levels.csv, else curated/onegms_cod_mapped.csv
    (which, for a --iso3 run, only holds the mapped countries)."""
    for rel in ("staged/onegms_locations_levels.csv", "curated/onegms_cod_mapped.csv"):
        path = run_dir / rel
        if path.exists():
            df = _read(path)
            for c in ("OneGMS_AdminLevel", "OneGMS_PCode", "OneGMS_locationName"):
                if c not in df:
                    df[c] = ""
            return df
    return None


def line_keys(mapped: pd.DataFrame) -> pd.DataFrame:
    """Per OneGMS line: the distinct-location KEY of its finest level (same rule as
    extract_onegms_distinct_locations.keyed) and its budget. Same index as mapped."""
    lv = mapped["OneGMS_AdminLevel"].str.strip()
    lon = pd.Series("", index=mapped.index)
    lat = pd.Series("", index=mapped.index)
    for i in range(1, 7):
        at = lv == str(i)
        if f"Location{i}Longitude" in mapped:
            lon[at] = mapped.loc[at, f"Location{i}Longitude"].str.strip()
            lat[at] = mapped.loc[at, f"Location{i}Latitude"].str.strip()
    return pd.DataFrame({
        "PooledFundId": mapped["PooledFundId"].str.strip(),
        "LocationMappedCode": mapped["LocationMappedCode"].str.strip(),
        "LocationName": mapped["OneGMS_locationName"].str.strip(),
        "LocationLongitude": lon, "LocationLatitude": lat,
        "LocationPCode": mapped["OneGMS_PCode"].str.strip(),
        "adminLevel": lv,
        "budget": pd.to_numeric(mapped["BudgetAmount"], errors="coerce").fillna(0.0)
        if "BudgetAmount" in mapped else 0.0,
    }, index=mapped.index)


def line_stats(keys: pd.DataFrame) -> pd.DataFrame:
    """Lines and budget per location identity (canonical KEY hash: the mapped and the distinct table of one run
    may write coordinates differently)."""
    k = keys.assign(key_hash=[key_hash(v) for v in keys[KEY].itertuples(index=False, name=None)])
    return k.groupby("key_hash", sort=False).agg(line_count=("budget", "size"),
                                                 budget_amount=("budget", "sum")).reset_index()


def join_years(years) -> str:
    """AllocationYear values: '2024|2025'."""
    return "|".join(sorted({str(y).strip() for y in years if str(y).strip()}, key=lambda y: (len(y), y)))


def location_years(levels: pd.DataFrame, keys: pd.DataFrame) -> pd.DataFrame:
    """AllocationYear per location identity, from every level of every OneGMS line (as
    extract_onegms_distinct_locations lists every filled level: Location<i>Name/Longitude/Latitude/PCode), plus each
    line's finest level (keys, from line_keys). Columns key_hash, allocation_year."""
    if "AllocationYear" not in levels:
        return pd.DataFrame(columns=["key_hash", "allocation_year"])
    year = levels["AllocationYear"].str.strip()
    s = lambda c: levels[c].str.strip() if c in levels else pd.Series("", index=levels.index)  # noqa: E731
    parts = [keys[KEY].assign(year=year)]
    for i in range(1, 7):
        part = pd.DataFrame({"PooledFundId": s("PooledFundId"), "LocationMappedCode": s("LocationMappedCode"),
                             "LocationName": s(f"Location{i}Name"), "LocationLongitude": s(f"Location{i}Longitude"),
                             "LocationLatitude": s(f"Location{i}Latitude"), "LocationPCode": s(f"Location{i}PCode"),
                             "adminLevel": str(i), "year": year})
        parts.append(part[(part["LocationName"] != "") | (part["LocationPCode"] != "")])
    k = pd.concat(parts, ignore_index=True)
    k = k[k["year"] != ""].drop_duplicates()
    k["key_hash"] = [key_hash(v) for v in k[KEY].itertuples(index=False, name=None)]
    return k.groupby("key_hash", sort=False)["year"].agg(join_years).rename("allocation_year").reset_index()


def suggestion(r: dict, cands: list[dict]) -> tuple[str, str]:
    """The single latest P-code the pipeline proposes: the split resolved by map point, else the only candidate."""
    if r.get("COD_SplitPCode"):
        return r["COD_SplitPCode"], r.get("COD_SplitName", "")
    codes = list(dict.fromkeys(c["new_code"] for c in cands if c["new_code"]))
    if len(codes) == 1:
        name = next(c["new_name"] for c in cands if c["new_code"] == codes[0])
        return codes[0], name
    return "", ""


def candidates(r: dict) -> list[dict]:
    parts = {f: (r.get(f) or "").split("|") if r.get(f) else [] for f in MULTI}
    n = max((len(v) for v in parts.values()), default=0)
    get = lambda f, i: parts[f][i] if i < len(parts[f]) else ""  # noqa: E731
    out = []
    for i in range(n):
        if not get("new_code", i) and not get("relationship_class", i):
            continue
        out.append({"seq": i, "new_code": get("new_code", i) or None, "new_name": get("new_name", i) or None,
                    "relationship_class": get("relationship_class", i) or None,
                    "a_in_b": _float(get("a_in_b", i)), "b_in_a": _float(get("b_in_a", i)),
                    "similarity": _float(get("similarity", i))})
    return out


def first_or_join(v: str) -> str:
    """'split|split|split' -> 'split'; mixed values stay |-joined."""
    vals = list(dict.fromkeys(x for x in (v or "").split("|") if x))
    return "|".join(vals)


def _chunks(rows: list, n: int = 2000):
    for i in range(0, len(rows), n):
        yield rows[i:i + n]


# the distinct table must have these (older run folders without mapping columns are not loadable)
REQUIRED = KEY + ["PooledFundName", "ISO3", "OneGMS_PCode_Upgraded", "COD_ManualReview"]
OPTIONAL = ["ParentPCode", "ParentName", "OneGMS_ParentPCode_Upgraded", "COD_SourceVersion", "COD_LatestVersion", "COD_OldPCode", *MULTI, "old_name",
            "COD_SplitPCode", "COD_SplitName", "COD_SplitMethod"]


@dataclass
class RunFrames:
    """Everything a run produced that goes into the database. The pipeline passes its DataFrames directly;
    ingest_run() reads them from an old run folder. All frames hold strings ("" for empty)."""
    dist: pd.DataFrame                              # distinct locations + mapping columns (step 6)
    levels: pd.DataFrame | None = None              # every OneGMS line + OneGMS_* columns (step 3)
    mapped: pd.DataFrame | None = None              # OneGMS lines + COD_ManualReview (step 6), for review counts
    versions: pd.DataFrame | None = None            # COD version table (step 2)
    pcodes: pd.DataFrame | None = None              # COD P-codes per version (step 4)
    global_pcodes: pd.DataFrame | None = None       # HDX global_pcodes (parents of the latest P-codes)
    change_dir: Path | None = None                  # change-table folder used (step 3c)
    template_versions: pd.DataFrame | None = None   # COD version per template (step 5)
    hpc: pd.DataFrame | None = None                 # HPC / JIAF severity (step 7)


def _str(df: pd.DataFrame | None) -> pd.DataFrame | None:
    return None if df is None else df.fillna("").astype(str)


def _delete_run(run: Run) -> None:
    s = db.session
    result_ids = select(LocationResult.id).where(LocationResult.run_id == run.id)
    s.execute(delete(LocationCandidate).where(LocationCandidate.result_id.in_(result_ids)))
    s.execute(delete(LocationResult).where(LocationResult.run_id == run.id))
    s.execute(delete(RunDiff).where(RunDiff.run_id == run.id))
    s.execute(delete(TemplateVersion).where(TemplateVersion.run_id == run.id))
    s.execute(delete(RunStep).where(RunStep.run_id == run.id))
    s.delete(run)
    s.flush()


def apply_manifest(run: Run, manifest: dict, run_dir: Path | None) -> None:
    """Run metadata and steps from the run manifest (scripts/run_pipeline.py: Run.manifest)."""
    params = manifest.get("parameters", {})
    run.status = manifest.get("status") or "running"
    run.started_at = _dt(manifest.get("started"))
    run.finished_at = _dt(manifest.get("finished"))
    run.git_commit = manifest.get("git_commit")
    run.python_version = manifest.get("python")
    run.run_dir = str(Path(run_dir).resolve()) if run_dir else None
    run.params_json = json.dumps(params, ensure_ascii=False, default=str)
    run.sources_json = json.dumps(manifest.get("sources", {}), ensure_ascii=False, default=str)
    run.manifest_json = json.dumps(manifest, ensure_ascii=False, default=str)
    run.is_full = not params.get("fund") and not params.get("iso3")
    if run.lines_loaded is None:
        run.lines_loaded = False
    db.session.execute(delete(RunStep).where(RunStep.run_id == run.id))
    for i, st in enumerate(manifest.get("steps", [])):
        details = {k: v for k, v in st.items() if k not in ("step", "status", "rows", "seconds")}
        db.session.add(RunStep(run_id=run.id, seq=i, step=str(st.get("step", ""))[:200], status=st.get("status"),
                               rows=_int(st.get("rows")), seconds=_float(st.get("seconds")),
                               details_json=json.dumps(details, ensure_ascii=False, default=str)))


def _refresh_parents(seen: pd.DataFrame, run_id: str) -> None:
    """Locations seen again: take this run's OneGMS parent when it differs, unless a newer run already saw the
    location (loading an old run folder must not overwrite a newer parent). Run folders without the parent columns
    leave the stored parent unchanged."""
    if seen.empty or not ((seen["ParentPCode"] != "") | (seen["ParentName"] != "")).any():
        return
    stored = {i: (p, n, last) for i, p, n, last in db.session.execute(
        select(Location.id, Location.parent_pcode, Location.parent_name, Location.last_seen_run_id))}
    rows = []
    for loc_id, pc, pn in zip(seen["location_id"], seen["ParentPCode"], seen["ParentName"]):
        old_pc, old_pn, last = stored[int(loc_id)]
        new_pc, new_pn = pc or None, pn or None
        if (last is None or last <= run_id) and (old_pc, old_pn) != (new_pc, new_pn):
            rows.append({"id": int(loc_id), "parent_pcode": new_pc, "parent_name": new_pn})
    for chunk in _chunks(rows):
        db.session.execute(update(Location), chunk)


def _refresh_years(seen: pd.DataFrame, run_id: str) -> None:
    """Locations seen again: take this run's allocation years, unless a newer run already saw the location."""
    stored = {i: (y, last) for i, y, last in db.session.execute(
        select(Location.id, Location.allocation_year, Location.last_seen_run_id))}
    rows = []
    for loc_id, years in zip(seen["location_id"], seen["allocation_year"]):
        old, last = stored[int(loc_id)]
        if (last is None or last <= run_id) and old != (years[:200] or None):
            rows.append({"id": int(loc_id), "allocation_year": years[:200] or None})
    for chunk in _chunks(rows):
        db.session.execute(update(Location), chunk)


def load_results(run: Run, f: RunFrames, kept_masters: dict | None = None) -> dict:
    """Write what one run produced: location identities, results + candidates, template versions, COD reference,
    SCD2 master tables (OneGMS lines, HPC), the diff against the previous run. Does not commit."""
    session = db.session
    run_id = run.id
    dist = _str(f.dist).copy()
    missing = [c for c in REQUIRED if c not in dist]
    if missing:
        raise ValueError(f"run {run_id}: distinct table lacks {', '.join(missing)} (older pipeline version)")
    for c in OPTIONAL:
        if c not in dist:
            dist[c] = ""
    levels, mapped = _str(f.levels), _str(f.mapped)
    for df in (levels, mapped):
        if df is not None:
            for c in ("OneGMS_AdminLevel", "OneGMS_PCode", "OneGMS_locationName", "COD_ManualReview"):
                if c not in df:
                    df[c] = ""

    keys = line_keys(levels) if levels is not None else None
    dist["key_hash"] = [key_hash(v) for v in dist[KEY].itertuples(index=False, name=None)]
    if dist["key_hash"].duplicated().any():
        raise ValueError("distinct table is not unique on KEY")
    if keys is not None:
        dist = dist.merge(line_stats(keys), on="key_hash", how="left")
        dist = dist.merge(location_years(levels, keys), on="key_hash", how="left")
    else:
        dist["line_count"], dist["budget_amount"], dist["allocation_year"] = 0, 0.0, ""
    dist["line_count"] = dist["line_count"].fillna(0).astype(int)
    dist["budget_amount"] = dist["budget_amount"].fillna(0.0).round(2)
    dist["allocation_year"] = dist["allocation_year"].fillna("")

    run.n_lines = len(levels) if levels is not None else None
    run.n_locations = len(dist)
    run.n_locations_review = int((dist["COD_ManualReview"] != "").sum())
    run.n_lines_review = int((mapped["COD_ManualReview"] != "").sum()) if mapped is not None else None
    run.ingested_at = utcnow()
    session.flush()
    run.previous_run_id = expected_previous(run)

    # ---- location identities
    known = dict(session.execute(select(Location.key_hash, Location.id)).all())
    new = dist[~dist["key_hash"].isin(known)]
    new_rows = [{
        "key_hash": r["key_hash"], "pooled_fund_id": _int(r["PooledFundId"]), "pooled_fund_name": r["PooledFundName"],
        "iso3": r["ISO3"][:3] or None, "location_mapped_code": r["LocationMappedCode"],
        "location_name": r["LocationName"], "longitude": r["LocationLongitude"], "latitude": r["LocationLatitude"],
        "location_pcode": r["LocationPCode"], "admin_level": _int(r["adminLevel"]),
        "parent_pcode": r["ParentPCode"] or None, "parent_name": r["ParentName"] or None,
        "allocation_year": r["allocation_year"][:200] or None,
        "first_seen_run_id": run_id, "last_seen_run_id": run_id,
    } for r in new.to_dict("records")]
    for chunk in _chunks(new_rows):
        session.execute(insert(Location), chunk)
    if new_rows:
        known = dict(session.execute(select(Location.key_hash, Location.id)).all())
    dist["location_id"] = dist["key_hash"].map(known)
    _refresh_parents(dist[~dist["key_hash"].isin(new["key_hash"])], run_id)
    if keys is not None:
        _refresh_years(dist[~dist["key_hash"].isin(new["key_hash"])], run_id)
    seen_ids = [int(x) for x in dist.loc[~dist["key_hash"].isin(new["key_hash"]), "location_id"]]
    for chunk in _chunks(seen_ids, 1000):
        session.execute(update(Location).where(Location.id.in_(chunk),
                                               (Location.last_seen_run_id < run_id) | Location.last_seen_run_id.is_(None))
                        .values(last_seen_run_id=run_id))
        session.execute(update(Location).where(Location.id.in_(chunk), Location.first_seen_run_id > run_id)
                        .values(first_seen_run_id=run_id))

    # ---- results + candidates
    result_rows, cand_by_loc = [], {}
    for r in dist.to_dict("records"):
        cands = candidates(r)
        code, name = suggestion(r, cands)
        reasons = reason_codes(r["COD_ManualReview"])
        loc_id = int(r["location_id"])
        cand_by_loc[loc_id] = cands
        result_rows.append({
            "run_id": run_id, "location_id": loc_id,
            "pcode_upgraded": r["OneGMS_PCode_Upgraded"] or None,
            "parent_pcode_upgraded": r["OneGMS_ParentPCode_Upgraded"] or None,
            "source_version": r["COD_SourceVersion"] or None, "latest_version": r["COD_LatestVersion"] or None,
            "old_pcode": r["COD_OldPCode"] or None, "old_name": first_or_join(r["old_name"]) or None,
            "relationship_class": first_or_join(r["relationship_class"]) or None,
            "match_method": first_or_join(r["match_method"]) or None,
            "split_pcode": r["COD_SplitPCode"] or None, "split_name": r["COD_SplitName"] or None,
            "split_method": r["COD_SplitMethod"] or None,
            "suggested_pcode": code or None, "suggested_name": name or None, "n_candidates": len(cands),
            "needs_review": bool(r["COD_ManualReview"]), "review_reasons": ",".join(reasons) or None,
            "review_text": r["COD_ManualReview"] or None,
            "line_count": int(r["line_count"]), "budget_amount": float(r["budget_amount"]),
            "result_hash": _hash(r[c] for c in HASHED),
        })
    for chunk in _chunks(result_rows):
        session.execute(insert(LocationResult), chunk)
    rid = dict(session.execute(select(LocationResult.location_id, LocationResult.id)
                               .where(LocationResult.run_id == run_id)).all())
    cand_rows = [{"result_id": rid[loc], **c} for loc, cs in cand_by_loc.items() for c in cs]
    for chunk in _chunks(cand_rows):
        session.execute(insert(LocationCandidate), chunk)

    # ---- COD version per template (step 5)
    n_templates = load_template_versions(run_id, _str(f.template_versions))
    session.flush()

    # ---- COD reference, SCD2 master tables, diff
    from ..cod.ingest_cod import load_cod_reference
    from .ingest_lines import is_out_of_order, load_hpc, load_lines
    run.change_build_id, cod_info = load_cod_reference(_str(f.versions), _str(f.pcodes), _str(f.global_pcodes),
                                                       f.change_dir, run_id)

    if kept_masters is not None:
        for k, v in kept_masters.items():
            setattr(run, k, v)
        masters_info = "kept (newer runs build on them)"
    elif is_out_of_order(run):
        run.lines_loaded = False
        masters_info = "skipped: older than the newest loaded run (flask cod rebuild-lines)"
    else:
        if levels is not None:
            key_hashes = pd.Series([key_hash(v) for v in keys[KEY].itertuples(index=False, name=None)],
                                   index=keys.index)
            load_lines(run, levels, key_hashes.map(known).where(keys["adminLevel"] != ""))
        if f.hpc is not None:
            load_hpc(run, _str(f.hpc))
        run.lines_loaded = levels is not None or f.hpc is not None
        masters_info = (f"lines +{run.lines_added} ~{run.lines_changed} -{run.lines_removed}"
                        if levels is not None else "no OneGMS lines")
        if f.hpc is not None:
            masters_info += f"; hpc +{run.hpc_added} ~{run.hpc_changed} -{run.hpc_removed}"

    session.flush()
    diff = store_diff(run)
    relinked = [r for r in relink_all() if r != run_id]
    return {"run_id": run_id, "previous_run_id": run.previous_run_id, "locations": len(dist),
            "new_locations": len(new_rows), "locations_review": run.n_locations_review, "lines": run.n_lines,
            "candidates": len(cand_rows), "templates": n_templates,
            "diff": (f"+{diff['added']} -{diff['removed']} ~{diff['changed']} "
                     f"(mapping {diff['mapping_changed']}, review resolved {diff['review_resolved']}, "
                     f"new review {diff['review_new']})") if diff else "no previous run",
            "master_tables": masters_info, **cod_info,
            "relinked_runs": ", ".join(relinked) or "-"}


TEMPLATE_COLUMNS = {
    "Fund ID": ("pooled_fund_id", "int"), "Pooled fund": ("pooled_fund_name", 200), "ISO3": ("iso3", 3),
    "AllocationYear": ("allocation_year", "int"), "LocationMappedCode": ("location_mapped_code", 50),
    "Latest COD version": ("latest_cod_version", 20), "Candidate historical COD version(s)": ("candidate_versions", 200),
    "Candidate version validity": ("candidate_validity", 1000), "Mapping status": ("mapping_status", 50),
    "final_cod_version": ("final_cod_version", 50), "Location records": ("location_records", "int"),
    "pcode_rows": ("pcode_rows", "int"), "Country match rule": ("country_match_rule", 100), "note": ("note", 2000),
}


def load_template_versions(run_id: str, vtab: pd.DataFrame | None) -> int:
    if vtab is None:
        return 0
    rows = []
    for r in vtab.to_dict("records"):
        row = {"run_id": run_id}
        for col, (attr, kind) in TEMPLATE_COLUMNS.items():
            v = str(r.get(col, "") or "").strip()
            row[attr] = _int(v) if kind == "int" else (v[:kind] or None)
        rows.append(row)
    for chunk in _chunks(rows):
        db.session.execute(insert(TemplateVersion), chunk)
    return len(rows)


def read_run_folder(run_dir: Path) -> RunFrames:
    """The frames of an old run folder (pipeline versions that wrote CSV files)."""
    dist_path = run_dir / "curated" / "onegms_distinct_locations.csv"
    if not dist_path.exists():
        raise ValueError(f"run {run_dir.name} has no curated/onegms_distinct_locations.csv (older pipeline version)")
    opt = lambda rel: _read(run_dir / rel) if (run_dir / rel).exists() else None  # noqa: E731
    gp = run_dir / "raw" / "global_pcodes.csv.gz"
    return RunFrames(
        dist=_read(dist_path), levels=read_levels(run_dir), mapped=opt("curated/onegms_cod_mapped.csv"),
        versions=opt("staged/cod_versions.csv"), pcodes=opt("staged/cod_pcodes.csv"),
        global_pcodes=pd.read_csv(gp, dtype=str, keep_default_na=False, na_filter=False) if gp.exists() else None,
        template_versions=opt("curated/location_master_year_cod_versions.csv"), hpc=opt("raw/hpc.csv"),
    )


def ingest_run(run_dir: str | Path, replace: bool = False) -> dict:
    """Load an old run folder (written by pipeline versions that produced CSV files)."""
    from ..cod.ingest_cod import change_folder
    run_dir = Path(run_dir)
    manifest_path = run_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"{manifest_path} not found")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    run_id = manifest.get("run_id") or run_dir.name
    if manifest.get("status") != "ok":
        raise ValueError(f"run {run_id} has status {manifest.get('status')!r}; only finished runs are ingested")
    frames = read_run_folder(run_dir)
    frames.change_dir = change_folder(manifest, run_dir)

    session = db.session
    existing = session.get(Run, run_id)
    if existing and not replace:
        raise ValueError(f"run {run_id} is already ingested (use --replace to load it again)")
    kept = None
    if existing:
        from .ingest_lines import newest_loaded, undo_masters
        if existing.lines_loaded and newest_loaded() == run_id:
            undo_masters(run_id)
        elif existing.lines_loaded:   # a newer run is built on top of these rows: keep them as they are
            kept = {k: getattr(existing, k) for k in MASTER_COUNTS}
        _delete_run(existing)

    run = Run(id=run_id, lines_loaded=False)
    session.add(run)
    apply_manifest(run, manifest, run_dir)
    summary = load_results(run, frames, kept_masters=kept)
    session.commit()
    return summary


MASTER_COUNTS = ["lines_loaded", "lines_added", "lines_changed", "lines_removed", "hpc_added", "hpc_changed",
                 "hpc_removed"]


def rebuild_lines() -> list[tuple[str, str]]:
    """Clear the SCD2 master tables and replay every run in order from its folder (after loading old run folders
    out of order). Refused when a run's data exists only in the database (runs written directly by the pipeline):
    their history cannot be replayed from files."""
    from .ingest_lines import MASTER_MODELS, load_hpc, load_lines
    session = db.session
    runs = session.execute(select(Run).order_by(Run.id)).scalars().all()
    no_files = [r.id for r in runs if r.lines_loaded and read_levels(Path(r.run_dir or "")) is None]
    if no_files:
        raise ValueError(f"cannot rebuild: runs {', '.join(no_files)} have no files to replay")
    for model in MASTER_MODELS:
        session.execute(delete(model))
    session.execute(update(Run).values(**{k: (False if k == "lines_loaded" else None) for k in MASTER_COUNTS}))
    known = dict(session.execute(select(Location.key_hash, Location.id)).all())
    out = []
    for run in runs:
        run_dir = Path(run.run_dir or "")
        levels = read_levels(run_dir)
        if levels is None:
            out.append((run.id, "no onegms_locations_levels.csv"))
            continue
        keys = line_keys(levels)
        key_hashes = pd.Series([key_hash(v) for v in keys[KEY].itertuples(index=False, name=None)], index=keys.index)
        load_lines(run, levels, key_hashes.map(known).where(keys["adminLevel"] != ""))
        info = f"lines +{run.lines_added} ~{run.lines_changed} -{run.lines_removed}"
        if (run_dir / "raw" / "hpc.csv").exists():
            load_hpc(run, _read(run_dir / "raw" / "hpc.csv"))
            info += f"; hpc +{run.hpc_added} ~{run.hpc_changed} -{run.hpc_removed}"
        run.lines_loaded = True
        session.flush()
        out.append((run.id, info))
    session.commit()
    return out
