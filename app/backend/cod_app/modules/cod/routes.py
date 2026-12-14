"""COD reference: countries and their versions, P-codes per version, change-table rows."""
from flask import current_app, jsonify, request
from sqlalchemy import func, or_, select

from ...common.errors import ApiError, NotFound
from ...common.pagination import paginate
from ...extensions import db
from . import bp
from .change_pairs import current_pairs
from .models import CodChange, CodChangePair, CodPcodeMaster, CodVersion
from .sync import sync_cod_reference, sync_country_pcodes

P = CodPcodeMaster
P_CURRENT = P.valid_to_run_id.is_(None)
VERSION_FIELDS = ["iso3", "country_name", "version", "status", "admin_levels", "admin_level_max", "valid_on",
                  "valid_to", "feature_counts", "issue", "first_seen_run_id", "last_seen_run_id",
                  "status_changed_run_id"]


def _current_changes():
    """Rows of each country's change-table pairs of its latest run."""
    return CodChange.pair_id.in_(select(CodChangePair.id).where(current_pairs()))


@bp.get("/countries")
def countries():
    """One row per country: number of versions, the latest one, P-codes loaded and OneGMS use."""
    from ..locations.models import LocationMaster as M
    s = db.session
    versions = s.execute(select(CodVersion).order_by(CodVersion.iso3, CodVersion.version)).scalars().all()
    pcodes = dict(((i, v), n) for i, v, n in s.execute(
        select(P.iso3, P.version, func.count()).where(P_CURRENT).group_by(P.iso3, P.version)).all())
    used = dict(s.execute(select(M.iso3, func.count()).where(M.valid_to_run_id.is_(None)).group_by(M.iso3)).all())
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
    """Manually refresh the country crosswalk (the legacy COD versions are frozen: legacy_cod.py)."""
    try:
        return jsonify(sync_cod_reference())
    except Exception as e:
        current_app.logger.exception("manual COD sync failed")
        status = 409 if "already running" in str(e) else 502
        raise ApiError(f"COD sync failed: {e}", status) from e


@bp.post("/countries/<iso3>/pcodes/sync")
def sync_pcodes(iso3: str):
    """Refresh one country's P-codes: HDX and source.coop (pcodeppl_cod_pcode_master)."""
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
    for v, l, n in s.execute(select(P.version, P.level, func.count()).where(P.iso3 == iso3, P_CURRENT)
                             .group_by(P.version, P.level)).all():
        counts.setdefault(v, {})[l] = n
    change_run = s.execute(select(func.max(CodChangePair.last_used_run_id)).where(
        CodChangePair.iso3 == iso3)).scalar()
    changes = s.execute(
        select(CodChange.cod_old_version, CodChange.adm_level, CodChange.relationship_class, func.count())
        .where(_current_changes(), CodChange.iso3 == iso3)
        .group_by(CodChange.cod_old_version, CodChange.adm_level, CodChange.relationship_class)).all()
    change_summary: dict = {}
    for ov, lvl, rel, n in changes:
        key = f"{ov}|{lvl}"
        change_summary.setdefault(key, {"cod_old_version": ov, "adm_level": lvl, "total": 0})
        change_summary[key][rel or "none"] = n
        change_summary[key]["total"] += n
    return jsonify({
        "iso3": iso3, "country_name": versions[0].country_name,
        "versions": [{**{f: getattr(v, f) for f in VERSION_FIELDS},
                      "pcodes_by_level": counts.get(v.version, {})} for v in versions],
        "change_run_id": change_run,
        "changes": sorted(change_summary.values(), key=lambda x: (x["cod_old_version"] or "", x["adm_level"] or 0)),
    })


@bp.get("/pcodes")
def pcodes():
    a = request.args
    cols = {"iso3": P.iso3, "version": P.version, "level": P.level, "pcode": P.pcode, "name": P.name,
            "parent_pcode": P.parent_pcode}
    stmt = select(P.id.label("id"), *[c.label(k) for k, c in cols.items()]).where(P_CURRENT)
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
    cols = {"iso3": C.iso3, "adm_level": C.adm_level, "cod_old_version": C.cod_old_version, "cod_new_version": C.cod_new_version,
            "cod_old_pcode": C.cod_old_pcode, "cod_old_location_name": C.cod_old_location_name, "cod_new_pcode": C.cod_new_pcode, "cod_new_location_name": C.cod_new_location_name,
            "relationship_class": C.relationship_class, "match_method": C.match_method, "a_in_b": C.a_in_b,
            "b_in_a": C.b_in_a, "similarity": C.similarity}
    stmt = select(C.id.label("id"), *[c.label(k) for k, c in cols.items()]).where(_current_changes())
    if a.get("iso3"):
        stmt = stmt.where(C.iso3 == a["iso3"].upper())
    if a.get("cod_old_version"):
        stmt = stmt.where(C.cod_old_version == a["cod_old_version"])
    if a.get("level"):
        stmt = stmt.where(C.adm_level == int(a["level"]))
    if a.get("relationship"):
        stmt = stmt.where(C.relationship_class == a["relationship"])
    if a.get("q"):
        q = f"%{a['q']}%"
        stmt = stmt.where(or_(C.cod_old_pcode.like(q), C.cod_new_pcode.like(q), C.cod_old_location_name.like(q), C.cod_new_location_name.like(q)))
    return jsonify(paginate(db.session, stmt, cols, default_sort="cod_old_pcode", default_size=50))


@bp.get("/change-pairs")
def change_pairs():
    """The stored change-table pairs of a country (?iso3=), newest use first."""
    P = CodChangePair
    stmt = select(P).order_by(P.last_used_run_id.desc(), P.adm_level, P.old_version)
    if request.args.get("iso3"):
        stmt = stmt.where(P.iso3 == request.args["iso3"].upper())
    fields = ("id", "iso3", "adm_level", "old_version", "new_version", "comparison_type", "old_valid_on",
              "new_valid_on", "tau_match", "tau_same", "topo_tools_version", "n_rows", "computed_on",
              "first_used_run_id", "last_used_run_id")
    return jsonify([{f: getattr(p, f) for f in fields} for p in db.session.execute(stmt).scalars()])
