"""Download the BDT2 beneficiary-by-location CSV. Kept in memory for a short time, never stored."""
from __future__ import annotations

import csv
import io
import time
import urllib.parse
import urllib.request
from datetime import datetime

from flask import current_app

CACHE_SECONDS = 600
_cache: dict[tuple[str, str], tuple[float, dict]] = {}


def source_url(group: str) -> str:
    query = {"isByLocation": "true", "process_status": "all", "group_name": group, "$format": "csv"}
    return f"{current_app.config['BDT2_BENEFICIARY_URL']}?{urllib.parse.urlencode(query, safe='$')}"


def download(url: str) -> str:
    with urllib.request.urlopen(url, timeout=180) as r:
        return r.read().decode("utf-8-sig")


def fetch(group: str, refresh: bool = False) -> dict:
    """{columns, rows, fetched_at, url}"""
    url = source_url(group)
    key = (url, group)
    hit = _cache.get(key)
    if hit and not refresh and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    reader = csv.DictReader(io.StringIO(download(url)))
    rows = list(reader)
    columns = reader.fieldnames or []
    missing = [c for c in ("PFId", "PFName", "Pcode", "AdminName", "LocPath") if c not in columns]
    if missing:
        raise ValueError(f"BDT2 CSV lacks the columns {', '.join(missing)}")
    data = {"columns": columns, "rows": rows, "url": url, "fetched_at": datetime.now().isoformat(timespec="seconds")}
    _cache[key] = (time.monotonic(), data)
    return data
