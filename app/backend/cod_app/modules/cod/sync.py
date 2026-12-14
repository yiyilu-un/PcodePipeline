"""Manual refresh of the country crosswalk, and of one country's P-codes (pcode_master)."""
from __future__ import annotations

import importlib.util
import re
import threading
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime


from ...config import PROJECT_DIR
from ...extensions import db

_sync_lock = threading.Lock()
SOURCECOOP_BUCKET_URL = "https://data.source.coop/hdx"
SOURCECOOP_DATA_URL = f"{SOURCECOOP_BUCKET_URL}/cod-ab/matched"
S3_NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"


def _hdx_builder():
    """Load the pipeline's existing HDX parser without maintaining a second implementation."""
    path = PROJECT_DIR / "scripts" / "build_cod_versions_hdx.py"
    spec = importlib.util.spec_from_file_location("cod_hdx_builder", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load HDX builder from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "cod-pcodes-sync"})
    with urllib.request.urlopen(req, timeout=300) as response:
        return response.read()


def _sourcecoop_keys(prefix: str) -> list[str]:
    keys, token = [], None
    while True:
        query = {"list-type": "2", "prefix": prefix}
        if token:
            query["continuation-token"] = token
        root = ET.fromstring(_http_get(f"{SOURCECOOP_BUCKET_URL}/?{urllib.parse.urlencode(query)}"))
        keys.extend(k.text for k in root.iter(f"{S3_NS}Key") if k.text)
        truncated = root.find(f"{S3_NS}IsTruncated")
        if truncated is None or truncated.text != "true":
            return keys
        next_token = root.find(f"{S3_NS}NextContinuationToken")
        if next_token is None or not next_token.text:
            raise RuntimeError("Source Cooperative returned a truncated listing without a continuation token")
        token = next_token.text


def sync_cod_reference() -> dict:
    """Refresh the country crosswalk. The COD version table is not refreshed from HDX any more: HDX publishes only the
    new P-code format, and the pipeline uses the frozen legacy versions (legacy_cod.py, `flask cod freeze-legacy-cod`).
    The new-format P-codes are refreshed by `flask cod sync-pcode-master` (pcode_master.py)."""
    if not _sync_lock.acquire(blocking=False):
        raise RuntimeError("a COD sync is already running")
    try:
        from .country_crosswalk import refresh_country_crosswalk
        from .models import CodVersion
        info = refresh_country_crosswalk()
        return {**info, "versions": db.session.query(CodVersion).count(),
                "countries": db.session.query(CodVersion.iso3).distinct().count(),
                "synced_at": datetime.now().isoformat(timespec="seconds")}
    except Exception:
        db.session.rollback()
        raise
    finally:
        _sync_lock.release()


def sync_country_pcodes(iso3: str) -> dict:
    """Refresh one country in pcodeppl_cod_pcode_master: its HDX file and, again, its old versions on source.coop."""
    from .pcode_master import sync_pcode_master
    iso3 = iso3.strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", iso3):
        raise ValueError("ISO3 must contain exactly three letters")
    if not _sync_lock.acquire(blocking=False):
        raise RuntimeError("a COD sync is already running")
    try:
        result = sync_pcode_master([iso3], refresh_history=True, force=True)
    finally:
        _sync_lock.release()
    if result["failed"]:
        raise RuntimeError(result["failed"][iso3])
    return {"iso3": iso3, **{k: result[k] for k in ("added", "changed", "removed", "sync_id")},
            "synced_at": datetime.now().isoformat(timespec="seconds")}
