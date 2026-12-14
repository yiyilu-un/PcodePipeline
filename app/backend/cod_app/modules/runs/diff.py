"""Location-level comparison of two runs.

A location is compared on the fields below. A field change falls in one category:
    mapping  the proposed mapping itself (suggested latest P-code, relationship, source version ...)
    review   whether / why it needs review
    usage    OneGMS lines and budget at the location (projects added or removed)
When either run is partial, only what both runs mapped is compared: funds present in both runs (--fund), and
only the countries given with --iso3 (a --iso3 run lists every fund but maps only those countries).

The rows are computed on request from pcodeppl_onegms_location_master; the counts against previous_run_id are stored on
pcodeppl_runs at ingest.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict

from sqlalchemy import select

from ...extensions import db
from ...orm.scd2 import as_of
from ..locations.models import LocationMaster
from .models import Run

CATEGORIES = {
    "mapping": ["onegms_normalized_pcode", "cod_old_version", "cod_new_version", "cod_old_pcode", "relationship_class",
                "cod_new_pcode", "cod_split_pcode", "n_candidates"],
    "review": ["needs_review", "review_reasons"],
    "usage": ["line_count", "budget_amount"],
}
FIELD_CATEGORY = {f: c for c, fs in CATEGORIES.items() for f in fs}
FIELDS = list(FIELD_CATEGORY)


def _norm(field: str, v):
    if field == "budget_amount":
        return round(float(v or 0), 2)
    if field == "needs_review":
        return bool(v)
    return v


def _load(run_id: str) -> dict[int, dict]:
    M = LocationMaster
    cols = [getattr(M, f) for f in FIELDS]
    rows = db.session.execute(
        select(M.location_id, M.pooled_fund_id, M.iso3, *cols).where(as_of(M, run_id))
    ).all()
    out = {}
    for r in rows:
        d = {f: _norm(f, getattr(r, f)) for f in FIELDS}
        d["_fund"] = r.pooled_fund_id
        d["_iso3"] = r.iso3
        out[r.location_id] = d
    return out


def compute_diff(a_id: str, b_id: str) -> list[dict]:
    """Rows: {location_id, change_type, categories: [..], fields: {field: [a, b]}} for every location that differs
    between run a (older) and run b (newer)."""
    a_run, b_run = db.session.get(Run, a_id), db.session.get(Run, b_id)
    a, b = _load(a_id), _load(b_id)
    if not (a_run.is_full and b_run.is_full):
        funds = {v["_fund"] for v in a.values()} & {v["_fund"] for v in b.values()}
        isos = None
        for r in (a_run, b_run):
            p = json.loads(r.params_json or "{}").get("iso3") or []
            if p:
                isos = {x.upper() for x in p} if isos is None else isos & {x.upper() for x in p}
        keep = lambda v: v["_fund"] in funds and (isos is None or v["_iso3"] in isos)  # noqa: E731
        a = {k: v for k, v in a.items() if keep(v)}
        b = {k: v for k, v in b.items() if keep(v)}
    out = []
    for loc in a.keys() | b.keys():
        old, new = a.get(loc), b.get(loc)
        if old is None:
            fields = {f: [None, new[f]] for f in FIELDS}
            out.append({"location_id": loc, "change_type": "added", "categories": [], "fields": fields})
        elif new is None:
            fields = {f: [old[f], None] for f in FIELDS}
            out.append({"location_id": loc, "change_type": "removed", "categories": [], "fields": fields})
        else:
            fields = {f: [old[f], new[f]] for f in FIELDS if old[f] != new[f]}
            if fields:
                cats = sorted({FIELD_CATEGORY[f] for f in fields}, key=list(CATEGORIES).index)
                out.append({"location_id": loc, "change_type": "changed", "categories": cats, "fields": fields})
    return out


def summarize(rows: list[dict]) -> dict:
    types = Counter(r["change_type"] for r in rows)
    cats = Counter(c for r in rows for c in r["categories"])
    fields = Counter(f for r in rows if r["change_type"] == "changed" for f in r["fields"])
    resolved = sum(1 for r in rows if r["change_type"] == "changed"
                   and r["fields"].get("needs_review") == [True, False])
    new_review = sum(1 for r in rows if r["change_type"] == "changed"
                     and r["fields"].get("needs_review") == [False, True])
    return {"added": types["added"], "removed": types["removed"], "changed": types["changed"],
            "mapping_changed": cats["mapping"], "review_changed": cats["review"], "usage_changed": cats["usage"],
            "review_resolved": resolved, "review_new": new_review,
            "fields": dict(fields.most_common())}


def store_diff(run: Run) -> dict | None:
    """(Re)compute the diff of run against run.previous_run_id and store its counts on the run."""
    if not run.previous_run_id:
        for f in ("diff_added", "diff_removed", "diff_changed", "diff_mapping_changed", "diff_review_resolved",
                  "diff_review_new"):
            setattr(run, f, None)
        return None
    rows = compute_diff(run.previous_run_id, run.id)
    s = summarize(rows)
    run.diff_added, run.diff_removed, run.diff_changed = s["added"], s["removed"], s["changed"]
    run.diff_mapping_changed = s["mapping_changed"]
    run.diff_review_resolved, run.diff_review_new = s["review_resolved"], s["review_new"]
    return s


def expected_previous(run: Run) -> str | None:
    return db.session.execute(
        select(Run.id).where(Run.status == "ok", Run.is_full == True, Run.id < run.id)  # noqa: E712
        .order_by(Run.id.desc())
    ).scalars().first()


def relink_all() -> list[str]:
    """After loading runs out of order: fix previous_run_id and the stored diff of every run whose previous
    run is no longer the latest full run before it. Returns the run ids that were relinked."""
    changed = []
    for run in db.session.execute(select(Run).order_by(Run.id)).scalars():
        prev = expected_previous(run)
        if prev != run.previous_run_id:
            run.previous_run_id = prev
            store_diff(run)
            changed.append(run.id)
    return changed


def by_fund(rows: list[dict], fund_of: dict[int, tuple]) -> list[dict]:
    agg: dict = defaultdict(Counter)
    for r in rows:
        agg[fund_of[r["location_id"]]][r["change_type"]] += 1
        for c in r["categories"]:
            agg[fund_of[r["location_id"]]][c] += 1
    out = [{"pooled_fund_id": k[0], "pooled_fund_name": k[1], "iso3": k[2], **v} for k, v in agg.items()]
    return sorted(out, key=lambda x: -(x.get("added", 0) + x.get("removed", 0) + x.get("changed", 0)))
