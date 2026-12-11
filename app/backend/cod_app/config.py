"""Settings from environment (.env in app/backend)."""
from __future__ import annotations

import os
import urllib.parse
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent.parent


def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if url:
        return url
    host = os.environ.get("DB_HOST", "localhost,1434")
    name = os.environ.get("DB_NAME", "cod_pipeline")
    user = os.environ.get("DB_USER", "sa")
    pwd = os.environ.get("DB_PASS", "")
    driver = os.environ.get("ODBC_DRIVER", "ODBC Driver 18 for SQL Server")
    odbc = (f"DRIVER={{{driver}}};SERVER={host};DATABASE={name};UID={user};PWD={pwd};"
            "Encrypt=yes;TrustServerCertificate=yes")
    return "mssql+pyodbc:///?odbc_connect=" + urllib.parse.quote_plus(odbc)


class Config:
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    JSON_SORT_KEYS = False

    def __init__(self) -> None:
        self.SQLALCHEMY_DATABASE_URI = database_url()
        runs = os.environ.get("RUNS_DIR", "")
        self.RUNS_DIR = str((BACKEND_DIR / runs).resolve()) if runs else str(PROJECT_DIR / "output" / "runs")
        self.DEV_USER_EMAIL = os.environ.get("DEV_USER_EMAIL", "dev@localhost")
        self.HPC_API_KEY = os.environ.get("HPC_API_KEY", "")   # empty = /api/hpc/v1/* needs no key
        self.BDT2_BENEFICIARY_URL =os.environ.get(
            "BDT2_BENEFICIARY_URL", "https://pfbi-eastus2-api-site.azurewebsites.net/bdt2/api/public/v1/beneficiary/")
        self.FRONTEND_DIR = os.environ.get("FRONTEND_DIR", str(BACKEND_DIR.parent / "frontend" / "dist"))
