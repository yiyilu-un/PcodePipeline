"""Manual refresh of the HPC / JIAF master table."""
from __future__ import annotations

import io
import threading
import urllib.request
from datetime import datetime
from types import SimpleNamespace

import pandas as pd

from ...extensions import db

HPC_URL = "https://pfbi-webjob-contribution-prod-g7b3h4b9ftfahnbk.eastus2-01.azurewebsites.net/download/hpc/hpc.csv"
_sync_lock = threading.Lock()


def _download_hpc() -> pd.DataFrame:
    request = urllib.request.Request(HPC_URL, headers={"User-Agent": "cod-pipeline-hpc-sync"})
    with urllib.request.urlopen(request, timeout=180) as response:
        raw = response.read()
    return pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False, encoding="utf-8-sig")


def sync_hpc_reference() -> dict:
    if not _sync_lock.acquire(blocking=False):
        raise RuntimeError("an HPC sync is already running")
    try:
        hpc = _download_hpc()
        required = {"plan_year", "Pcode", "Cluster"}
        missing = required - set(hpc.columns)
        if missing:
            raise ValueError(f"hpc.csv is missing columns: {', '.join(sorted(missing))}")
        if hpc.empty:
            raise ValueError("hpc.csv returned no rows")
        keys = hpc[list(required)].fillna("").astype(str).apply(lambda col: col.str.strip())
        if not all(keys[column].ne("").any() for column in required):
            raise ValueError("hpc.csv contains no usable keys")

        from ..runs.ingest_lines import load_hpc

        sync_id = datetime.now().strftime("%Y%m%d_%H%M%S_sync")
        manual = SimpleNamespace(id=sync_id, hpc_added=0, hpc_changed=0, hpc_removed=0)
        load_hpc(manual, hpc)
        from ..runs.service import latest_run_id
        from .matching import refresh_hpc_match
        run_id = latest_run_id()
        match = refresh_hpc_match(run_id) if run_id else {}
        db.session.commit()
        return {
            "rows": len(hpc), "added": manual.hpc_added, "changed": manual.hpc_changed,
            "removed": manual.hpc_removed, "synced_at": datetime.now().isoformat(timespec="seconds"),
            "sync_id": sync_id, **match,
        }
    except Exception:
        db.session.rollback()
        raise
    finally:
        _sync_lock.release()
