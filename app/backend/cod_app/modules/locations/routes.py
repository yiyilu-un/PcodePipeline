from flask import jsonify

from . import bp, service


@bp.get("")
def list_locations():
    return jsonify(service.list_locations())


@bp.get("/filters")
def filters():
    return jsonify(service.filters())


@bp.get("/<int:location_id>")
def location_detail(location_id: int):
    return jsonify(service.location_detail(location_id))
