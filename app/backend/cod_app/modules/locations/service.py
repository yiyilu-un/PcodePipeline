"""Locations: paged list as of one run, and one location's versions across runs."""
from __future__ import annotations

import json

from flask import request
from sqlalchemy import func, or_, select

from ...common.errors import NotFound
from ...common.pagination import paginate
from ...extensions import db
from ...orm.scd2 import as_of
from .models import LocationMaster, OnegmsLocation

M = LocationMaster
LIST_COLUMNS = {
    "id": M.location_id, "pooled_fund_id": M.pooled_fund_id, "pooled_fund_name": M.pooled_fund_name, "iso3": M.iso3,
    "location_mapped_code": M.location_mapped_code, "admin_level": M.admin_level, "onegms_location_name": M.onegms_location_name,
    "onegms_pcode": M.onegms_pcode, "allocation_year": M.allocation_year, "onegms_parent_pcode": M.onegms_parent_pcode, "onegms_parent_location_name": M.onegms_parent_location_name,
    "onegms_normalized_parent_pcode": M.onegms_normalized_parent_pcode, "onegms_normalized_pcode": M.onegms_normalized_pcode, "cod_old_version": M.cod_old_version,
    "cod_new_version": M.cod_new_version, "cod_old_pcode": M.cod_old_pcode, "cod_old_location_name": M.cod_old_location_name,
    "relationship_class": M.relationship_class, "cod_new_pcode": M.cod_new_pcode,
    "cod_new_location_name": M.cod_new_location_name, "n_candidates": M.n_candidates, "needs_review": M.needs_review,
    "review_reasons": M.review_reasons, "review_text": M.review_text, "line_count": M.line_count,
}


def _hpc_rows(run_id: str, column=None):
    """Correlated: current HPC rows matched by the outer location M (default COD change classes; hpc/matching.py)."""
    from ..hpc.matching import hpc_rows_for_result
    return hpc_rows_for_result(M, run_id, column=column)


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
            .where(as_of(M, run_id)))
    if a.get("fund"):
        stmt = stmt.where(M.pooled_fund_id == int(a["fund"]))
    if a.get("iso3"):
        stmt = stmt.where(M.iso3 == a["iso3"].upper())
    if a.get("level"):
        stmt = stmt.where(M.admin_level == int(a["level"]))
    if a.get("template"):
        stmt = stmt.where(M.location_mapped_code == a["template"])
    if a.get("year"):
        from ..runs.ingest_lines import lines_as_of
        stmt = stmt.where(select(OnegmsLocation.id).where(
            OnegmsLocation.location_id == M.location_id,
            OnegmsLocation.allocation_year == int(a["year"]),
            lines_as_of(run_id),
        ).exists())
    if a.get("hpc") in ("0", "1"):
        has_hpc = _hpc_rows(run_id).exists()
        stmt = stmt.where(has_hpc if a["hpc"] == "1" else ~has_hpc)
    if a.get("reason"):
        stmt = stmt.where(M.review_reasons.like(f"%{a['reason']}%"))
    if a.get("relationship"):
        stmt = stmt.where(M.relationship_class == a["relationship"])
    nr = _bool(a.get("needs_review"))
    if nr is not None:
        stmt = stmt.where(M.needs_review == nr)
    if a.get("q"):
        q = f"%{a['q']}%"
        stmt = stmt.where(or_(M.onegms_location_name.like(q), M.onegms_pcode.like(q), M.onegms_normalized_pcode.like(q),
                              M.onegms_parent_location_name.like(q), M.onegms_parent_pcode.like(q), M.onegms_normalized_parent_pcode.like(q),
                              M.cod_new_pcode.like(q), M.cod_old_location_name.like(q)))
    out = paginate(db.session, stmt, columns, default_sort="onegms_location_name")
    out["run_id"] = run_id
    return out


def filters() -> dict:
    run_id = request.args.get("run") or latest_run_id()
    s = db.session
    base = select(M).where(as_of(M, run_id))
    funds = s.execute(base.with_only_columns(M.pooled_fund_id, M.pooled_fund_name, M.iso3).distinct()
                      .order_by(M.pooled_fund_name)).all()
    selected_fund = request.args.get("fund")
    scoped = base.where(M.pooled_fund_id == int(selected_fund)) if selected_fund else base
    templates = s.execute(scoped.with_only_columns(M.location_mapped_code).where(
        M.location_mapped_code.is_not(None)).distinct().order_by(M.location_mapped_code)).scalars().all()
    from ..runs.ingest_lines import lines_as_of
    years = s.execute(select(OnegmsLocation.allocation_year).where(
        OnegmsLocation.allocation_year.is_not(None), lines_as_of(run_id),
        OnegmsLocation.location_id.in_(scoped.with_only_columns(M.location_id)),
    ).distinct().order_by(OnegmsLocation.allocation_year.desc())).scalars().all()
    rels = s.execute(select(M.relationship_class).where(as_of(M, run_id), M.relationship_class.is_not(None))
                     .distinct()).scalars().all()
    reasons = set()
    for t in s.execute(select(M.review_reasons).where(as_of(M, run_id)).distinct()).scalars():
        reasons.update(x for x in (t or "").split(",") if x)
    return {"run_id": run_id,
            "funds": [{"id": f, "name": n, "iso3": i} for f, n, i in funds],
            "templates": templates, "years": years,
            "relationships": sorted(rels), "reasons": sorted(reasons)}


def location_detail(location_id: int) -> dict:
    s = db.session
    versions = s.execute(select(M).where(M.location_id == location_id).order_by(M.id.desc())).scalars().all()
    if not versions:
        raise NotFound(f"location {location_id} not found")
    loc = versions[0]

    def version(r: LocationMaster) -> dict:
        d = {k: getattr(r, k) for k in (
            "onegms_normalized_pcode", "onegms_normalized_parent_pcode", "cod_old_version", "cod_new_version",
            "cod_old_pcode", "cod_old_location_name", "relationship_class", "match_method", "cod_split_pcode",
            "cod_split_location_name", "cod_split_method", "cod_new_pcode", "cod_new_location_name", "n_candidates",
            "needs_review", "review_reasons", "review_text", "line_count", "change_type", "valid_from_run_id",
            "valid_to_run_id")}
        d["budget_amount"] = float(r.budget_amount or 0)
        d["candidates"] = json.loads(r.cod_candidates_json or "[]")
        return d

    from ..runs.diff import FIELDS, _norm
    history = [version(r) for r in versions]
    for i, h in enumerate(history):   # what changed compared with the version before (older entry)
        prev = history[i + 1] if i + 1 < len(history) else None
        h["changed_fields"] = {f: [prev[f], h[f]] for f in FIELDS
                               if _norm(f, prev[f]) != _norm(f, h[f])} if prev else {}

    # a location that no run lists any more is shown as it last was
    run_id = loc.valid_from_run_id if loc.valid_to_run_id else latest_run_id()
    O = OnegmsLocation
    lines = s.execute(select(O).where(O.location_id == location_id, as_of(O, run_id))
                      .order_by(O.budget_amount.desc())).scalars().all()
    return {
        "hpc": _hpc_detail(loc, run_id),
        "location": {k: getattr(loc, k) for k in (
            "pooled_fund_id", "pooled_fund_name", "iso3", "location_mapped_code", "onegms_location_name", "longitude",
            "latitude", "onegms_pcode", "admin_level", "allocation_year", "onegms_parent_pcode", "onegms_parent_location_name")} | {"id": location_id, "run_id": run_id},
        "history": history,
        "lines_as_of": run_id,
        "lines": [{"line_key": ln.line_key, "chf_project_code": ln.chf_project_code,
                   "organization": ln.organization_name, "organization_type": ln.organization_type,
                   "allocation_year": ln.allocation_year, "allocation_type": ln.allocation_type_name,
                   "project_status": ln.project_status, "cluster_name": ln.cluster_name,
                   "location_path": ln.location_path, "budget_percent": ln.budget_percent,
                   "budget_amount": float(ln.budget_amount or 0), "change_type": ln.change_type,
                   "valid_from_run_id": ln.valid_from_run_id} for ln in lines],
    }


def _hpc_detail(result: LocationMaster, run_id: str) -> dict:
    """Current HPC rows matched by this location (hpc/matching.py): its Final suggested P-code (COD), a default COD
    change class, and a plan year in which the location has OneGMS lines."""
    from ..hpc.matching import DEFAULT_CLASSES, H, class_of, hpc_rows_for_result
    code = result.cod_new_pcode if class_of(result.relationship_class) in DEFAULT_CLASSES else None
    rows = db.session.execute(select(H).where(H.id.in_(hpc_rows_for_result(result, run_id))).order_by(
        H.plan_year.desc(), H.cluster)).scalars().all() if code else []
    return {"run_id": run_id, "code": code, "classes": list(DEFAULT_CLASSES), "rows": [
        {"plan_year": h.plan_year, "cluster": h.cluster, "global_cluster_name": h.global_cluster_name,
         "hpc_pcode": h.hpc_pcode, "cod_new_location_name": result.cod_new_location_name, "hpc_location_name": h.hpc_location_name,
         "adm_level": h.adm_level, "severity": h.severity, "ic_severity": h.ic_severity,
         "people_in_need": h.people_in_need, "people_targeted": h.people_targeted,
         "people_reached": h.people_reached} for h in rows]}


def latest_run_id() -> str | None:
    # imported here: runs.service imports this package's models (circular at import time)
    from ..runs.service import latest_run_id as _latest
    return _latest()
