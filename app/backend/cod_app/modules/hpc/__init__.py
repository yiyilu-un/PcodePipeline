"""HPC / JIAF master data."""
from flask import Blueprint

bp = Blueprint("hpc", __name__, url_prefix="/api/hpc")

from . import routes  # noqa: E402,F401
