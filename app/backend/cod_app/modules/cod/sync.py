"""Manual refresh of COD version metadata and current P-codes from HDX."""
from __future__ import annotations

import importlib.util
import re
import tempfile
import threading
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import delete, select

from ...config import PROJECT_DIR
from ...extensions import db
from .ingest_cod import load_pcodes, load_versions
from .models import CodPcode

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


def _download_hdx() -> tuple[pd.DataFrame, pd.DataFrame]:
    hdx = _hdx_builder()
    latest = hdx.download_csv(hdx.LATEST_URL)
    historic = hdx.download_csv(hdx.HISTORIC_URL)
    versions = hdx.fill_valid_to(hdx.latest_rows(latest) + hdx.historic_rows(historic))
    return versions, latest


def _latest_pcodes(global_pcodes: pd.DataFrame) -> pd.DataFrame:
    required = {"Location", "Version", "Admin Level", "P-Code", "Name"}
    missing = required - set(global_pcodes.columns)
    if missing:
        raise ValueError(f"global_pcodes.csv is missing columns: {', '.join(sorted(missing))}")
    g = global_pcodes.fillna("").astype(str)
    g = g[g["Admin Level"].str.strip().str.isdigit()].copy()
    out = pd.DataFrame({
        "iso3": g["Location"].str.upper(),
        "version": g["Version"],
        "level": g["Admin Level"].astype(int),
        "pcode": g["P-Code"],
        "names": g["Name"],
    })
    return out.drop_duplicates(["iso3", "version", "level", "pcode"])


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


def _download_sourcecoop_pcodes(iso3: str) -> pd.DataFrame:
    """Download every published version/admin-level Parquet for one country."""
    import duckdb

    low = iso3.lower()
    pattern = re.compile(rf"^cod-ab/matched/{low}/(v\d+)/{low}_admin(\d+)/{low}_admin\2\.parquet$")
    files = [(match[1], int(match[2])) for key in _sourcecoop_keys(f"cod-ab/matched/{low}/")
             if (match := pattern.match(key))]
    if not files:
        raise ValueError(f"Source Cooperative has no COD P-code files for {iso3}")

    rows = []
    connection = duckdb.connect()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            for version, level in sorted(files):
                name = f"{low}_admin{level}"
                path = Path(tmp) / f"{name}_{version}.parquet"
                path.write_bytes(_http_get(f"{SOURCECOOP_DATA_URL}/{low}/{version}/{name}/{name}.parquet"))
                columns = [c[0] for c in connection.sql(
                    f"DESCRIBE SELECT * FROM read_parquet('{path.as_posix()}')").fetchall()]
                name_columns = [c for c in columns if re.fullmatch(rf"adm{level}_name\d?", c)]
                selected = ", ".join([f"adm{level}_pcode"] + name_columns)
                for record in connection.sql(
                        f"SELECT {selected} FROM read_parquet('{path.as_posix()}')").fetchall():
                    rows.append({"iso3": iso3, "version": version, "level": level, "pcode": record[0],
                                 "names": "|".join(str(n) for n in record[1:] if n)})
    finally:
        connection.close()
    return pd.DataFrame(rows, columns=["iso3", "version", "level", "pcode", "names"]).drop_duplicates(
        ["iso3", "version", "level", "pcode"])


def sync_cod_reference() -> dict:
    """Download HDX data and atomically refresh versions plus every current version's P-codes."""
    if not _sync_lock.acquire(blocking=False):
        raise RuntimeError("a COD sync is already running")
    try:
        versions, global_pcodes = _download_hdx()
        if versions.empty:
            raise ValueError("HDX returned no COD versions")
        pcodes = _latest_pcodes(global_pcodes)
        if pcodes.empty:
            raise ValueError("HDX returned no current P-codes")

        sync_id = datetime.now().strftime("%Y%m%d_%H%M%S_sync")
        info = load_versions(versions, sync_id)

        # The normal pipeline loads a version once. A manual sync deliberately replaces the
        # current-version rows so corrections published under the same version are also picked up.
        current_keys = set(zip(pcodes["iso3"], pcodes["version"]))
        replaced = 0
        for iso3, version in current_keys:
            result = db.session.execute(delete(CodPcode).where(CodPcode.iso3 == iso3,
                                                               CodPcode.version == version))
            replaced += result.rowcount or 0
        db.session.flush()
        info.update(load_pcodes(pcodes, global_pcodes, sync_id))
        db.session.commit()
        try:  # separate transaction: an OneGMS outage must not undo the COD refresh
            from .country_crosswalk import refresh_country_crosswalk
            info.update(refresh_country_crosswalk())
        except Exception as e:
            db.session.rollback()
            info["crosswalk_error"] = str(e)
        return {
            **info,
            "pcodes_replaced": replaced,
            "countries": int(versions["iso3"].nunique()),
            "synced_at": datetime.now().isoformat(timespec="seconds"),
            "sync_id": sync_id,
        }
    except Exception:
        db.session.rollback()
        raise
    finally:
        _sync_lock.release()


def sync_country_pcodes(iso3: str) -> dict:
    """Refresh one country's P-codes from Source Cooperative in a single transaction."""
    iso3 = iso3.strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", iso3):
        raise ValueError("ISO3 must contain exactly three letters")
    if not _sync_lock.acquire(blocking=False):
        raise RuntimeError("a COD sync is already running")
    try:
        pcodes = _download_sourcecoop_pcodes(iso3)
        if pcodes.empty:
            raise ValueError(f"Source Cooperative returned no P-codes for {iso3}")
        sync_id = datetime.now().strftime("%Y%m%d_%H%M%S_sync")

        existing = db.session.execute(select(CodPcode).where(CodPcode.iso3 == iso3)).scalars().all()
        preserved = {(p.version, p.level, p.pcode): (p.first_seen_run_id, p.parent_pcode) for p in existing}
        refreshed_keys = set(zip(pcodes["version"], pcodes["level"].astype(int)))
        replaced = 0
        for version, level in refreshed_keys:
            result = db.session.execute(delete(CodPcode).where(
                CodPcode.iso3 == iso3, CodPcode.version == version, CodPcode.level == level))
            replaced += max(result.rowcount or 0, 0)
        db.session.flush()
        info = load_pcodes(pcodes, None, sync_id)
        db.session.flush()

        for pcode in db.session.execute(select(CodPcode).where(CodPcode.iso3 == iso3)).scalars():
            old = preserved.get((pcode.version, pcode.level, pcode.pcode))
            if old:
                pcode.first_seen_run_id, pcode.parent_pcode = old
        db.session.commit()
        return {
            **info,
            "iso3": iso3,
            "versions": int(pcodes["version"].nunique()),
            "admin_levels": len(refreshed_keys),
            "pcodes_replaced": replaced,
            "synced_at": datetime.now().isoformat(timespec="seconds"),
        }
    except Exception:
        db.session.rollback()
        raise
    finally:
        _sync_lock.release()
