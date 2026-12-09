from flask import jsonify

from . import bp, service


@bp.get("")
def list_runs():
    return jsonify(service.list_runs())


@bp.get("/template-versions")
def template_versions():
    return jsonify(service.template_versions())


@bp.get("/<run_id>")
def run_detail(run_id: str):
    return jsonify(service.run_detail(run_id))


@bp.get("/<run_id>/diff")
def run_diff(run_id: str):
    return jsonify(service.run_diff(run_id))
