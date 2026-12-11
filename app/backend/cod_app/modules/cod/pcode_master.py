"""pcodeppl_cod_pcode_master: every COD unit of every version, one table.

Latest   HDX dataset cod-ab-<iso3>, the XLSX resource (new P-codes AFG.001, old ones in adm<N>_srcid).
History  source.coop hdx/cod-ab/matched/<iso3>/vNN/ (old P-codes, no srcid).

A snapshot is iso3 x pcode_format x version x valid_on. Loading a snapshot again replaces its rows; a new snapshot is
added next to the older ones. The HDX snapshot is the only one with is_latest_version. Latitude / longitude stay empty
(they are in the gdb.zip, not loaded)."""
from __future__ import annotations

import io
import json
import re
import tempfile
from pathlib import Path

import pandas as pd
from sqlalchemy import delete, func, select, update

from ...extensions import db
from ...orm.base import utcnow
from ..locations.models import OnegmsLocation
from .country_crosswalk import COD_METADATA_URL, _read_csv, country_names
from .ingest_cod import _insert
from .models import CodPcodeMaster, CountryCrosswalk
from .sync import SOURCECOOP_BUCKET_URL, _http_get, _sourcecoop_keys

HDX_PACKAGE_URL = "https://data.humdata.org/api/3/action/package_show?id=cod-ab-{iso3}"
ISO3_PCODE = re.compile(r"^[A-Z]{3}(\.\d+)+$")
ACTOR = "sync:pcode-master"
M = CodPcodeMaster


# ---------------------------------------------------------------- download and parse

def _text(v) -> str | None:
    if v is None or pd.isna(v):
        return None
    return str(v).strip() or None


def _date(v) -> str | None:
    s = _text(v)
    return s[:10] if s else None


def _units(df: pd.DataFrame, level: int) -> list[dict]:
    """Rows of one admin level table (XLSX sheet or parquet file; both use the adm<N>_* column names)."""
    pcode_col = f"adm{level}_pcode"
    if pcode_col not in df.columns:
        raise ValueError(f"column {pcode_col} is missing")
    out = []
    for r in df.to_dict("records"):
        pcode = _text(r.get(pcode_col))
        if not pcode:
            continue
        version = _text(r.get("version"))
        if not version:
            raise ValueError(f"{pcode} has no version")
        out.append({"level": level, "pcode": pcode[:100],
                    "name": (_text(r.get(f"adm{level}_name")) or "")[:400] or None,
                    "parent_pcode": _text(r.get(f"adm{level - 1}_pcode")),
                    "srcid": _text(r.get(f"adm{level}_srcid")),
                    "version": version,
                    "valid_on": _date(r.get("valid_from", r.get("valid_on"))), "valid_to": _date(r.get("valid_to"))})
    return out


def _snapshots(rows: list[dict]) -> dict[tuple, list[dict]]:
    """Group rows by version. The format belongs to the whole version: it is ISO3 when it has dotted P-codes, also for
    its disputed areas, which carry a bare code (XAB). Units of one version can carry different dates; the snapshot
    gets the newest valid_on / valid_to, so all its rows share one key."""
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(r["version"], []).append(r)
    out = {}
    for version, items in groups.items():
        fmt = "ISO3" if any(ISO3_PCODE.match(r["pcode"]) for r in items) else "LEGACY"
        valid_on = max((r["valid_on"] for r in items if r["valid_on"]), default=None)
        valid_to = max((r["valid_to"] for r in items if r["valid_to"]), default=None)
        unique = {(r["level"], r["pcode"]): {**r, "pcode_format": fmt, "valid_on": valid_on, "valid_to": valid_to}
                  for r in items}
        out[(fmt, version, valid_on)] = list(unique.values())
    return out


def fetch_latest(iso3: str) -> list[dict]:
    """All admin levels (1+) of the current HDX XLSX of one country."""
    low = iso3.lower()
    package = json.loads(_http_get(HDX_PACKAGE_URL.format(iso3=low)))["result"]
    url = next((r["url"] for r in package["resources"] if str(r.get("format", "")).upper() == "XLSX"), None)
    if not url:
        raise ValueError(f"HDX dataset cod-ab-{low} has no XLSX")
    sheets = pd.read_excel(io.BytesIO(_http_get(url)), sheet_name=None, dtype=str, keep_default_na=False,
                           na_values=[""])
    rows = []
    for sheet, df in sheets.items():
        match = re.fullmatch(rf"{low}_admin([1-9])", sheet.lower())
        if match:
            rows += _units(df, int(match[1]))
    if not rows:
        raise ValueError(f"HDX XLSX of {iso3} has no admin units")
    return rows


def fetch_history(iso3: str) -> list[dict]:
    """All numbered versions (vNN) of one country on source.coop; empty when the country is not there."""
    import duckdb

    low = iso3.lower()
    pattern = re.compile(rf"^cod-ab/matched/{low}/v\d+/{low}_admin([1-9])/{low}_admin\1\.parquet$")
    keys = [(key, int(m[1])) for key in _sourcecoop_keys(f"cod-ab/matched/{low}/") if (m := pattern.match(key))]
    rows = []
    connection = duckdb.connect()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "level.parquet"
            for key, level in sorted(keys):
                path.write_bytes(_http_get(f"{SOURCECOOP_BUCKET_URL}/{key}"))
                source = f"read_parquet('{path.as_posix()}')"
                columns = [c[0] for c in connection.sql(f"DESCRIBE SELECT * FROM {source}").fetchall()]
                wanted = [c for c in (f"adm{level}_pcode", f"adm{level}_name", f"adm{level - 1}_pcode", "version",
                                      "valid_on", "valid_to") if c in columns]
                rows += _units(connection.sql(f"SELECT {', '.join(wanted)} FROM {source}").df(), level)
    finally:
        connection.close()
    return rows


# ---------------------------------------------------------------- country name and fund

def pick_fund_ids() -> dict[str, int]:
    """iso3 -> one pooled fund id, the one OneGMS locations use:
    1. a non-CERF fund with current OneGMS location lines (most lines wins)
    2. else the non-CERF fund with the lowest id
    3. else the CERF fund."""
    lines = dict(db.session.execute(
        select(OnegmsLocation.pooled_fund_id, func.count()).where(OnegmsLocation.valid_to_run_id.is_(None))
        .group_by(OnegmsLocation.pooled_fund_id)).all())
    funds: dict[str, list] = {}
    for iso3, pf_id, agent in db.session.execute(select(
            CountryCrosswalk.cod_country_iso3, CountryCrosswalk.onegms_pf_id, CountryCrosswalk.onegms_a_agent)
            .where(CountryCrosswalk.cod_country_iso3.is_not(None))).all():
        funds.setdefault(iso3, []).append((pf_id, (agent or "").strip().upper() == "CERF"))
    return {iso3: min(items, key=lambda f: (f[1], -lines.get(f[0], 0), f[0]))[0] for iso3, items in funds.items()}


def _cod_countries() -> dict[str, str]:
    """iso3 -> name of every country in the HDX COD metadata."""
    df = _read_csv(COD_METADATA_URL)
    return {str(i).upper(): n for i, n in zip(df["country_iso3"], df["country_name"]) if _text(i)}


# ---------------------------------------------------------------- write

def _same_snapshot(iso3: str, key: tuple):
    fmt, version, valid_on = key
    return (M.iso3 == iso3, M.pcode_format == fmt, M.version == version, M.valid_on == valid_on)


def _add(iso3: str, rows: list[dict], country_name, pf_fund_id, source: str, latest: bool) -> int:
    now = utcnow()
    _insert(M, [{**r, "iso3": iso3, "country_name": country_name, "pf_fund_id": pf_fund_id, "source": source,
                 "is_latest_version": latest, "created_at": now, "created_by": ACTOR, "updated_at": now,
                 "updated_by": ACTOR} for r in rows])
    return len(rows)


def load_country(iso3: str, latest: list[dict], history: list[dict], country_name, pf_fund_id) -> dict:
    """Write one country's downloaded rows. Does not commit."""
    current = _snapshots(latest)
    old = _snapshots(history)

    # history: a version without valid_to ends where the next version starts
    ordered = sorted(old, key=lambda k: int(re.sub(r"\D", "", k[1]) or 0))
    for key, following in zip(ordered, ordered[1:]):
        for r in old[key]:
            r["valid_to"] = r["valid_to"] or following[2]

    n_history = 0
    for key, rows in old.items():
        if key in current:       # HDX wins when both publish the same snapshot
            continue
        # by version, not by date: a corrected valid_on on source.coop replaces the old rows
        db.session.execute(delete(M).where(M.iso3 == iso3, M.source == "SOURCECOOP", M.version == key[1]))
        db.session.execute(delete(M).where(*_same_snapshot(iso3, key)))
        n_history += _add(iso3, rows, country_name, pf_fund_id, "SOURCECOOP", False)

    # the snapshot that stops being the latest ends where the new one starts
    new_valid_on = max((k[2] for k in current if k[2]), default=None)
    previous = db.session.execute(select(M.pcode_format, M.version, M.valid_on).where(
        M.iso3 == iso3, M.is_latest_version == True).distinct()).all()
    for key in map(tuple, previous):
        if key not in current and new_valid_on and (key[2] is None or key[2] < new_valid_on):
            db.session.execute(update(M).where(*_same_snapshot(iso3, key), M.valid_to.is_(None))
                               .values(valid_to=new_valid_on))
    db.session.execute(update(M).where(M.iso3 == iso3, M.is_latest_version == True)
                       .values(is_latest_version=False))

    n_latest = 0
    for key, rows in current.items():
        db.session.execute(delete(M).where(*_same_snapshot(iso3, key)))
        n_latest += _add(iso3, rows, country_name, pf_fund_id, "HDX", True)

    # name and fund can change independently of the boundaries: keep every version of the country in step
    db.session.execute(update(M).where(M.iso3 == iso3).values(country_name=country_name, pf_fund_id=pf_fund_id))
    return {"latest_rows": n_latest, "history_rows": n_history}


def sync_pcode_master(iso3s: list[str] | None = None, history: bool = True, progress=None) -> dict:
    """Load the given countries (default: every COD country), one transaction each. A country that fails is
    rolled back and reported; the others still load."""
    cod = _cod_countries()
    names = {**cod, **country_names()}
    funds = pick_fund_ids()
    todo = [i.strip().upper() for i in iso3s] if iso3s else sorted(cod)

    totals = {"countries": 0, "latest_rows": 0, "history_rows": 0, "failed": {}}
    for iso3 in todo:
        try:
            if not re.fullmatch(r"[A-Z]{3}", iso3):
                raise ValueError("ISO3 must contain exactly three letters")
            latest = fetch_latest(iso3)
            old = fetch_history(iso3) if history else []
            result = load_country(iso3, latest, old, names.get(iso3), funds.get(iso3))
            db.session.commit()
        except Exception as e:  # noqa: BLE001
            db.session.rollback()
            totals["failed"][iso3] = str(e)
            if progress:
                progress(f"{iso3}: failed - {e}")
            continue
        totals["countries"] += 1
        totals["latest_rows"] += result["latest_rows"]
        totals["history_rows"] += result["history_rows"]
        if progress:
            progress(f"{iso3}: {result['latest_rows']} latest, {result['history_rows']} history")
    return totals
