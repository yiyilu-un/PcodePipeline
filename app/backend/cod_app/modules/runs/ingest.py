"""Write what a pipeline run produced into the database.

load_results(run, RunFrames) takes the run's DataFrames: scripts/run_pipeline.py passes them directly (through
publish.RunRecorder); ingest_run() reads them from an old run folder written by pipeline versions that produced CSV.
It writes the SCD2 master tables (pcodeppl_onegms_location_master here; the OneGMS lines and HPC in ingest_lines),
pcodeppl_run_template_versions, the COD reference (cod.ingest_cod) and the difference counts against the previous full
run (diff).
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import and_, delete, insert, select, update

from ...extensions import db
from ...orm import scd2
from ...orm.base import utcnow
from ..locations.models import LocationMaster
from .diff import expected_previous, relink_all, store_diff
from .models import Run, TemplateVersion

# extract_onegms_distinct_locations.KEY
KEY = ["PooledFundId", "LocationMappedCode", "LocationName", "LocationLongitude", "LocationLatitude",
       "LocationPCode", "adminLevel"]
MULTI = ["new_code", "new_name", "relationship_class", "match_method", "a_in_b", "b_in_a", "similarity"]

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
    codes = list(dict.fromkeys(c["cod_new_pcode"] for c in cands if c["cod_new_pcode"]))
    if len(codes) == 1:
        name = next(c["cod_new_location_name"] for c in cands if c["cod_new_pcode"] == codes[0])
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
        out.append({"cod_new_pcode": get("new_code", i) or None, "cod_new_location_name": get("new_name", i) or None,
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
    change_dir: Path | None = None                  # change-table folder of an old run (stored on loading)
    change_pair_ids: list[int] | None = None        # the stored change-table pairs the run used (step 3c)
    template_versions: pd.DataFrame | None = None   # COD version per template (step 5)
    hpc: pd.DataFrame | None = None                 # HPC / JIAF severity (step 7)


def _str(df: pd.DataFrame | None) -> pd.DataFrame | None:
    return None if df is None else df.fillna("").astype(str)


def _delete_run(run: Run) -> None:
    s = db.session
    s.execute(delete(TemplateVersion).where(TemplateVersion.run_id == run.id))
    s.delete(run)
    s.flush()


def apply_manifest(run: Run, manifest: dict, run_dir: Path | None) -> None:
    """Run metadata from the run manifest (scripts/run_pipeline.py: Run.manifest)."""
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


def prepare_dist(run_id: str, f: RunFrames) -> tuple[pd.DataFrame, pd.DataFrame | None, pd.DataFrame | None]:
    """(distinct locations with key_hash / line_count / budget_amount / allocation_year, OneGMS lines, line keys)."""
    dist = _str(f.dist).copy()
    missing = [c for c in REQUIRED if c not in dist]
    if missing:
        raise ValueError(f"run {run_id}: distinct table lacks {', '.join(missing)} (older pipeline version)")
    for c in OPTIONAL:
        if c not in dist:
            dist[c] = ""
    levels = _str(f.levels)
    if levels is not None:
        for c in ("OneGMS_AdminLevel", "OneGMS_PCode", "OneGMS_locationName"):
            if c not in levels:
                levels[c] = ""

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
    return dist, levels, keys


def location_ids() -> dict[str, int]:
    """key_hash -> location_id of every location ever seen."""
    M = LocationMaster
    return dict(db.session.execute(select(M.key_hash, M.location_id).distinct()).all())


def load_locations(run: Run, dist: pd.DataFrame) -> dict:
    """Merge the run's locations into pcodeppl_onegms_location_master. A partial run touches only its own funds
    (--fund) or countries (--iso3: it lists every fund but maps only those countries). The caller checks
    is_out_of_order first."""
    M = LocationMaster
    params = json.loads(run.params_json or "{}")
    scope = []
    if params.get("fund"):
        funds = sorted({i for i in (_int(v) for v in dist["PooledFundId"]) if i is not None})
        scope.append(M.pooled_fund_id.in_(funds))
    if params.get("iso3"):
        isos = sorted({str(x).upper() for x in params["iso3"]})
        scope.append(M.iso3.in_(isos))
        dist = dist[dist["ISO3"].str.upper().isin(isos)]

    ids = location_ids()
    next_id = max(ids.values(), default=0) + 1
    rows, n_new, n_candidates = [], 0, 0
    for r in dist.to_dict("records"):
        cands = candidates(r)
        n_candidates += len(cands)
        code, name = suggestion(r, cands)
        location_id = ids.get(r["key_hash"])
        if location_id is None:
            location_id, next_id, n_new = next_id, next_id + 1, n_new + 1
        row = {
            "location_id": location_id, "key_hash": r["key_hash"],
            "pooled_fund_id": _int(r["PooledFundId"]), "pooled_fund_name": r["PooledFundName"],
            "iso3": r["ISO3"][:3] or None, "location_mapped_code": r["LocationMappedCode"],
            "admin_level": _int(r["adminLevel"]), "onegms_pcode": r["LocationPCode"],
            "onegms_location_name": r["LocationName"], "longitude": r["LocationLongitude"],
            "latitude": r["LocationLatitude"], "onegms_parent_pcode": r["ParentPCode"] or None,
            "onegms_parent_location_name": r["ParentName"] or None,
            "allocation_year": r["allocation_year"][:200] or None,
            "onegms_normalized_pcode": r["OneGMS_PCode_Upgraded"] or None,
            "onegms_normalized_parent_pcode": r["OneGMS_ParentPCode_Upgraded"] or None,
            "cod_old_version": r["COD_SourceVersion"] or None, "cod_old_pcode": r["COD_OldPCode"] or None,
            "cod_old_location_name": first_or_join(r["old_name"]) or None,
            "cod_new_version": r["COD_LatestVersion"] or None, "cod_new_pcode": code or None,
            "cod_new_location_name": name or None,
            "relationship_class": first_or_join(r["relationship_class"]) or None,
            "match_method": first_or_join(r["match_method"]) or None,
            "cod_split_pcode": r["COD_SplitPCode"] or None, "cod_split_location_name": r["COD_SplitName"] or None,
            "cod_split_method": r["COD_SplitMethod"] or None, "n_candidates": len(cands),
            "cod_candidates_json": json.dumps(cands, ensure_ascii=False) if cands else None,
            "needs_review": bool(r["COD_ManualReview"]),
            "review_reasons": ",".join(reason_codes(r["COD_ManualReview"])) or None,
            "review_text": r["COD_ManualReview"] or None,
            "line_count": int(r["line_count"]), "budget_amount": float(r["budget_amount"]),
        }
        # canonical: one run writes a coordinate as 34.1531947, the next as 34.1531947000
        row["row_hash"] = scd2.row_hash(_canon(v) for v in row.values())
        rows.append(row)
    added, changed, removed = scd2.merge(M, "key_hash", rows, run.id, and_(*scope) if scope else None)
    return {"new_locations": n_new, "candidates": n_candidates, "location_master": f"+{added} ~{changed} -{removed}"}


def _load_run_lines(run: Run, levels: pd.DataFrame | None, keys: pd.DataFrame | None) -> str:
    """The run's OneGMS lines, each linked to the location of its finest level (call load_locations first)."""
    from .ingest_lines import load_lines
    if levels is None:
        return "no OneGMS lines"
    key_hashes = pd.Series([key_hash(v) for v in keys[KEY].itertuples(index=False, name=None)], index=keys.index)
    load_lines(run, levels, key_hashes.map(location_ids()).where(keys["adminLevel"] != ""))
    return f"lines +{run.lines_added} ~{run.lines_changed} -{run.lines_removed}"


def load_results(run: Run, f: RunFrames, kept_masters: dict | None = None) -> dict:
    """Write what one run produced: the SCD2 master tables (locations, OneGMS lines, HPC), template versions, COD
    reference, the difference counts against the previous run. Does not commit."""
    session = db.session
    run_id = run.id
    dist, levels, keys = prepare_dist(run_id, f)
    mapped = _str(f.mapped)
    if mapped is not None and "COD_ManualReview" not in mapped:
        mapped["COD_ManualReview"] = ""

    run.n_lines = len(levels) if levels is not None else None
    run.n_locations = len(dist)
    run.n_locations_review = int((dist["COD_ManualReview"] != "").sum())
    run.n_lines_review = int((mapped["COD_ManualReview"] != "").sum()) if mapped is not None else None
    run.ingested_at = utcnow()
    session.flush()
    run.previous_run_id = expected_previous(run)

    # ---- COD version per template (step 5), COD reference
    from ..cod.ingest_cod import load_cod_reference
    n_templates = load_template_versions(run_id, _str(f.template_versions))
    session.flush()
    cod_info = load_cod_reference(_str(f.versions), run_id)
    from ..cod.change_pairs import import_folder, mark_used
    pair_ids = f.change_pair_ids
    if pair_ids is None and f.change_dir is not None:   # an old run folder: store its change table first
        stored = import_folder(f.change_dir)
        pair_ids = stored["pair_ids"]
        cod_info.update({"change_pairs_added": stored["pairs_added"], "change_rows_added": stored["rows_added"]})
    if pair_ids:
        mark_used(pair_ids, run_id)
    cod_info["change_pairs"] = len(pair_ids or [])

    # ---- SCD2 master tables
    from .ingest_lines import is_out_of_order, load_hpc
    location_info = {"new_locations": 0, "candidates": 0, "location_master": "not loaded"}
    if kept_masters is not None:
        for k, v in kept_masters.items():
            setattr(run, k, v)
        masters_info = "kept (newer runs build on them)"
    elif is_out_of_order(run):
        run.lines_loaded = False
        masters_info = "skipped: older than the newest loaded run (flask cod rebuild-lines)"
    else:
        location_info = load_locations(run, dist)
        masters_info = _load_run_lines(run, levels, keys)
        if f.hpc is not None:
            load_hpc(run, _str(f.hpc))
            masters_info += f"; hpc +{run.hpc_added} ~{run.hpc_changed} -{run.hpc_removed}"
        run.lines_loaded = True

    session.flush()
    # the HPC table shows the match of the newest run (this run's status only becomes ok after this function)
    from ..hpc.matching import refresh_hpc_match
    from .service import latest_run_id
    if run_id >= (latest_run_id() or ""):
        match_info = refresh_hpc_match(run_id)
        if f.hpc is not None:
            masters_info += f"; hpc matched {match_info['hpc_matched']}"
    diff = store_diff(run)
    relinked = [r for r in relink_all() if r != run_id]
    return {"run_id": run_id, "previous_run_id": run.previous_run_id, "locations": len(dist), **location_info,
            "locations_review": run.n_locations_review, "lines": run.n_lines, "templates": n_templates,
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
    return RunFrames(
        dist=_read(dist_path), levels=read_levels(run_dir), mapped=opt("curated/onegms_cod_mapped.csv"),
        versions=opt("staged/cod_versions.csv"),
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
    from .ingest_lines import MASTER_MODELS, load_hpc
    session = db.session
    runs = session.execute(select(Run).order_by(Run.id)).scalars().all()
    folders: dict[str, Path] = {}
    for run in runs:
        run_dir = Path(run.run_dir or "")
        if (run_dir / "curated" / "onegms_distinct_locations.csv").exists() and read_levels(run_dir) is not None:
            folders[run.id] = run_dir
    no_files = [r.id for r in runs if r.lines_loaded and r.id not in folders]
    if no_files:
        raise ValueError(f"cannot rebuild: runs {', '.join(no_files)} have no files to replay")
    for model in MASTER_MODELS:
        session.execute(delete(model))
    session.execute(update(Run).values(**{k: (False if k == "lines_loaded" else None) for k in MASTER_COUNTS}))
    out = []
    for run in runs:
        if run.id not in folders:
            out.append((run.id, "no files to replay"))
            continue
        f = read_run_folder(folders[run.id])
        dist, levels, keys = prepare_dist(run.id, f)
        load_locations(run, dist)
        info = _load_run_lines(run, levels, keys)
        if f.hpc is not None:
            load_hpc(run, f.hpc)
            info += f"; hpc +{run.hpc_added} ~{run.hpc_changed} -{run.hpc_removed}"
        run.lines_loaded = True
        session.flush()
        out.append((run.id, info))
    for run in runs:
        store_diff(run)
    from ..hpc.matching import refresh_hpc_match
    from .service import latest_run_id
    newest = latest_run_id()
    if newest:
        refresh_hpc_match(newest)
    session.commit()
    return out
