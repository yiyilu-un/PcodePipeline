"""HPC / JIAF master data."""
from flask import Blueprint

bp = Blueprint("hpc", __name__, url_prefix="/api/hpc")

from . import api_v1, routes  # noqa: E402,F401
