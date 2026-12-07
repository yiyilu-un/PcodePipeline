"""Load one pipeline run folder (output/runs/<run_id>) into the database.

Reads manifest.json, curated/onegms_distinct_locations.csv, staged/onegms_locations_levels.csv (every OneGMS line;
else curated/onegms_cod_mapped.csv) and curated/onegms_cod_mapped.csv (review counts). Writes
pcodeppl_runs, pcodeppl_run_steps, pcodeppl_onegms_locations_distinct (new identities only), pcodeppl_run_location_results and pcodeppl_run_location_candidates.
Also loads the COD reference data the run saw (cod.ingest_cod), the OneGMS line history (ingest_lines) and
the diff against the previous full run (diff).
Re-ingesting a run needs replace=True: its results are deleted and loaded again.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import delete, insert, select, update

from ...extensions import db
from ...orm.base import utcnow
from ..locations.models import Location, LocationCandidate, LocationResult
from .diff import expected_previous, relink_all, store_diff
from .models import Run, RunDiff, RunStep

# extract_onegms_distinct_locations.KEY
KEY = ["PooledFundId", "LocationMappedCode", "LocationName", "LocationLongitude", "LocationLatitude",
       "LocationPCode", "adminLevel"]
MULTI = ["new_code", "new_name", "relationship_class", "match_method", "a_in_b", "b_in_a", "similarity"]
HASHED = ["OneGMS_PCode_Upgraded", "COD_SourceVersion", "COD_LatestVersion", "COD_OldPCode", "old_name", *MULTI,
          "COD_SplitPCode", "COD_SplitName", "COD_SplitMethod", "COD_ManualReview"]

# COD_ManualReview text (map_onegms_pcodes_to_latest.map_distinct, resolve_splits.resolve) -> reason code.
# Order matters: first match per "; "-separated part wins.
REASONS: list[tuple[str, re.Pattern]] = [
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
OPTIONAL = ["COD_SourceVersion", "COD_LatestVersion", "COD_OldPCode", *MULTI, "old_name",
            "COD_SplitPCode", "COD_SplitName", "COD_SplitMethod"]


def _delete_run(run: Run) -> None:
    s = db.session
    result_ids = select(LocationResult.id).where(LocationResult.run_id == run.id)
    s.execute(delete(LocationCandidate).where(LocationCandidate.result_id.in_(result_ids)))
    s.execute(delete(LocationResult).where(LocationResult.run_id == run.id))
    s.execute(delete(RunDiff).where(RunDiff.run_id == run.id))
    s.execute(delete(RunStep).where(RunStep.run_id == run.id))
    s.delete(run)
    s.flush()


def ingest_run(run_dir: str | Path, replace: bool = False) -> dict:
    run_dir = Path(run_dir)
    manifest_path = run_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"{manifest_path} not found")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    run_id = manifest.get("run_id") or run_dir.name
    if manifest.get("status") != "ok":
        raise ValueError(f"run {run_id} has status {manifest.get('status')!r}; only finished runs are ingested")
    dist_path = run_dir / "curated" / "onegms_distinct_locations.csv"
    if not dist_path.exists():
        raise ValueError(f"run {run_id} has no curated/onegms_distinct_locations.csv (older pipeline version)")
    dist = _read(dist_path)
    missing = [c for c in REQUIRED if c not in dist]
    if missing:
        raise ValueError(f"run {run_id}: distinct table lacks {', '.join(missing)} (older pipeline version)")
    for c in OPTIONAL:
        if c not in dist:
            dist[c] = ""

    session = db.session
    existing = session.get(Run, run_id)
    if existing and not replace:
        raise ValueError(f"run {run_id} is already ingested (use --replace to load it again)")
    kept_lines = None
    if existing:
        from .ingest_lines import newest_loaded, undo_lines
        if existing.lines_loaded and newest_loaded() == run_id:
            undo_lines(run_id)
        elif existing.lines_loaded:   # a newer run is built on top of these lines: keep them as they are
            kept_lines = (existing.lines_added, existing.lines_changed, existing.lines_removed)
        _delete_run(existing)

    mapped_path = run_dir / "curated" / "onegms_cod_mapped.csv"
    mapped = _read(mapped_path) if mapped_path.exists() else None
    if mapped is not None and "COD_ManualReview" not in mapped:
        mapped["COD_ManualReview"] = ""
    levels = read_levels(run_dir)
    keys = None
    if levels is not None:
        keys = line_keys(levels)
    else:
        dist["line_count"], dist["budget_amount"] = 0, 0.0
    dist["key_hash"] = [key_hash(v) for v in dist[KEY].itertuples(index=False, name=None)]
    if dist["key_hash"].duplicated().any():
        raise ValueError("distinct table is not unique on KEY")
    if keys is not None:
        dist = dist.merge(line_stats(keys), on="key_hash", how="left")
    dist["line_count"] = dist["line_count"].fillna(0).astype(int)
    dist["budget_amount"] = dist["budget_amount"].fillna(0.0).round(2)

    params = manifest.get("parameters", {})
    run = Run(
        id=run_id, status=manifest["status"], started_at=_dt(manifest.get("started")),
        finished_at=_dt(manifest.get("finished")), git_commit=manifest.get("git_commit"),
        python_version=manifest.get("python"), run_dir=str(run_dir.resolve()),
        params_json=json.dumps(params, ensure_ascii=False),
        sources_json=json.dumps(manifest.get("sources", {}), ensure_ascii=False),
        manifest_json=json.dumps(manifest, ensure_ascii=False),
        is_full=not params.get("fund") and not params.get("iso3"),
        n_lines=len(levels) if levels is not None else None, n_locations=len(dist),
        n_locations_review=int((dist["COD_ManualReview"] != "").sum()),
        n_lines_review=int((mapped["COD_ManualReview"] != "").sum()) if mapped is not None else None,
        ingested_at=utcnow(), lines_loaded=False,
    )
    session.add(run)
    for i, s in enumerate(manifest.get("steps", [])):
        details = {k: v for k, v in s.items() if k not in ("step", "status", "rows", "seconds")}
        session.add(RunStep(run_id=run_id, seq=i, step=str(s.get("step", ""))[:200], status=s.get("status"),
                            rows=_int(s.get("rows")), seconds=_float(s.get("seconds")),
                            details_json=json.dumps(details, ensure_ascii=False)))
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
        "first_seen_run_id": run_id, "last_seen_run_id": run_id,
    } for r in new.to_dict("records")]
    for chunk in _chunks(new_rows):
        session.execute(insert(Location), chunk)
    if new_rows:
        known = dict(session.execute(select(Location.key_hash, Location.id)).all())
    dist["location_id"] = dist["key_hash"].map(known)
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
    session.flush()

    # ---- COD reference, line history, diff
    from ..cod.ingest_cod import load_cod_reference
    from .ingest_lines import load_lines
    run.change_build_id, cod_info = load_cod_reference(manifest, run_dir, run_id)

    lines_info = "no onegms_locations_levels.csv"
    if kept_lines is not None:
        run.lines_loaded = True
        run.lines_added, run.lines_changed, run.lines_removed = kept_lines
        lines_info = "kept (newer runs build on them)"
    elif levels is not None:
        key_hashes = pd.Series([key_hash(v) for v in keys[KEY].itertuples(index=False, name=None)], index=keys.index)
        loc_ids = key_hashes.map(known).where(keys["adminLevel"] != "")
        if load_lines(run, levels, loc_ids):
            lines_info = f"+{run.lines_added} ~{run.lines_changed} -{run.lines_removed}"
        else:
            lines_info = "skipped: older than the newest loaded run (flask cod rebuild-lines)"

    session.flush()
    diff = store_diff(run)
    relinked = [r for r in relink_all() if r != run_id]
    session.commit()
    return {"run_id": run_id, "previous_run_id": run.previous_run_id, "locations": len(dist),
            "new_locations": len(new_rows), "locations_review": run.n_locations_review, "lines": run.n_lines,
            "candidates": len(cand_rows),
            "diff": (f"+{diff['added']} -{diff['removed']} ~{diff['changed']} "
                     f"(mapping {diff['mapping_changed']}, review resolved {diff['review_resolved']}, "
                     f"new review {diff['review_new']})") if diff else "no previous run",
            "line_history": lines_info, **cod_info,
            "relinked_runs": ", ".join(relinked) or "-"}


def rebuild_lines() -> list[tuple[str, str]]:
    """Clear pcodeppl_onegms_locations and replay every ingested run in order (after loading runs out of order)."""
    from ..locations.models import OnegmsLocation
    from .ingest_lines import load_lines
    session = db.session
    session.execute(delete(OnegmsLocation))
    session.execute(update(Run).values(lines_loaded=False, lines_added=None, lines_changed=None, lines_removed=None))
    known = dict(session.execute(select(Location.key_hash, Location.id)).all())
    out = []
    for run in session.execute(select(Run).order_by(Run.id)).scalars().all():
        levels = read_levels(Path(run.run_dir or ""))
        if levels is None:
            out.append((run.id, "no onegms_locations_levels.csv"))
            continue
        keys = line_keys(levels)
        key_hashes = pd.Series([key_hash(v) for v in keys[KEY].itertuples(index=False, name=None)], index=keys.index)
        load_lines(run, levels, key_hashes.map(known).where(keys["adminLevel"] != ""))
        session.flush()
        out.append((run.id, f"+{run.lines_added} ~{run.lines_changed} -{run.lines_removed}"))
    session.commit()
    return out
