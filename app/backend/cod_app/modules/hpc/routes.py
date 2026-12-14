"""Read and manually refresh the current HPC / JIAF severity master data."""
from flask import current_app, jsonify, request
from sqlalchemy import case, false, literal, null, or_, select

from ...orm.scd2 import as_of
from ..locations.models import LocationMaster

from ...common.pagination import paginate
from ...common.errors import ApiError
from ...extensions import db
from . import bp
from .matching import DEFAULT_CLASSES, class_of, matched_codes, on_hpc_row, parse_classes
from .models import HpcSeverity
from .sync import sync_hpc_reference


@bp.post("/sync")
def sync_hpc():
    try:
        return jsonify(sync_hpc_reference())
    except Exception as e:
        current_app.logger.exception("manual HPC sync failed")
        status = 409 if "already running" in str(e) else 502
        raise ApiError(f"HPC sync failed: {e}", status) from e


@bp.get("")
def list_hpc():
    H = HpcSeverity
    current = H.valid_to_run_id.is_(None)
    conditions = [current]
    args = request.args
    # OneGMS match against the latest run, computed here (see matching.py)
    from ..runs.service import latest_run_id
    run_id = latest_run_id()
    classes = parse_classes(args.get("classes"))
    matches = matched_codes(run_id, classes) if run_id else None
    if matches is not None:
        any_match = matches.c.pcode.is_not(None)
        onegms_mapped = case((any_match, 1), else_=0)
        onegms_new_code = case((any_match, H.hpc_pcode), else_=null())
        onegms_new_name = matches.c.name
    else:
        any_match = false()
        onegms_mapped, onegms_new_code, onegms_new_name = literal(0), null(), null()
    if args.get("year"):
        conditions.append(H.plan_year == int(args["year"]))
    if args.get("country"):
        countries = [country.strip() for country in args["country"].split(",") if country.strip()]
        if countries:
            conditions.append(H.country.in_(countries))
    if args.get("cluster"):
        conditions.append(H.cluster == args["cluster"])
    if args.get("level"):
        conditions.append(H.adm_level == int(args["level"]))
    if args.get("mapped") in ("0", "1"):
        conditions.append(any_match if args["mapped"] == "1" else ~any_match)
    if args.get("q"):
        q = f"%{args['q']}%"
        conditions.append(or_(H.hpc_pcode.like(q), H.hpc_location_name.like(q),
                              H.country.like(q), H.cluster.like(q), H.global_cluster_name.like(q)))

    columns = {
        "plan_year": H.plan_year, "plan_id": H.plan_id, "country": H.country, "custom_ref": H.custom_ref,
        "cluster": H.cluster, "hpc_location_name": H.hpc_location_name, "hpc_pcode": H.hpc_pcode,
        "hpc_admin0_pcode": H.hpc_admin0_pcode, "hpc_admin1_pcode": H.hpc_admin1_pcode,
        "people_in_need": H.people_in_need, "people_targeted": H.people_targeted,
        "people_targeted_prioritized": H.people_targeted_prioritized, "people_reached": H.people_reached,
        "people_reached_prioritized": H.people_reached_prioritized, "adm_level": H.adm_level,
        "severity": H.severity, "ic_severity": H.ic_severity, "global_cluster_id": H.global_cluster_id,
        "global_cluster_name": H.global_cluster_name, "pf_id": H.pf_id,
        "change_type": H.change_type, "valid_from_run_id": H.valid_from_run_id,
        "onegms_mapped": onegms_mapped, "onegms_new_code": onegms_new_code,
        "onegms_new_name": onegms_new_name,
    }
    stmt = select(H.id.label("id"), *[column.label(key) for key, column in columns.items()]).select_from(H)
    if matches is not None:
        stmt = stmt.outerjoin(matches, on_hpc_row(matches))
    stmt = stmt.where(*conditions)
    out = paginate(db.session, stmt, columns, default_sort="plan_year", default_size=25)

    out["filters"] = {
        "years": db.session.execute(select(H.plan_year).where(current, H.plan_year.is_not(None)).distinct()
                                    .order_by(H.plan_year.desc())).scalars().all(),
        "countries": db.session.execute(select(H.country).where(current, H.country.is_not(None)).distinct()
                                        .order_by(H.country)).scalars().all(),
        "clusters": db.session.execute(select(H.cluster).where(current, H.cluster.is_not(None)).distinct()
                                       .order_by(H.cluster)).scalars().all(),
        "levels": db.session.execute(select(H.adm_level).where(current, H.adm_level.is_not(None)).distinct()
                                     .order_by(H.adm_level)).scalars().all(),
    }
    all_classes = sorted({class_of(c) for c in db.session.execute(
        select(LocationMaster.relationship_class).where(as_of(LocationMaster, run_id)).distinct()).scalars()}
        - {None}) if run_id else []
    out["match"] = {"run_id": run_id, "classes": classes, "default_classes": list(DEFAULT_CLASSES),
                    "all_classes": all_classes}
    return jsonify(out)
