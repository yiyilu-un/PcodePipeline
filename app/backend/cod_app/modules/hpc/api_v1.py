"""Public read API for other systems.

    /v1/matches     HPC severity rows with the OneGMS locations they match (app/docs/hpc-matches-api.md)

The match rules are in matching.py. The response shapes are a contract: add fields freely, but renaming or removing one needs a new version.
"""
from __future__ import annotations

import csv
import hmac
import io
import re

from flask import Response, current_app, jsonify, request
from sqlalchemy import select

from ...common.errors import ApiError, BadRequest
from ...common.pagination import page_args
from ...extensions import db
from ...orm.scd2 import as_of
from ..locations.models import LocationMaster, OnegmsLocation
from . import bp
from .matching import class_of, in_classes, matched_codes, on_hpc_row, parse_classes
from .models import HpcSeverity

H = HpcSeverity

HPC_FIELDS = ("plan_year", "plan_id", "country", "cluster", "global_cluster_id", "global_cluster_name",
              "pcode", "disaggregation_location", "adm_level", "admin0_pcode", "admin1_pcode",
              "severity", "ic_severity", "people_in_need", "people_targeted", "people_targeted_prioritized",
              "people_reached", "people_reached_prioritized")
# API field -> pcodeppl_hpc column, where they differ
HPC_ATTRS = {"pcode": "hpc_pcode", "disaggregation_location": "hpc_location_name", "admin0_pcode": "hpc_admin0_pcode",
             "admin1_pcode": "hpc_admin1_pcode"}


def _check_api_key() -> None:
    """Required only when HPC_API_KEY is set."""
    expected = current_app.config.get("HPC_API_KEY")
    if expected and not hmac.compare_digest(request.headers.get("X-API-Key", "").encode(), expected.encode()):
        raise ApiError("missing or wrong X-API-Key header", 401)


def _int_arg(name: str) -> int | None:
    value = request.args.get(name)
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        raise BadRequest(f"{name} must be an integer") from None


def _locations_by_pcode(run_id: str, pcodes: list[str], classes: list[str]) -> dict[tuple[str, int], list[dict]]:
    M = LocationMaster
    stmt = (select(M.location_id, M.pooled_fund_id, M.pooled_fund_name, M.iso3,
                   M.location_mapped_code.label("template"), M.onegms_location_name.label("location_name"),
                   M.onegms_pcode, M.admin_level, M.cod_new_pcode.label("suggested_pcode"),
                   M.cod_new_location_name.label("suggested_name"),
                   M.relationship_class, M.needs_review)
            .where(as_of(M, run_id), M.cod_new_pcode.in_(pcodes), in_classes(M.relationship_class, classes))
            .order_by(M.pooled_fund_id, M.location_mapped_code, M.location_id))
    found = [dict(row) for row in db.session.execute(stmt).mappings()]
    # allocation years of these locations' lines as of the run: a location matches only HPC rows of these plan years
    years: dict[int, set[int]] = {}
    ids = sorted({x["location_id"] for x in found})
    O = OnegmsLocation
    for i in range(0, len(ids), 1000):
        for location_id, year in db.session.execute(
                select(O.location_id, O.allocation_year).distinct()
                .where(O.location_id.in_(ids[i:i + 1000]), O.allocation_year.is_not(None), as_of(O, run_id))):
            years.setdefault(location_id, set()).add(year)
    out: dict[tuple[str, int], list[dict]] = {}
    for item in found:
        item["cod_change"] = class_of(item.pop("relationship_class"))
        item["allocation_years"] = sorted(years.get(item["location_id"], ()))
        for year in item["allocation_years"]:
            # keyed case-insensitively, as SQL Server compares P-codes
            out.setdefault((item["suggested_pcode"].upper(), year), []).append(item)
    return out


def _items(run_id: str, rows: list, classes: list[str]) -> list[dict]:
    pcodes = sorted({r.hpc_pcode for r in rows if r.hpc_pcode})
    locations: dict[tuple[str, int], list[dict]] = {}
    for i in range(0, len(pcodes), 1000):   # SQL Server allows about 2100 parameters per query
        locations.update(_locations_by_pcode(run_id, pcodes[i:i + 1000], classes))
    items = []
    for r in rows:
        found = locations.get(((r.hpc_pcode or "").upper(), r.plan_year), [])
        items.append({**{f: getattr(r, HPC_ATTRS.get(f, f)) for f in HPC_FIELDS}, "matched": bool(found),
                      "matched_locations": found})
    return items


def _csv_cell(value):
    # a text starting with = + - @ would run as a formula when the file is opened in Excel
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")) and not re.fullmatch(r"-?\d+(\.\d+)?", value):
        return f"'{value}"
    return value


def _csv_file(name: str, header: list[str], rows) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows([_csv_cell(v) for v in row] for row in rows)
    # the BOM makes Excel read the file as UTF-8
    return Response("\ufeff" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _csv_response(run_id: str, items: list[dict]) -> Response:
    """One line per HPC row, like the HPC page: several matched locations still give one suggested code and name.
    Their templates, original OneGMS codes and names are #-joined, in the same order in the three columns."""
    rows = []
    header = ["run_id", *HPC_FIELDS, "matched", "onegms_template", "onegms_pcode", "onegms_name",
              "onegms_suggested_pcode", "onegms_suggested_name"]
    for item in items:
        found = item["matched_locations"]
        originals = list(dict.fromkeys(tuple(x[f] or "" for f in ("template", "onegms_pcode", "location_name"))
                                       for x in found))
        code = item["pcode"] if found else None
        name = min((x["suggested_name"] or "" for x in found), default=None)   # the page takes the same one
        rows.append([run_id, *[item[f] for f in HPC_FIELDS], item["matched"],
                     *("#".join(x[k] for x in originals) for k in range(3)), code, name])
    return _csv_file(f"hpc_matches_{run_id}.csv", header, rows)


def _common_args() -> tuple[str, list[str], str, str]:
    """Checks the key; (run_id, COD change classes, matched, output format)."""
    _check_api_key()
    from ..runs.service import latest_run_id

    run_id = latest_run_id()
    if not run_id:
        raise ApiError("no successful pipeline run yet, so nothing can be matched", 503)
    matched = request.args.get("matched", "1")
    if matched not in ("1", "0", "all"):
        raise BadRequest("matched must be 1, 0 or all")
    output = request.args.get("$format", "json").lower()
    if output not in ("json", "csv"):
        raise BadRequest("$format must be json or csv")
    return run_id, parse_classes(request.args.get("classes")), matched, output


def _paging() -> tuple[int, int]:
    try:
        return page_args(default_size=100)
    except ValueError:
        raise BadRequest("page and page_size must be integers") from None


@bp.get("/v1/matches")
def hpc_matches():
    run_id, classes, matched, output = _common_args()
    args = request.args
    conditions = [H.valid_to_run_id.is_(None)]
    matches = matched_codes(run_id, classes)
    if matched != "all":
        conditions.append(matches.c.pcode.is_not(None) if matched == "1" else matches.c.pcode.is_(None))
    year, level = _int_arg("year"), _int_arg("level")
    if year is not None:
        conditions.append(H.plan_year == year)
    if level is not None:
        conditions.append(H.adm_level == level)
    countries = [c.strip() for c in args.get("country", "").split(",") if c.strip()]
    if countries:
        conditions.append(H.country.in_(countries))
    if args.get("cluster"):
        conditions.append(H.cluster == args["cluster"])
    pcodes = [c.strip() for c in args.get("pcode", "").split(",") if c.strip()]
    if pcodes:
        conditions.append(H.hpc_pcode.in_(pcodes))

    query = select(H).outerjoin(matches, on_hpc_row(matches)).where(*conditions).order_by(H.plan_year.desc(), H.hpc_pcode, H.cluster, H.id)
    if output == "csv":   # the whole result in one file, no paging
        return _csv_response(run_id, _items(run_id, db.session.execute(query).scalars().all(), classes))

    page, size = _paging()
    total = db.session.execute(select(db.func.count()).select_from(H).outerjoin(matches, on_hpc_row(matches)).where(*conditions)).scalar_one()
    rows = db.session.execute(query.offset((page - 1) * size).limit(size)).scalars().all()
    return jsonify({"run_id": run_id, "classes": classes, "total": total, "page": page, "page_size": size,
                    "items": _items(run_id, rows, classes)})
