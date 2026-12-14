"""pcodeppl_cod_pcode_master: every COD unit of every version, one table.

Latest   HDX dataset cod-ab-<iso3>, the XLSX resource (new P-codes AFG.001, old ones in adm<N>_srcid).
History  source.coop hdx/cod-ab/matched/<iso3>/vNN/ (old P-codes, no srcid).

A snapshot is iso3 x pcode_format x version x valid_on. A new snapshot is added next to the older ones; the HDX snapshot
is the only one with is_latest_version. Loading a snapshot again only changes what differs (SCD2, orm/scd2.py): a unit
whose name, parent or srcid changed gets a new row and the old one is closed, a unit that is gone is closed.
Latitude / longitude stay empty (they are in the gdb.zip, not loaded).

A sync downloads as little as it can:
    - the HDX file of a country only when its last_modified / md5 differ from the last sync (--force: always)
    - the source.coop history only for a country that has none yet: those versions use the old P-codes and are not
      updated any more (--refresh-history: again)."""
from __future__ import annotations

import hashlib
import io
import json
import re
import tempfile
from pathlib import Path

import pandas as pd
from datetime import datetime

from sqlalchemy import and_, func, not_, or_, select, update

from ...extensions import db
from ...orm import scd2
from ...orm.base import utcnow
from ..locations.models import OnegmsLocation
from .country_crosswalk import COD_METADATA_URL, _read_csv, country_names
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


def fetch_latest(iso3: str, skip_if: str | None = None) -> tuple[list[dict] | None, str]:
    """(rows, marker): all admin levels (1+) of the current HDX XLSX of one country, and the file's marker
    (last_modified | md5). When the marker equals skip_if the file is not downloaded and rows is None."""
    low = iso3.lower()
    package = json.loads(_http_get(HDX_PACKAGE_URL.format(iso3=low)))["result"]
    resource = next((r for r in package["resources"] if str(r.get("format", "")).upper() == "XLSX"), None)
    if not resource or not resource.get("url"):
        raise ValueError(f"HDX dataset cod-ab-{low} has no XLSX")
    marker = f"{resource.get('last_modified') or ''}|{resource.get('hash') or ''}"[:80]
    if skip_if and marker.strip("|") and marker == skip_if:
        return None, marker
    sheets = pd.read_excel(io.BytesIO(_http_get(resource["url"])), sheet_name=None, dtype=str, keep_default_na=False,
                           na_values=[""])
    rows = []
    for sheet, df in sheets.items():
        match = re.fullmatch(rf"{low}_admin([1-9])", sheet.lower())
        if match:
            rows += _units(df, int(match[1]))
    if not rows:
        raise ValueError(f"HDX XLSX of {iso3} has no admin units")
    return rows, marker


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

def unit_hash(name, parent_pcode, srcid) -> str:
    """What is versioned. UTF-16 so that SQL Server can compute the same value (migration 0002)."""
    return hashlib.sha256("\x1f".join(v or "" for v in (name, parent_pcode, srcid)).encode("utf-16-le")).hexdigest()


def unit_key(iso3: str, row: dict) -> str:
    return "|".join((iso3, row["pcode_format"], row["version"], row["valid_on"] or "", str(row["level"]),
                     row["pcode"]))[:200]


def _same_snapshot(iso3: str, key: tuple):
    fmt, version, valid_on = key
    return and_(M.iso3 == iso3, M.pcode_format == fmt, M.version == version, M.valid_on == valid_on)


def _current_rows(iso3: str, *conditions):
    return and_(M.iso3 == iso3, M.valid_to_run_id.is_(None), *conditions)


def _rows(iso3: str, rows: list[dict], country_name, pf_fund_id, source: str, latest: bool, marker, now) -> list[dict]:
    return [{**{k: r[k] for k in ("level", "pcode", "name", "parent_pcode", "srcid", "pcode_format", "version",
                                  "valid_on", "valid_to")},
             "iso3": iso3, "country_name": country_name, "pf_fund_id": pf_fund_id, "source": source,
             "is_latest_version": latest, "source_modified": marker if source == "HDX" else None,
             "latitude": None, "longitude": None, "row_key": unit_key(iso3, r),
             "row_hash": unit_hash(r["name"], r["parent_pcode"], r["srcid"]),
             "created_at": now, "created_by": ACTOR, "updated_at": now, "updated_by": ACTOR} for r in rows]


def _set_in_place(iso3: str, key: tuple, valid_to, latest: bool, source: str, marker) -> None:
    """Fields that are not versioned, on the current rows of one snapshot; rows that already have them stay untouched."""
    marker = marker if source == "HDX" else None
    db.session.execute(update(M).where(
        _current_rows(iso3, _same_snapshot(iso3, key)),
        or_(func.coalesce(M.valid_to, "") != (valid_to or ""), M.is_latest_version != latest, M.source != source,
            func.coalesce(M.source_modified, "") != (marker or ""))
    ).values(valid_to=valid_to, is_latest_version=latest, source=source, source_modified=marker))


def load_country(iso3: str, latest: list[dict] | None, history: list[dict], country_name, pf_fund_id,
                 sync_id: str, marker: str | None = None) -> dict:
    """Write one country's downloaded rows. latest None = the HDX file did not change, history empty = not loaded.
    Does not commit."""
    current = _snapshots(latest or [])
    old = _snapshots(history)
    now = utcnow()

    # history: a version without valid_to ends where the next version starts
    ordered = sorted(old, key=lambda k: int(re.sub(r"\D", "", k[1]) or 0))
    for key, following in zip(ordered, ordered[1:]):
        for r in old[key]:
            r["valid_to"] = r["valid_to"] or following[2]

    incoming, scopes, history_keys = [], [], []
    for key, rows in old.items():
        if key in current:       # HDX wins when both publish the same snapshot
            continue
        # by version, not by date: a corrected valid_on on source.coop replaces the old rows
        scopes.append(and_(M.iso3 == iso3, M.source == "SOURCECOOP", M.version == key[1]))
        incoming += _rows(iso3, rows, country_name, pf_fund_id, "SOURCECOOP", False, None, now)
        history_keys.append(key)
    for key, rows in current.items():
        scopes.append(_same_snapshot(iso3, key))
        incoming += _rows(iso3, rows, country_name, pf_fund_id, "HDX", True, marker, now)

    added = changed = removed = 0
    if scopes:   # without a scope merge() would close every current row of the table
        added, changed, removed = scd2.merge(M, "row_key", incoming, sync_id, or_(*scopes))
        for key in history_keys:
            _set_in_place(iso3, key, old[key][0]["valid_to"], False, "SOURCECOOP", None)
        for key in current:
            _set_in_place(iso3, key, current[key][0]["valid_to"], True, "HDX", marker)

    if current:
        # the snapshot that stops being the latest ends where the new one starts
        new_valid_on = max((k[2] for k in current if k[2]), default=None)
        now_latest = or_(*[_same_snapshot(iso3, k) for k in current])
        previous = db.session.execute(select(M.pcode_format, M.version, M.valid_on).where(
            _current_rows(iso3, M.is_latest_version == True, not_(now_latest))).distinct()).all()  # noqa: E712
        for key in map(tuple, previous):
            if new_valid_on and (key[2] is None or key[2] < new_valid_on):
                db.session.execute(update(M).where(_current_rows(iso3, _same_snapshot(iso3, key), M.valid_to.is_(None)))
                                   .values(valid_to=new_valid_on))
        db.session.execute(update(M).where(_current_rows(iso3, M.is_latest_version == True, not_(now_latest)))  # noqa: E712
                           .values(is_latest_version=False))

    # name and fund can change independently of the boundaries: keep every current row of the country in step
    db.session.execute(update(M).where(
        _current_rows(iso3), or_(func.coalesce(M.country_name, "") != (country_name or ""),
                                 func.coalesce(M.pf_fund_id, -1) != (-1 if pf_fund_id is None else pf_fund_id)))
                       .values(country_name=country_name, pf_fund_id=pf_fund_id))
    return {"added": added, "changed": changed, "removed": removed}


def history_pcodes(iso3s: list[str]) -> pd.DataFrame:
    """The old-format versions of these countries, as the pipeline uses them (steps 4 to 6): source.coop, plus the
    admin levels it lacks from the last old-format HDX file (legacy_cod.py). iso3, version, level, pcode, names."""
    rows = []
    isos = sorted({i.upper() for i in iso3s})
    for i in range(0, len(isos), 500):
        rows += db.session.execute(select(M.iso3, M.version, M.level, M.pcode, func.coalesce(M.name, "")).where(
            M.iso3.in_(isos[i:i + 500]), M.source.in_(("SOURCECOOP", "HDX_LEGACY")),
            M.valid_to_run_id.is_(None))).all()
    df = pd.DataFrame(rows, columns=["iso3", "version", "level", "pcode", "names"])
    df["level"] = df["level"].astype(int)
    return df.sort_values(["iso3", "version", "level", "pcode"], ignore_index=True)


def _stored_marker(iso3: str) -> str | None:
    return db.session.execute(select(func.max(M.source_modified)).where(
        _current_rows(iso3, M.source == "HDX", M.is_latest_version == True))).scalar()  # noqa: E712


def _has_history(iso3: str) -> bool:
    return db.session.execute(select(M.id).where(_current_rows(iso3, M.source == "SOURCECOOP")).limit(1)
                              ).first() is not None


def sync_pcode_master(iso3s: list[str] | None = None, history: bool = True, progress=None,
                      refresh_history: bool = False, force: bool = False, sync_id: str | None = None) -> dict:
    """Load the given countries (default: every COD country), one transaction each. A country that fails is
    rolled back and reported; the others still load.
    history=False: never look at source.coop. A country that has history is not asked again unless refresh_history.
    force: download the HDX files even when they did not change since the last sync."""
    cod = _cod_countries()
    names = {**cod, **country_names()}
    funds = pick_fund_ids()
    todo = [i.strip().upper() for i in iso3s] if iso3s else sorted(cod)
    sync_id = sync_id or datetime.now().strftime("%Y%m%d_%H%M%S_sync")

    totals = {"sync_id": sync_id, "countries": 0, "added": 0, "changed": 0, "removed": 0,
              "hdx_unchanged": 0, "history_skipped": 0, "failed": {}}
    for iso3 in todo:
        try:
            if not re.fullmatch(r"[A-Z]{3}", iso3):
                raise ValueError("ISO3 must contain exactly three letters")
            rows, marker = fetch_latest(iso3, None if force else _stored_marker(iso3))
            skip_history = not history or (not refresh_history and _has_history(iso3))
            old = [] if skip_history else fetch_history(iso3)
            result = load_country(iso3, rows, old, names.get(iso3), funds.get(iso3), sync_id, marker)
            db.session.commit()
        except Exception as e:  # noqa: BLE001
            db.session.rollback()
            totals["failed"][iso3] = str(e)
            if progress:
                progress(f"{iso3}: failed - {e}")
            continue
        totals["countries"] += 1
        totals["hdx_unchanged"] += rows is None
        totals["history_skipped"] += skip_history
        for k in ("added", "changed", "removed"):
            totals[k] += result[k]
        if progress:
            notes = ", ".join(n for n, on in (("HDX unchanged", rows is None), ("history skipped", skip_history)) if on)
            progress(f"{iso3}: +{result['added']} ~{result['changed']} -{result['removed']}" + (f" ({notes})" if notes else ""))
    return totals
