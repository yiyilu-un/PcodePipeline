"""Read side for runs: list, detail with step timeline and breakdowns, diff between two runs."""
from __future__ import annotations

import json
from collections import Counter

from flask import request
from sqlalchemy import case, false, func, or_, select

from ...common.errors import BadRequest, NotFound
from ...common.pagination import page_args, paginate
from ...extensions import db
from ...orm.scd2 import as_of
from ..locations.models import LocationMaster
from . import diff as diffmod
from .models import Run, TemplateVersion

RUN_FIELDS = ["id", "status", "started_at", "finished_at", "git_commit", "is_full", "previous_run_id",
              "n_lines", "n_locations", "n_locations_review", "n_lines_review", "ingested_at", "created_by",
              "diff_added", "diff_removed", "diff_changed", "diff_mapping_changed", "diff_review_resolved",
              "diff_review_new", "lines_loaded", "lines_added", "lines_changed", "lines_removed"]


def _iso(v):
    return v.isoformat() if hasattr(v, "isoformat") else v


def run_dict(r: Run) -> dict:
    return {f: _iso(getattr(r, f)) for f in RUN_FIELDS}


def latest_run_id() -> str | None:
    return db.session.execute(select(Run.id).where(Run.status == "ok").order_by(Run.id.desc())).scalars().first()


def get_run(run_id: str) -> Run:
    run = db.session.get(Run, run_id)
    if not run:
        raise NotFound(f"run {run_id} not found")
    return run


def list_runs() -> list[dict]:
    runs = db.session.execute(select(Run).order_by(Run.id.desc())).scalars().all()
    return [run_dict(r) for r in runs]


def template_versions() -> dict:
    """OneGMS template to COD-version choices for a run, with filters and distributions."""
    args = request.args
    run_id = args.get("run") or latest_run_id()
    if not run_id:
        return {"run_id": None, "items": [], "total": 0, "page": 1, "page_size": 25,
                "filters": {"funds": [], "iso3s": [], "years": [], "statuses": []},
                "summary": {"templates": 0, "location_records": 0, "pcode_rows": 0,
                            "statuses": [], "final_versions": []}}
    get_run(run_id)
    T = TemplateVersion
    conditions = [T.run_id == run_id]
    if args.get("fund"):
        conditions.append(T.pooled_fund_id == int(args["fund"]))
    if args.get("iso3"):
        conditions.append(T.iso3 == args["iso3"].upper())
    if args.get("year"):
        conditions.append(T.allocation_year == int(args["year"]))
    if args.get("status"):
        conditions.append(T.mapping_status == args["status"])
    if args.get("q"):
        q = f"%{args['q']}%"
        conditions.append(or_(T.pooled_fund_name.like(q), T.location_mapped_code.like(q),
                              T.candidate_versions.like(q), T.final_cod_version.like(q), T.note.like(q)))

    columns = {
        "run_id": T.run_id, "pooled_fund_id": T.pooled_fund_id, "pooled_fund_name": T.pooled_fund_name,
        "iso3": T.iso3, "allocation_year": T.allocation_year, "location_mapped_code": T.location_mapped_code,
        "latest_cod_version": T.latest_cod_version, "candidate_versions": T.candidate_versions,
        "candidate_validity": T.candidate_validity, "mapping_status": T.mapping_status,
        "final_cod_version": T.final_cod_version, "location_records": T.location_records,
        "pcode_rows": T.pcode_rows, "country_match_rule": T.country_match_rule, "note": T.note,
    }
    stmt = select(T.id.label("id"), *[col.label(key) for key, col in columns.items()]).where(*conditions)
    out = paginate(db.session, stmt, columns, default_sort="pooled_fund_name", default_size=25)

    filters_where = T.run_id == run_id
    funds = db.session.execute(select(T.pooled_fund_id, T.pooled_fund_name, T.iso3).where(filters_where).distinct()
                               .order_by(T.pooled_fund_name)).all()
    iso3s = db.session.execute(select(T.iso3).where(filters_where, T.iso3.is_not(None)).distinct()
                               .order_by(T.iso3)).scalars().all()
    years = db.session.execute(select(T.allocation_year).where(filters_where, T.allocation_year.is_not(None)).distinct()
                               .order_by(T.allocation_year.desc())).scalars().all()
    statuses = db.session.execute(select(T.mapping_status).where(filters_where, T.mapping_status.is_not(None)).distinct()
                                  .order_by(T.mapping_status)).scalars().all()

    status_counts = db.session.execute(select(T.mapping_status, func.count()).where(*conditions)
                                       .group_by(T.mapping_status).order_by(func.count().desc())).all()
    version_counts = db.session.execute(select(T.final_cod_version, func.count()).where(*conditions)
                                        .group_by(T.final_cod_version).order_by(func.count().desc())).all()
    totals = db.session.execute(select(func.count(), func.coalesce(func.sum(T.location_records), 0),
                                       func.coalesce(func.sum(T.pcode_rows), 0)).where(*conditions)).one()
    out.update({
        "run_id": run_id,
        "filters": {
            "funds": [{"id": fund_id, "name": name, "iso3": iso3} for fund_id, name, iso3 in funds],
            "iso3s": iso3s, "years": years, "statuses": statuses,
        },
        "summary": {
            "templates": totals[0], "location_records": totals[1], "pcode_rows": totals[2],
            "statuses": [{"status": status or "(none)", "count": count} for status, count in status_counts],
            "final_versions": [{"version": version or "(none)", "count": count}
                               for version, count in version_counts],
        },
    })
    return out


def run_detail(run_id: str) -> dict:
    run = get_run(run_id)
    steps = json.loads(run.manifest_json or "{}").get("steps", [])
    s = db.session
    M = LocationMaster
    # a failed or running run has no locations of its own: as_of would show those of the run before
    base = select(M).where(as_of(M, run_id) if run.lines_loaded else false()).subquery()

    reasons = Counter()
    for text, n in s.execute(select(base.c.review_reasons, func.count()).group_by(base.c.review_reasons)).all():
        for code in (text or "").split(","):
            if code:
                reasons[code] += n
    rel = s.execute(select(func.coalesce(base.c.relationship_class, ""), func.count())
                    .group_by(base.c.relationship_class).order_by(func.count().desc())).all()
    review_flag = case((base.c.needs_review == True, 1), else_=0)
    review_lines = case((base.c.needs_review == True, base.c.line_count), else_=0)
    review_budget = case((base.c.needs_review == True, base.c.budget_amount), else_=0)
    funds = s.execute(
        select(base.c.pooled_fund_id, base.c.pooled_fund_name, base.c.iso3,
               func.count().label("locations"), func.sum(review_flag).label("locations_review"),
               func.sum(base.c.line_count).label("lines"), func.sum(review_lines).label("lines_review"),
               func.sum(base.c.budget_amount).label("budget"), func.sum(review_budget).label("budget_review"))
        .group_by(base.c.pooled_fund_id, base.c.pooled_fund_name, base.c.iso3)
        .order_by(func.sum(review_budget).desc())
    ).mappings().all()

    return {
        **run_dict(run),
        "python_version": run.python_version, "run_dir": run.run_dir,
        "params": json.loads(run.params_json or "{}"), "sources": json.loads(run.sources_json or "{}"),
        "steps": [{"seq": i, "step": str(st.get("step", "")), "status": st.get("status"), "rows": st.get("rows"),
                   "seconds": st.get("seconds"),
                   "details": {k: v for k, v in st.items() if k not in ("step", "status", "rows", "seconds")}}
                  for i, st in enumerate(steps)],
        "reasons": [{"code": c, "locations": n} for c, n in reasons.most_common()],
        "relationships": [{"relationship_class": r or "(none)", "locations": n} for r, n in rel],
        "funds": [{k: (float(v) if k.startswith("budget") and v is not None else v) for k, v in f.items()}
                  for f in funds],
        "cod_updates": cod_updates(run),
        "change_table": change_table(run, steps),
    }


def cod_updates(run: Run) -> list[dict]:
    """COD versions this run saw for the first time, or whose status / end date changed in this run.
    Empty for the first ingested run (everything would be 'new')."""
    from ..cod.models import CodVersion
    if not run.previous_run_id:
        return []
    rows = db.session.execute(select(CodVersion).where(
        or_(CodVersion.first_seen_run_id == run.id, CodVersion.status_changed_run_id == run.id))
        .order_by(CodVersion.iso3, CodVersion.version)).scalars().all()
    return [{"iso3": v.iso3, "country_name": v.country_name, "version": v.version, "status": v.status,
             "valid_on": v.valid_on, "valid_to": v.valid_to,
             "change": "new version" if v.first_seen_run_id == run.id else "status / end date changed"}
            for v in rows]


def change_table(run: Run, steps: list[dict]) -> dict | None:
    """What step 3c recorded about the change table, and the stored pairs the run used."""
    from ..cod.models import CodChangePair as P
    step = next((st for st in steps if str(st.get("step", "")).startswith("3c")), None)
    used = db.session.execute(select(func.count(), func.coalesce(func.sum(P.n_rows), 0)).where(
        (P.first_used_run_id == run.id) | (P.last_used_run_id == run.id))).one()
    if step is None and not used[0]:
        return None
    keep = ("built", "pairs_planned", "pairs_computed", "pairs_from_database", "rows", "tau_match", "tau_same",
            "topo_tools_version", "runlog_status")
    return {**{k: step[k] for k in keep if step and k in step}, "pairs_stored": used[0], "rows_stored": int(used[1])}


# ---------------------------------------------------------------- diff

LOC_FIELDS = ["pooled_fund_id", "pooled_fund_name", "iso3", "location_mapped_code", "admin_level", "onegms_location_name",
              "onegms_pcode"]


def run_diff(run_id: str) -> dict:
    """Diff of run_id against ?against= (default: its previous run). Filters: change_type, category, field,
    fund, q."""
    b = get_run(run_id)
    a_id = request.args.get("against") or b.previous_run_id
    if not a_id:
        return {"a": None, "b": run_dict(b), "summary": None, "funds": [], "items": [], "total": 0}
    a = get_run(a_id)
    if a.id == b.id:
        raise BadRequest("compare two different runs")
    older, newer = (a, b) if a.id < b.id else (b, a)
    rows = diffmod.compute_diff(older.id, newer.id)

    locs = {}
    ids = [r["location_id"] for r in rows]
    for i in range(0, len(ids), 1000):
        # newest version last, so it wins
        for loc in db.session.execute(select(LocationMaster).where(LocationMaster.location_id.in_(ids[i:i + 1000]))
                                      .order_by(LocationMaster.id)).scalars():
            locs[loc.location_id] = {f: getattr(loc, f) for f in LOC_FIELDS}
    fund_of = {k: (v["pooled_fund_id"], v["pooled_fund_name"], v["iso3"]) for k, v in locs.items()}
    summary = diffmod.summarize(rows)
    funds = diffmod.by_fund(rows, fund_of)

    args = request.args
    if args.get("change_type"):
        rows = [r for r in rows if r["change_type"] == args["change_type"]]
    if args.get("category"):
        rows = [r for r in rows if args["category"] in r["categories"]]
    if args.get("field"):
        rows = [r for r in rows if r["change_type"] == "changed" and args["field"] in r["fields"]]
    if args.get("transition") == "resolved":
        rows = [r for r in rows if r["fields"].get("needs_review") == [True, False]]
    elif args.get("transition") == "new_review":
        rows = [r for r in rows if r["fields"].get("needs_review") == [False, True]]
    if args.get("fund"):
        rows = [r for r in rows if str(locs[r["location_id"]]["pooled_fund_id"]) == args["fund"]]
    if args.get("q"):
        q = args["q"].lower()
        rows = [r for r in rows if q in (locs[r["location_id"]]["onegms_location_name"] or "").lower()
                or q in (locs[r["location_id"]]["onegms_pcode"] or "").lower()]
    order = {"added": 1, "removed": 2, "changed": 0}
    rows.sort(key=lambda r: (order[r["change_type"]], locs[r["location_id"]]["pooled_fund_name"] or "",
                             locs[r["location_id"]]["onegms_location_name"] or ""))
    page, size = page_args(50)
    items = [{**r, **locs[r["location_id"]], "id": r["location_id"]} for r in rows[(page - 1) * size: page * size]]
    return {"a": run_dict(older), "b": run_dict(newer), "summary": summary, "funds": funds,
            "items": items, "total": len(rows), "page": page, "page_size": size}
