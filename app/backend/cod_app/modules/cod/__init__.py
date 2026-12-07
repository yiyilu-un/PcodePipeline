from flask import Blueprint

bp = Blueprint("cod", __name__, url_prefix="/api/cod")

from . import routes  # noqa: E402,F401
