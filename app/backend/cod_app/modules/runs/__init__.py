from flask import Blueprint

bp = Blueprint("runs", __name__, url_prefix="/api/runs")

from . import routes  # noqa: E402,F401
