from flask import Blueprint

bp = Blueprint("locations", __name__, url_prefix="/api/locations")

from . import routes  # noqa: E402,F401
