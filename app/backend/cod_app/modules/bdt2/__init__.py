"""BDT2 beneficiary data matched to HPC severity."""
from flask import Blueprint

bp = Blueprint("bdt2", __name__, url_prefix="/api/bdt2")

from . import routes  # noqa: E402,F401
