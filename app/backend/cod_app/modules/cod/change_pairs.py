"""The COD change table, kept one version pair at a time (pcodeppl_cod_change_pairs + pcodeppl_cod_changes).

A pair = one country, admin level and two COD versions compared by topo-tools (build_cod_change_master_v2.py). Its
result depends only on the two parquet files (sha256), the thresholds and the topo-tools version: once stored it is
never computed again. run_pipeline.py step 3c
    1. stored_pair_keys()      -> the builder skips these pairs (--known-pairs; status "stored" in its run log)
    2. import_folder()         -> the pairs the builder computed are stored (committed at once: valid whatever the run)
    3. change_rows()           -> the run's whole change table, as the parquet the later steps read
and step 8 marks the pairs the run used (mark_used): the COD pages show each country's pairs of its latest run.

Rows and run log use the builder's column names (iso3 lowercase, old_code, new_name, ...).
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
from sqlalchemy import and_, case, delete, func, select, update

from ...extensions import db
from .models import CodChange, CodChangePair

P, C = CodChangePair, CodChange
DEFAULT_TAU_MATCH, DEFAULT_TAU_SAME = 0.8, 0.98
# builder column -> pcodeppl_cod_changes column
ROW_COLUMNS = {
    "iso3": "iso3", "adm_level": "adm_level", "old_version": "cod_old_version", "new_version": "cod_new_version",
    "comparison_type": "comparison_type", "old_valid_on": "cod_old_valid_on", "new_valid_on": "cod_new_valid_on",
    "old_code": "cod_old_pcode", "old_name": "cod_old_location_name", "new_code": "cod_new_pcode",
    "new_name": "cod_new_location_name", "relationship_class": "relationship_class", "match_method": "match_method",
    "a_in_b": "a_in_b", "b_in_a": "b_in_a", "similarity": "similarity",
}
LENGTHS = {"cod_old_pcode": 100, "cod_new_pcode": 100, "cod_old_location_name": 400, "cod_new_location_name": 400,
           "relationship_class": 20, "match_method": 50, "comparison_type": 20, "cod_old_version": 10,
           "cod_new_version": 10, "cod_old_valid_on": 10, "cod_new_valid_on": 10}
USED = ("ok", "ok_cached", "stored")   # run log statuses of the pairs whose rows a run uses


def _text(v) -> str | None:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    s = str(v).strip()
    return s or None


def _num(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(x) else x


def _key(iso3, level, old, new, sha_a, sha_b) -> tuple:
    return (str(iso3).upper(), int(level), str(old), str(new), _text(sha_a), _text(sha_b))


def stored_pair_keys(tau_match: float, tau_same: float, topo_tools_version: str,
                     iso3s: list[str] | None = None) -> list[list]:
    """[iso3, adm_level, old_version, new_version, old_sha256, new_sha256] of the stored pairs computed with these
    settings and with both file hashes known (the builder's --known-pairs file)."""
    stmt = select(P.iso3, P.adm_level, P.old_version, P.new_version, P.old_sha256, P.new_sha256).where(
        P.tau_match == tau_match, P.tau_same == tau_same, P.topo_tools_version == topo_tools_version,
        P.old_sha256.is_not(None), P.new_sha256.is_not(None))
    if iso3s:
        stmt = stmt.where(P.iso3.in_(sorted({i.upper() for i in iso3s})))
    return [[i.lower(), lv, a, b, sa, sb] for i, lv, a, b, sa, sb in db.session.execute(stmt)]


def _settings(rows: pd.DataFrame, info: dict) -> tuple[float, float, str]:
    """tau_match, tau_same, topo-tools version of a change table (columns of the rows, else run_info.json)."""
    def first(col):
        if col in rows and len(rows):
            return rows[col].dropna().iloc[0] if rows[col].notna().any() else None
        return None
    tm = _num(first("threshold_match")) or _num(info.get("tau_match")) or DEFAULT_TAU_MATCH
    ts = _num(first("threshold_same")) or _num(info.get("tau_same")) or DEFAULT_TAU_SAME
    tt = _text(first("topo_tools_version")) or _text(info.get("topo_tools_version")) or "unknown"
    return tm, ts, tt


def import_change_table(rows: pd.DataFrame, runlog: pd.DataFrame | None = None, info: dict | None = None) -> dict:
    """Store the pairs of a change table that are not stored yet. Returns the ids of every pair the table and its run
    log stand for (stored before or now), and how many pairs / rows were added. Does not commit."""
    info = info or {}
    rows = rows.copy()
    for c in ("old_sha256", "new_sha256", "comparison_type", "old_valid_on", "new_valid_on", "run_date"):
        if c not in rows:
            rows[c] = None
    tm, ts, tt = _settings(rows, info)

    def existing(isos) -> dict[tuple, int]:
        found = {}
        for iso, lv, a, b, sa, sb, pid in db.session.execute(select(
                P.iso3, P.adm_level, P.old_version, P.new_version, P.old_sha256, P.new_sha256, P.id).where(
                P.iso3.in_(sorted(isos)), P.tau_match == tm, P.tau_same == ts, P.topo_tools_version == tt)):
            found[_key(iso, lv, a, b, sa, sb)] = pid
        return found

    groups: dict[tuple, pd.DataFrame] = {}
    if len(rows):
        rows["_key"] = [_key(*k) for k in zip(rows["iso3"], rows["adm_level"], rows["old_version"],
                                                 rows["new_version"], rows["old_sha256"], rows["new_sha256"])]
        groups = {k: g for k, g in rows.groupby("_key", sort=False)}
    # computed pairs without a single row are only in the run log
    log_keys: list[tuple] = []
    log_meta: dict[tuple, dict] = {}
    if runlog is not None and len(runlog) and "old_sha256" in runlog:
        for r in runlog.to_dict("records"):
            if r.get("status") in USED and _text(r.get("adm_level")):
                k = _key(r["iso3"], int(float(r["adm_level"])), r["old_version"], r["new_version"],
                         r.get("old_sha256"), r.get("new_sha256"))
                log_keys.append(k)
                log_meta[k] = r
    isos = {k[0] for k in [*groups, *log_keys]}
    have = existing(isos) if isos else {}

    ids, added, rows_added = [], 0, 0
    for k in dict.fromkeys([*groups, *(k for k, r in log_meta.items() if r.get("status") != "stored")]):
        if k in have and k[4] and k[5]:
            ids.append(have[k])
            continue
        if k in have:   # file hashes unknown: the new result replaces the old one
            db.session.execute(delete(C).where(C.pair_id == have[k]))
            db.session.execute(delete(P).where(P.id == have[k]))
        g = groups.get(k)
        first = g.iloc[0].to_dict() if g is not None else log_meta[k]
        pair = P(iso3=k[0], adm_level=k[1], old_version=k[2], new_version=k[3], old_sha256=k[4], new_sha256=k[5],
                 comparison_type=_text(first.get("comparison_type")), old_valid_on=_text(first.get("old_valid_on")),
                 new_valid_on=_text(first.get("new_valid_on")), tau_match=tm, tau_same=ts, topo_tools_version=tt,
                 n_rows=0 if g is None else len(g), computed_on=_text(first.get("run_date")))
        db.session.add(pair)
        db.session.flush()
        ids.append(pair.id)
        added += 1
        if g is not None:
            payload = []
            for r in g.to_dict("records"):
                d = {"pair_id": pair.id}
                for src, dst in ROW_COLUMNS.items():
                    v = r.get(src)
                    if dst in ("a_in_b", "b_in_a", "similarity"):
                        d[dst] = _num(v)
                    elif dst == "adm_level":
                        d[dst] = k[1]
                    elif dst == "iso3":
                        d[dst] = k[0]
                    else:
                        v = _text(v)
                        d[dst] = v[:LENGTHS[dst]] if v else None
                payload.append(d)
            for i in range(0, len(payload), 2000):
                db.session.execute(C.__table__.insert(), payload[i:i + 2000])
            rows_added += len(payload)
    # pairs the builder skipped because they were stored
    for k, r in log_meta.items():
        if r.get("status") == "stored" and k in have:
            ids.append(have[k])
    return {"pair_ids": sorted(set(ids)), "pairs_added": added, "rows_added": rows_added,
            "tau_match": tm, "tau_same": ts, "topo_tools_version": tt}


def _read(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False, na_filter=False, encoding="utf-8-sig")


def import_folder(folder: Path) -> dict:
    """import_change_table() of a builder output folder (cod_change_master.csv, cod_change_runlog.csv,
    run_info.json)."""
    folder = Path(folder)
    master = folder / "cod_change_master.csv"
    rows = _read(master) if master.exists() and master.stat().st_size else pd.DataFrame()
    runlog = _read(folder / "cod_change_runlog.csv") if (folder / "cod_change_runlog.csv").exists() else None
    info = json.loads((folder / "run_info.json").read_text(encoding="utf-8")) if (folder / "run_info.json").exists() \
        else {}
    return import_change_table(rows, runlog, info)


def change_rows(pair_ids: list[int]) -> pd.DataFrame:
    """The rows of these pairs, with the builder's column names (what the pipeline's later steps read)."""
    cols = [getattr(C, dst).label(src) for src, dst in ROW_COLUMNS.items()]
    parts = []
    ids = sorted(set(pair_ids))
    for i in range(0, len(ids), 1000):
        parts += db.session.execute(select(*cols).where(C.pair_id.in_(ids[i:i + 1000])).order_by(C.id)).all()
    df = pd.DataFrame(parts, columns=list(ROW_COLUMNS))
    df["iso3"] = df["iso3"].str.lower()
    return df


def mark_used(pair_ids: list[int], run_id: str) -> None:
    """The run used these pairs (first / last run that did)."""
    ids = sorted(set(pair_ids))
    for i in range(0, len(ids), 1000):
        chunk = ids[i:i + 1000]
        db.session.execute(update(P).where(P.id.in_(chunk)).values(
            first_used_run_id=case((P.first_used_run_id.is_(None) | (P.first_used_run_id > run_id), run_id),
                                   else_=P.first_used_run_id),
            last_used_run_id=case((P.last_used_run_id.is_(None) | (P.last_used_run_id < run_id), run_id),
                                  else_=P.last_used_run_id)))


def current_pairs():
    """Condition on CodChangePair: the pairs of each country's latest run that used any."""
    latest = select(P.iso3, func.max(P.last_used_run_id).label("run")).group_by(P.iso3).subquery()
    return P.id.in_(select(P.id).join(latest, and_(latest.c.iso3 == P.iso3, latest.c.run == P.last_used_run_id)))
