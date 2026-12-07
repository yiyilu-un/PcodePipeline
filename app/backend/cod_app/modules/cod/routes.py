"""COD reference: countries and their versions, P-codes per version, change-table rows."""
from flask import current_app, jsonify, request
from sqlalchemy import func, or_, select

from ...common.errors import ApiError, NotFound
from ...common.pagination import paginate
from ...extensions import db
from . import bp
from .models import CodChange, CodChangeBuild, CodPcode, CodVersion
from .sync import sync_cod_reference, sync_country_pcodes

VERSION_FIELDS = ["iso3", "country_name", "version", "status", "admin_levels", "admin_level_max", "valid_on",
                  "valid_to", "feature_counts", "issue", "first_seen_run_id", "last_seen_run_id",
                  "status_changed_run_id"]


def _latest_build_id() -> int | None:
    return db.session.execute(select(CodChangeBuild.id).order_by(CodChangeBuild.first_used_run_id.desc(),
                                                                 CodChangeBuild.id.desc())).scalars().first()


@bp.get("/countries")
def countries():
    """One row per country: number of versions, the latest one, P-codes loaded and OneGMS use."""
    from ..locations.models import Location
    s = db.session
    versions = s.execute(select(CodVersion).order_by(CodVersion.iso3, CodVersion.version)).scalars().all()
    pcodes = dict(((i, v), n) for i, v, n in s.execute(
        select(CodPcode.iso3, CodPcode.version, func.count()).group_by(CodPcode.iso3, CodPcode.version)).all())
    used = dict(s.execute(select(Location.iso3, func.count()).group_by(Location.iso3)).all())
    by_iso: dict = {}
    for v in versions:
        by_iso.setdefault(v.iso3, []).append(v)
    out = []
    for iso3, vs in by_iso.items():
        latest = next((v for v in vs if v.status == "LATEST"), vs[-1])   # vs sorted by version
        out.append({"iso3": iso3, "country_name": latest.country_name, "versions": len(vs),
                    "latest_version": latest.version, "latest_valid_on": latest.valid_on,
                    "pcodes_latest": pcodes.get((iso3, latest.version), 0),
                    "onegms_locations": used.get(iso3, 0), "issues": sum(1 for v in vs if v.issue)})
    return jsonify(sorted(out, key=lambda c: (-c["onegms_locations"], c["iso3"])))


@bp.post("/sync")
def sync():
    """Manually refresh COD versions and current P-codes from HDX, without a pipeline run."""
    try:
        return jsonify(sync_cod_reference())
    except Exception as e:
        current_app.logger.exception("manual COD sync failed")
        status = 409 if "already running" in str(e) else 502
        raise ApiError(f"COD sync failed: {e}", status) from e


@bp.post("/countries/<iso3>/pcodes/sync")
def sync_pcodes(iso3: str):
    """Refresh one country's P-codes from Source Cooperative."""
    try:
        return jsonify(sync_country_pcodes(iso3))
    except Exception as e:
        current_app.logger.exception("manual Source Cooperative P-code sync failed for %s", iso3)
        status = 409 if "already running" in str(e) else 502
        raise ApiError(f"P-code sync failed: {e}", status) from e


@bp.get("/countries/<iso3>")
def country(iso3: str):
    iso3 = iso3.upper()
    s = db.session
    versions = s.execute(select(CodVersion).where(CodVersion.iso3 == iso3).order_by(CodVersion.version)).scalars().all()
    if not versions:
        raise NotFound(f"no COD versions for {iso3}")
    counts = {}
    for v, l, n in s.execute(select(CodPcode.version, CodPcode.level, func.count()).where(CodPcode.iso3 == iso3)
                             .group_by(CodPcode.version, CodPcode.level)).all():
        counts.setdefault(v, {})[l] = n
    build = request.args.get("build", type=int) or _latest_build_id()
    changes = s.execute(
        select(CodChange.old_version, CodChange.adm_level, CodChange.relationship_class, func.count())
        .where(CodChange.build_id == build, CodChange.iso3 == iso3)
        .group_by(CodChange.old_version, CodChange.adm_level, CodChange.relationship_class)).all()
    change_summary: dict = {}
    for ov, lvl, rel, n in changes:
        key = f"{ov}|{lvl}"
        change_summary.setdefault(key, {"old_version": ov, "adm_level": lvl, "total": 0})
        change_summary[key][rel or "none"] = n
        change_summary[key]["total"] += n
    return jsonify({
        "iso3": iso3, "country_name": versions[0].country_name,
        "versions": [{**{f: getattr(v, f) for f in VERSION_FIELDS},
                      "pcodes_by_level": counts.get(v.version, {})} for v in versions],
        "build_id": build,
        "changes": sorted(change_summary.values(), key=lambda x: (x["old_version"] or "", x["adm_level"] or 0)),
    })


@bp.get("/pcodes")
def pcodes():
    a = request.args
    P = CodPcode
    cols = {"iso3": P.iso3, "version": P.version, "level": P.level, "pcode": P.pcode, "name": P.name,
            "parent_pcode": P.parent_pcode}
    stmt = select(P.id.label("id"), *[c.label(k) for k, c in cols.items()])
    if a.get("iso3"):
        stmt = stmt.where(P.iso3 == a["iso3"].upper())
    if a.get("version"):
        stmt = stmt.where(P.version == a["version"])
    if a.get("level"):
        stmt = stmt.where(P.level == int(a["level"]))
    if a.get("q"):
        q = f"%{a['q']}%"
        stmt = stmt.where(or_(P.pcode.like(q), P.name.like(q)))
    return jsonify(paginate(db.session, stmt, cols, default_sort="pcode", default_size=50))


@bp.get("/changes")
def changes():
    a = request.args
    C = CodChange
    cols = {"iso3": C.iso3, "adm_level": C.adm_level, "old_version": C.old_version, "new_version": C.new_version,
            "old_code": C.old_code, "old_name": C.old_name, "new_code": C.new_code, "new_name": C.new_name,
            "relationship_class": C.relationship_class, "match_method": C.match_method, "a_in_b": C.a_in_b,
            "b_in_a": C.b_in_a, "similarity": C.similarity}
    build = a.get("build", type=int) or _latest_build_id()
    stmt = select(C.id.label("id"), *[c.label(k) for k, c in cols.items()]).where(C.build_id == build)
    if a.get("iso3"):
        stmt = stmt.where(C.iso3 == a["iso3"].upper())
    if a.get("old_version"):
        stmt = stmt.where(C.old_version == a["old_version"])
    if a.get("level"):
        stmt = stmt.where(C.adm_level == int(a["level"]))
    if a.get("relationship"):
        stmt = stmt.where(C.relationship_class == a["relationship"])
    if a.get("q"):
        q = f"%{a['q']}%"
        stmt = stmt.where(or_(C.old_code.like(q), C.new_code.like(q), C.old_name.like(q), C.new_name.like(q)))
    out = paginate(db.session, stmt, cols, default_sort="old_code", default_size=50)
    out["build_id"] = build
    return jsonify(out)


@bp.get("/builds")
def builds():
    rows = db.session.execute(select(CodChangeBuild).order_by(CodChangeBuild.id.desc())).scalars().all()
    return jsonify([{"id": b.id, "path": b.path, "finished_at": b.finished_at.isoformat() if b.finished_at else None,
                     "tau_match": b.tau_match, "tau_same": b.tau_same, "only_compare_with_latest":
                     b.only_compare_with_latest, "topo_tools_version": b.topo_tools_version, "countries": b.countries,
                     "n_rows": b.n_rows, "first_used_run_id": b.first_used_run_id} for b in rows])
