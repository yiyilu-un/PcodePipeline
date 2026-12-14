"""BDT2 beneficiaries x HPC severity: fetched and matched on request, nothing is stored."""
from __future__ import annotations

import csv
import io
import re
from collections import Counter

from flask import Response, jsonify, request
from sqlalchemy import select

from ...common.errors import ApiError
from ...common.pagination import page_args
from ...extensions import db
from ..hpc.matching import DEFAULT_CLASSES, class_of, parse_classes
from ...orm.scd2 import as_of
from ..locations.models import LocationMaster
from ..runs.service import latest_run_id
from . import bp
from .matching import ADDED_COLUMNS, CLUSTER, RESULTS, match_rows
from .source import fetch

DEFAULT_GROUP = "US_Tranche1_2026"
# list columns: response key -> CSV column or match field
FIELDS = {
    "fund_id": "PFId", "fund": "PFName", "pcode": "Pcode", "location_path": "LocPath", "admin_name": "AdminName",
    "targeted": "TotTarg", "reached": "TotAch", "projects": "TotProjects",
    **{k: k for k in (*ADDED_COLUMNS, "match_result", "iso3")},
}
NUMERIC = {"targeted", "reached", "projects", "ic_severity"}


def _matched() -> tuple[dict, list[dict], str, list[str]]:
    group = (request.args.get("group") or DEFAULT_GROUP).strip()
    if not re.fullmatch(r"[\w .-]{1,100}", group):
        raise ApiError("invalid group name")
    run_id = latest_run_id()
    if not run_id:
        raise ApiError("no pipeline run in the database yet", 409)
    try:
        source = fetch(group, refresh=request.args.get("refresh") == "1")
    except Exception as e:
        raise ApiError(f"BDT2 download failed: {e}", 502) from e
    classes = parse_classes(request.args.get("classes"))
    return source, match_rows(source["rows"], run_id, classes), run_id, classes


def _filtered(rows: list[dict]) -> list[dict]:
    a = request.args
    if a.get("fund"):
        rows = [r for r in rows if r.get("PFId") == a["fund"]]
    if a.get("result"):
        rows = [r for r in rows if r["match_result"] == a["result"]]
    if a.get("name_check"):
        rows = [r for r in rows if r["name_check"]]
    if a.get("q"):
        q = a["q"].lower()
        rows = [r for r in rows if any(q in str(r.get(f) or "").lower()
                                       for f in ("Pcode", "AdminName", "LocPath", "suggested_pcode", "PFName"))]
    return rows


def _sorted(rows: list[dict]) -> list[dict]:
    sort = request.args.get("sort")
    if sort not in FIELDS:
        return rows
    field = FIELDS[sort]

    def key(r):
        v = str(r.get(field) or "")
        if sort in NUMERIC:
            try:
                return float(v.split("|")[0])
            except ValueError:
                return -1.0
        return v.lower()

    return sorted(rows, key=key, reverse=request.args.get("dir") == "desc")


@bp.get("")
def list_matches():
    source, rows, run_id, classes = _matched()
    funds = sorted({(r.get("PFId"), r.get("PFName")) for r in rows}, key=lambda f: f[1] or "")
    in_fund = [r for r in rows if r.get("PFId") == request.args["fund"]] if request.args.get("fund") else rows
    counts = Counter(r["match_result"] for r in in_fund)
    filtered = _sorted(_filtered(rows))
    page, size = page_args()
    items = [{"id": i, **{k: r.get(f, "") for k, f in FIELDS.items()}}
             for i, r in enumerate(filtered[(page - 1) * size: page * size], start=(page - 1) * size)]
    all_classes = sorted({class_of(c) for c in db.session.execute(
        select(LocationMaster.relationship_class).where(as_of(LocationMaster, run_id)).distinct()).scalars()}
        - {None})
    return jsonify({
        "items": items, "total": len(filtered), "page": page, "page_size": size,
        "source": {"url": source["url"], "fetched_at": source["fetched_at"], "rows": len(rows),
                   "group": request.args.get("group") or DEFAULT_GROUP},
        "steps": {"rows": len(in_fund), "with_suggested": sum(1 for r in in_fund if r["suggested_pcode"]),
                  "with_ic": sum(1 for r in in_fund if r["ic_severity"]),
                  "name_check": sum(1 for r in in_fund if r["name_check"])},
        "results": [{"code": c, "label": RESULTS[c], "rows": counts[c]} for c in RESULTS if counts[c]],
        "filters": {"funds": [{"id": i, "name": n} for i, n in funds]},
        "match": {"run_id": run_id, "cluster": CLUSTER, "classes": classes, "default_classes": list(DEFAULT_CLASSES),
                  "all_classes": all_classes},
    })


@bp.get("/export")
def export():
    source, rows, run_id, _ = _matched()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(source["columns"] + list(ADDED_COLUMNS.values()))
    for r in _filtered(rows):
        values = [r.get(c, "") for c in source["columns"]] + [r.get(k, "") for k in ADDED_COLUMNS]
        # a text starting with = + - @ would run as a formula when the file is opened in Excel
        w.writerow([f"'{v}" if isinstance(v, str) and v[:1] in "=+-@" and not re.fullmatch(r"-?\d+(\.\d+)?", v) else v
                    for v in values])
    name = f"bdt2_hpc_severity_{run_id}.csv"
    return Response("﻿" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
