"""
COD-AB version table (valid_on / valid_to / admin levels) built from two HDX files.

Sources (downloaded on every run, nothing is cached)
    LATEST version   global_pcodes.csv
        One version per country (the current one): Version, Valid from date, Admin Level of every P-code row.
        valid_on = "Valid from date"; valid_to is empty (still valid).
    HISTORIC versions   global_admin_boundaries_metadata_historic.csv
        One row per older version: date_valid_on, date_valid_to, admin_N_count.

Rule for an empty valid_to
    The version ends when the next version of the same country starts (= next valid_on).
    Only the newest version keeps an empty valid_to. `valid_to_filled` says which rows were filled.

Output (output/, one new file per run)
    cod_versions_hdx_<ts>.csv           one row per country x version

Columns
    iso3, country_name, version, status (HISTORIC | LATEST), admin_levels (e.g. 1,2,3),
    admin_level_max, valid_on, valid_to_source (as published), valid_to, valid_to_filled (Y/N),
    feature_counts (admin1=34;admin2=401), issue (empty when the row is clean)

Usage
    python scripts/build_cod_versions_hdx.py
"""
from __future__ import annotations

import gzip
import io
import shutil
import re
import urllib.request
from datetime import datetime
from pathlib import Path

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = BASE_DIR / "output"

LATEST_URL = ("https://data.humdata.org/dataset/cb963915-d7d1-4ffa-90dc-31277e24406f/resource/"
              "71a63c2f-ba2f-4fef-8bf9-e4259dc41610/download/global_pcodes.csv")
HISTORIC_URL = ("https://data.humdata.org/dataset/4aed4b8a-0b8c-4cd3-a1fb-8aee05667a96/resource/"
                "56f58a48-5efd-49b0-83db-175a758c1cf8/download/global_admin_boundaries_metadata_historic.csv")

LATEST_FILE = "global_pcodes.csv.gz"
HISTORIC_FILE = "global_admin_boundaries_metadata_historic.csv"
LATEST_COLUMNS = ["Location", "Admin Level", "P-Code", "Name", "Valid from date", "Version"]

COLUMNS = ["iso3", "country_name", "version", "status", "admin_levels", "admin_level_max",
           "valid_on", "valid_to_source", "valid_to", "valid_to_filled", "feature_counts", "issue"]


def download_csv(url: str, save_to: Path | None = None) -> pd.DataFrame:
    """Download a CSV; with save_to, keep the downloaded bytes unchanged (gzip-compressed when it ends in .gz)."""
    req = urllib.request.Request(url, headers={"User-Agent": "cod-versions-script"})
    with urllib.request.urlopen(req, timeout=300) as r:
        raw = r.read()
    if save_to is not None:
        save_to.parent.mkdir(parents=True, exist_ok=True)
        save_to.write_bytes(gzip.compress(raw) if save_to.suffix == ".gz" else raw)
    return pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False, encoding="utf-8-sig")


def parse_date(s: str):
    """ISO date (first 10 chars) -> date, or None when empty/unparseable."""
    s = (s or "").strip()
    if not s:
        return None
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def vnum(v: str) -> int:
    digits = "".join(c for c in v if c.isdigit())
    return int(digits) if digits else -1


def latest_rows(p: pd.DataFrame) -> list[dict]:
    rows = []
    for (iso, ver, valid_from), g in p.groupby(["Location", "Version", "Valid from date"], sort=True):
        lv = sorted({int(x) for x in g["Admin Level"] if x.strip().isdigit()})
        counts = g[g["Admin Level"].str.strip().isin([str(x) for x in lv])].groupby("Admin Level").size()
        rows.append({
            "iso3": iso, "country_name": "", "version": ver, "status": "LATEST",
            "admin_levels": ",".join(map(str, lv)), "admin_level_max": max(lv) if lv else "",
            "valid_on": parse_date(valid_from), "valid_to_source": None,
            "feature_counts": ";".join(f"admin{x}={counts.get(str(x), 0)}" for x in lv),
            "_valid_on_raw": valid_from, "_valid_to_raw": "",
        })
    return rows


def historic_rows(h: pd.DataFrame) -> list[dict]:
    rows = []
    for r in h.to_dict("records"):
        lv = [n for n in range(1, 6) if r.get(f"admin_{n}_count", "").strip()]
        rows.append({
            "iso3": r["country_iso3"], "country_name": r["country_name"], "version": r["version"],
            "status": "HISTORIC",
            "admin_levels": ",".join(map(str, lv)),
            "admin_level_max": max(lv) if lv else "",
            "valid_on": parse_date(r["date_valid_on"]), "valid_to_source": parse_date(r["date_valid_to"]),
            "feature_counts": ";".join(f"admin{n}={r[f'admin_{n}_count']}" for n in lv),
            "_valid_on_raw": r["date_valid_on"], "_valid_to_raw": r["date_valid_to"],
        })
    return rows


def fill_valid_to(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    # Latest rows have no country name; take it from the historic file when the country is there.
    names = df[df["country_name"] != ""].drop_duplicates("iso3").set_index("iso3")["country_name"]
    df["country_name"] = df.apply(lambda r: r["country_name"] or names.get(r["iso3"], ""), axis=1)
    df["_vn"] = df["version"].map(vnum)
    df = df.sort_values(["iso3", "_vn"]).reset_index(drop=True)

    out = []
    for iso, g in df.groupby("iso3", sort=True):
        recs = g.to_dict("records")
        dup = {v for v in g["version"] if (g["version"] == v).sum() > 1}
        for i, r in enumerate(recs):
            issues = []
            von, vto_src = r["valid_on"], r["valid_to_source"]
            vto, filled = vto_src, "N"
            if von is None:
                issues.append(f"valid_on missing/unparseable ({r['_valid_on_raw']!r})")
            if r["_valid_to_raw"].strip() and vto_src is None:
                issues.append(f"valid_to unparseable ({r['_valid_to_raw']!r})")
            if r["version"] in dup:
                issues.append("version appears in both files")
            if vto is None and i + 1 < len(recs):
                nxt = recs[i + 1]["valid_on"]
                if nxt is None:
                    issues.append("valid_to empty and next version has no valid_on")
                elif von is not None and nxt <= von:
                    issues.append(f"next version valid_on {nxt} <= this valid_on")
                else:
                    vto, filled = nxt, "Y"
            if vto is not None and von is not None and vto <= von:
                issues.append("valid_to <= valid_on")
            out.append({**r, "valid_to": vto, "valid_to_filled": filled, "issue": "; ".join(issues)})
    res = pd.DataFrame(out)
    for c in ("valid_on", "valid_to_source", "valid_to"):
        res[c] = res[c].map(lambda d: d.isoformat() if d else "")
    return res[COLUMNS]


def check_latest(p: pd.DataFrame) -> None:
    """Stop with a clear message when HDX global_pcodes.csv is not in the format the pipeline reads (HDX changed it in
    December 2026: dotted P-codes AFG.001, the old ones in 'Legacy P-Code', Version '1')."""
    missing = [c for c in LATEST_COLUMNS if c not in p.columns]
    bad = [] if missing else sorted(set(p["Version"]) - {v for v in set(p["Version"]) if re.fullmatch(r"v\d+", v)})
    if missing or bad:
        what = f"missing columns {missing}" if missing else f"version names {bad[:5]} are not v01, v02, ..."
        raise SystemExit(f"HDX global_pcodes.csv has an unsupported format: {what}. "
                         "Rerun with --cod-from-run <run_id> to use the COD files of an earlier run.")


def build(raw_dir: Path | None = None, from_dir: Path | None = None) -> pd.DataFrame:
    """Download both HDX files and build the version table. With raw_dir, the downloads are kept there
    (global_pcodes.csv.gz, global_admin_boundaries_metadata_historic.csv).
    from_dir: do not download; copy the two files from this folder (an earlier run's raw/) into raw_dir."""
    def get(url: str, name: str) -> pd.DataFrame:
        save_to = raw_dir / name if raw_dir else None
        if from_dir is None:
            print(f"Downloading {name} ...")
            return download_csv(url, save_to)
        src = from_dir / name
        print(f"Reading {src} ...")
        if save_to is not None:
            save_to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, save_to)
        return pd.read_csv(src, dtype=str, keep_default_na=False, encoding="utf-8-sig")

    p = get(LATEST_URL, LATEST_FILE)
    check_latest(p)
    print(f"  {len(p)} P-code rows, {p['Location'].nunique()} countries")
    h = get(HISTORIC_URL, HISTORIC_FILE)
    print(f"  {len(h)} rows, {h['country_iso3'].nunique()} countries")
    return fill_valid_to(latest_rows(p) + historic_rows(h))


def report(table: pd.DataFrame) -> None:
    print(f"{len(table)} versions, {table['iso3'].nunique()} countries; "
          f"valid_to filled from the next version: {(table['valid_to_filled'] == 'Y').sum()}")
    bad = table[table["issue"] != ""]
    if len(bad):
        print(f"{len(bad)} rows with issues:")
        print(bad[["iso3", "version", "status", "valid_on", "valid_to", "issue"]].to_string(index=False))


def main() -> Path:
    """Download, build and save the table; returns the path of the new cod_versions_hdx_<ts>.csv."""
    table = build()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"cod_versions_hdx_{datetime.now():%Y%m%d_%H%M%S}.csv"
    table.to_csv(out, index=False, encoding="utf-8-sig")
    print(f"-> {out}")
    report(table)
    return out


if __name__ == "__main__":
    main()
