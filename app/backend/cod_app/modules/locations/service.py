"""Locations: paged list of one run's results, and one location's history across runs."""
from __future__ import annotations

from flask import request
from sqlalchemy import func, or_, select

from ...common.errors import BadRequest, NotFound
from ...common.pagination import paginate
from ...extensions import db
from ..runs.models import Run

from .models import Location, LocationCandidate, LocationResult, OnegmsLocation

L, R = Location, LocationResult
LIST_COLUMNS = {
    "id": L.id, "pooled_fund_id": L.pooled_fund_id, "pooled_fund_name": L.pooled_fund_name, "iso3": L.iso3,
    "location_mapped_code": L.location_mapped_code, "admin_level": L.admin_level, "location_name": L.location_name,
    "location_pcode": L.location_pcode, "allocation_year": L.allocation_year, "parent_pcode": L.parent_pcode, "parent_name": L.parent_name,
    "parent_pcode_upgraded": R.parent_pcode_upgraded, "pcode_upgraded": R.pcode_upgraded, "source_version": R.source_version,
    "latest_version": R.latest_version, "old_pcode": R.old_pcode, "old_name": R.old_name,
    "relationship_class": R.relationship_class, "suggested_pcode": R.suggested_pcode,
    "suggested_name": R.suggested_name, "n_candidates": R.n_candidates, "needs_review": R.needs_review,
    "review_reasons": R.review_reasons, "review_text": R.review_text, "line_count": R.line_count,
}


def _hpc_rows(run_id: str, column=None):
    """Correlated: current HPC rows matched by the outer result R (default COD change classes; hpc/matching.py)."""
    from ..hpc.matching import hpc_rows_for_result
    return hpc_rows_for_result(R, run_id, column=column)


def _bool(v: str | None):
    return None if v in (None, "") else v.lower() in ("1", "true", "yes")


def list_locations() -> dict:
    a = request.args
    run_id = a.get("run") or latest_run_id()
    if not run_id:
        return {"items": [], "total": 0, "page": 1, "page_size": 25, "run_id": None}
    hpc_rows = _hpc_rows(run_id, func.count()).scalar_subquery()
    columns = {**LIST_COLUMNS, "hpc_rows": hpc_rows}
    stmt = (select(*[c.label(k) for k, c in columns.items()])
            .join(R, R.location_id == L.id).where(R.run_id == run_id))
    if a.get("fund"):
        stmt = stmt.where(L.pooled_fund_id == int(a["fund"]))
    if a.get("iso3"):
        stmt = stmt.where(L.iso3 == a["iso3"].upper())
    if a.get("level"):
        stmt = stmt.where(L.admin_level == int(a["level"]))
    if a.get("template"):
        stmt = stmt.where(L.location_mapped_code == a["template"])
    if a.get("year"):
        from ..runs.ingest_lines import lines_as_of
        stmt = stmt.where(select(OnegmsLocation.id).where(
            OnegmsLocation.location_id == L.id,
            OnegmsLocation.allocation_year == int(a["year"]),
            lines_as_of(run_id),
        ).exists())
    if a.get("hpc") in ("0", "1"):
        has_hpc = _hpc_rows(run_id).exists()
        stmt = stmt.where(has_hpc if a["hpc"] == "1" else ~has_hpc)
    if a.get("reason"):
        stmt = stmt.where(R.review_reasons.like(f"%{a['reason']}%"))
    if a.get("relationship"):
        stmt = stmt.where(R.relationship_class == a["relationship"])
    nr = _bool(a.get("needs_review"))
    if nr is not None:
        stmt = stmt.where(R.needs_review == nr)
    if a.get("q"):
        q = f"%{a['q']}%"
        stmt = stmt.where(or_(L.location_name.like(q), L.location_pcode.like(q), R.pcode_upgraded.like(q),
                              L.parent_name.like(q), L.parent_pcode.like(q), R.parent_pcode_upgraded.like(q),
                              R.suggested_pcode.like(q), R.old_name.like(q)))
    out = paginate(db.session, stmt, columns, default_sort="location_name")
    out["run_id"] = run_id
    return out


def filters() -> dict:
    run_id = request.args.get("run") or latest_run_id()
    s = db.session
    base = select(L).join(R, R.location_id == L.id).where(R.run_id == run_id)
    funds = s.execute(base.with_only_columns(L.pooled_fund_id, L.pooled_fund_name, L.iso3).distinct()
                      .order_by(L.pooled_fund_name)).all()
    selected_fund = request.args.get("fund")
    scoped = base.where(L.pooled_fund_id == int(selected_fund)) if selected_fund else base
    templates = s.execute(scoped.with_only_columns(L.location_mapped_code).where(
        L.location_mapped_code.is_not(None)).distinct().order_by(L.location_mapped_code)).scalars().all()
    from ..runs.ingest_lines import lines_as_of
    years = s.execute(select(OnegmsLocation.allocation_year).where(
        OnegmsLocation.allocation_year.is_not(None), lines_as_of(run_id),
        OnegmsLocation.location_id.in_(scoped.with_only_columns(L.id)),
    ).distinct().order_by(OnegmsLocation.allocation_year.desc())).scalars().all()
    rels = s.execute(select(R.relationship_class).where(R.run_id == run_id, R.relationship_class.is_not(None))
                     .distinct()).scalars().all()
    reasons = set()
    for t in s.execute(select(R.review_reasons).where(R.run_id == run_id).distinct()).scalars():
        reasons.update(x for x in (t or "").split(",") if x)
    return {"run_id": run_id,
            "funds": [{"id": f, "name": n, "iso3": i} for f, n, i in funds],
            "templates": templates, "years": years,
            "relationships": sorted(rels), "reasons": sorted(reasons)}


def location_detail(location_id: int) -> dict:
    s = db.session
    loc = s.get(Location, location_id)
    if not loc:
        raise NotFound(f"location {location_id} not found")
    results = s.execute(select(R, Run.started_at).join(Run, Run.id == R.run_id)
                        .where(R.location_id == location_id).order_by(R.run_id.desc())).all()
    if not results:
        raise BadRequest("location has no results")
    cands = {}
    ids = [r.id for r, _ in results]
    for c in s.execute(select(LocationCandidate).where(LocationCandidate.result_id.in_(ids))
                       .order_by(LocationCandidate.seq)).scalars():
        cands.setdefault(c.result_id, []).append({
            "new_code": c.new_code, "new_name": c.new_name, "relationship_class": c.relationship_class,
            "a_in_b": c.a_in_b, "b_in_a": c.b_in_a, "similarity": c.similarity})

    def res(r: LocationResult, started) -> dict:
        d = {k: getattr(r, k) for k in (
            "run_id", "pcode_upgraded", "parent_pcode_upgraded", "source_version", "latest_version", "old_pcode", "old_name",
            "relationship_class", "match_method", "split_pcode", "split_name", "split_method", "suggested_pcode",
            "suggested_name", "n_candidates", "needs_review", "review_reasons", "review_text", "line_count",
            "result_hash")}
        d["budget_amount"] = float(r.budget_amount or 0)
        d["run_started_at"] = started.isoformat() if started else None
        d["candidates"] = cands.get(r.id, [])
        return d

    from ..runs.diff import FIELDS, _norm
    history = [res(r, st) for r, st in results]
    for i, h in enumerate(history):   # what changed compared with the run before (older entry)
        prev = history[i + 1] if i + 1 < len(history) else None
        h["changed_fields"] = {f: [prev[f], h[f]] for f in FIELDS
                               if prev and _norm(f, prev[f]) != _norm(f, h[f])} if prev else {}
        h["changed"] = bool(prev) and h["result_hash"] != prev["result_hash"]

    from ..runs.ingest_lines import lines_as_of
    as_of = history[0]["run_id"]
    O = OnegmsLocation
    lines = s.execute(select(O).where(O.location_id == location_id, lines_as_of(as_of))
                      .order_by(O.budget_amount.desc())).scalars().all()
    return {
        "hpc": _hpc_detail(results[0][0]),
        "location": {k: getattr(loc, k) for k in (
            "id", "pooled_fund_id", "pooled_fund_name", "iso3", "location_mapped_code", "location_name", "longitude",
            "latitude", "location_pcode", "admin_level", "allocation_year", "parent_pcode", "parent_name", "first_seen_run_id", "last_seen_run_id")},
        "history": history,
        "lines_as_of": as_of,
        "lines": [{"line_key": ln.line_key, "chf_project_code": ln.chf_project_code,
                   "organization": ln.organization_name, "organization_type": ln.organization_type,
                   "allocation_year": ln.allocation_year, "allocation_type": ln.allocation_type_name,
                   "project_status": ln.project_status, "cluster_name": ln.cluster_name,
                   "location_path": ln.location_path, "budget_percent": ln.budget_percent,
                   "budget_amount": float(ln.budget_amount or 0), "change_type": ln.change_type,
                   "valid_from_run_id": ln.valid_from_run_id} for ln in lines],
    }


def _hpc_detail(result: LocationResult) -> dict:
    """Current HPC rows matched by this result (hpc/matching.py): its Final suggested P-code (COD), a default COD
    change class, and a plan year in which the location has OneGMS lines."""
    from ..hpc.matching import DEFAULT_CLASSES, H, class_of, hpc_rows_for_result
    code = result.suggested_pcode if class_of(result.relationship_class) in DEFAULT_CLASSES else None
    rows = db.session.execute(select(H).where(H.id.in_(hpc_rows_for_result(result, result.run_id))).order_by(
        H.plan_year.desc(), H.cluster)).scalars().all() if code else []
    return {"run_id": result.run_id, "code": code, "classes": list(DEFAULT_CLASSES), "rows": [
        {"plan_year": h.plan_year, "cluster": h.cluster, "global_cluster_name": h.global_cluster_name,
         "pcode": h.pcode, "new_name": result.suggested_name, "disaggregation_location": h.disaggregation_location,
         "adm_level": h.adm_level, "severity": h.severity, "ic_severity": h.ic_severity,
         "people_in_need": h.people_in_need, "people_targeted": h.people_targeted,
         "people_reached": h.people_reached} for h in rows]}


def latest_run_id() -> str | None:
    # imported here: runs.service imports this package's models (circular at import time)
    from ..runs.service import latest_run_id as _latest
    return _latest()
