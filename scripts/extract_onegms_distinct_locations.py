"""Distinct OneGMS locations per pooled fund and LocationMappedCode (template).

The CBPF extract has one row per project x location, so the same location repeats thousands of times.
This script keeps one row per distinct (fund, template, admin level, location):

    PooledFundId, PooledFundName, ISO3, LocationMappedCode,
    LocationName, LocationLongitude, LocationLatitude, LocationPCode, adminLevel, OneGMS_PCode_Upgraded,
    ParentPCode, ParentName (raw Location<level-1>PCode/Name; the most frequent when a location appears under several
    parents), OneGMS_ParentPCode_Upgraded

EVERY filled level of a row is listed, not only the finest one. Row "Afghanistan > Hirat > Gulran" gives
    Hirat   62.203056  34.341944  30     adminLevel 1   (Location1Name/Longitude/Latitude/PCode)
    Gulran  61.7787    34.9408    3008   adminLevel 2   (Location2...)
A level is listed when its name or P-code is filled. Within a fund + template + level a name may appear once per
P-code/coordinates; the same name at another level (Hirat province / Hirat district) is a separate record.
ISO3 comes from CHFProjectCode.

In run_pipeline.py this table is the baseline that is mapped to the latest COD (map_onegms_pcodes_to_latest.map_distinct,
mapping columns appended); onegms_cod_mapped.csv then looks every OneGMS row up in it on KEY, using the row's finest
level (OneGMS_AdminLevel, OneGMS_PCode, OneGMS_locationName and that level's coordinates; see keyed()).

Input: the CBPF API (credentials in scripts/.env, keys `username` and `passward`, or env CBPF_USERNAME /
CBPF_PASSWORD), or a CSV already downloaded (--csv).

Usage (from the project root):
    python scripts/extract_onegms_distinct_locations.py                       # download via API
    python scripts/extract_onegms_distinct_locations.py --csv GlobalGenericDataExtractSecure_LOCATIONS_OneGMS.csv
    python scripts/extract_onegms_distinct_locations.py --sp LOCATIONS_OneGMS --fund-type 1

Output: output/onegms_distinct_locations_<ts>.csv
"""
from __future__ import annotations

import argparse
import base64
import io
import os
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

import sys

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_onegms_cod_candidate_mapping as vt  # noqa: E402  (add_level_columns, iso3_from_code)

BASE_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = BASE_DIR / "output"
ENV_FILE = Path(__file__).resolve().parent / ".env"
API_URL = "https://cbpfapi.unocha.org/vo3/odata/GlobalGenericDataExtractSecure"
MAX_LEVEL = 6
OUT_COLUMNS = ["PooledFundId", "PooledFundName", "ISO3", "LocationMappedCode", "LocationName",
               "LocationLongitude", "LocationLatitude", "LocationPCode", "adminLevel", "OneGMS_PCode_Upgraded",
               "ParentPCode", "ParentName", "OneGMS_ParentPCode_Upgraded"]
# the columns keyed() builds per OneGMS row (without the parent columns, which only the distinct table has)
ROW_COLUMNS = OUT_COLUMNS[:OUT_COLUMNS.index("ParentPCode")]
# one distinct location = these columns; also the key to look the mapped result up for every OneGMS row
KEY = ["PooledFundId", "LocationMappedCode", "LocationName", "LocationLongitude", "LocationLatitude",
       "LocationPCode", "adminLevel"]


def credentials() -> tuple[str, str]:
    kv: dict[str, str] = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                kv[k.strip().lower()] = v.strip().strip('"').strip("'")
    user = kv.get("username") or os.environ.get("CBPF_USERNAME")
    pwd = kv.get("passward") or kv.get("password") or os.environ.get("CBPF_PASSWORD")
    if not user or not pwd:
        raise SystemExit(f"No CBPF credentials: set username/passward in {ENV_FILE} or CBPF_USERNAME/CBPF_PASSWORD.")
    return user, pwd


def fetch(sp: str, fund_type: str) -> bytes:
    q = {"SPCode": sp, "PoolfundCodeAbbrv": "", "AllocationYear": "", "FundTypeId": fund_type, "$format": "csv"}
    url = f"{API_URL}?{urllib.parse.urlencode(q, safe='$')}"
    user, pwd = credentials()
    token = base64.b64encode(f"{user}:{pwd}".encode()).decode()
    req = urllib.request.Request(url, headers={"Authorization": f"Basic {token}"})
    print(f"Downloading {url}")
    with urllib.request.urlopen(req, timeout=600) as r:
        return r.read()


def keyed(levels: pd.DataFrame) -> pd.DataFrame:
    """For every row of onegms_locations_levels (vt.add_level_columns): the distinct-table columns of that row, same
    index. LocationName/PCode/adminLevel = OneGMS_locationName/OneGMS_PCode/OneGMS_AdminLevel; Longitude/Latitude are
    Location<adminLevel>Longitude/Latitude. Rows without a P-code get empty level, P-code, name and coordinates."""
    lv = levels["OneGMS_AdminLevel"].fillna("").astype(str).str.strip()
    out = pd.DataFrame({
        "PooledFundId": levels["PooledFundId"].fillna("").astype(str).str.strip(),
        "PooledFundName": levels["PooledFundName"].fillna("").astype(str).str.strip(),
        "ISO3": levels["CHFProjectCode"].map(vt.iso3_from_code),
        "LocationMappedCode": levels["LocationMappedCode"].fillna("").astype(str).str.strip(),
        "LocationName": levels["OneGMS_locationName"].fillna("").astype(str).str.strip(),
        "LocationLongitude": "", "LocationLatitude": "",
        "LocationPCode": levels["OneGMS_PCode"].fillna("").astype(str).str.strip(),
        "adminLevel": lv,
        "OneGMS_PCode_Upgraded": levels["OneGMS_PCode_Upgraded"].fillna("").astype(str).str.strip(),
    }, index=levels.index)
    for i in range(1, MAX_LEVEL + 1):
        at = lv == str(i)
        for f in ("Longitude", "Latitude"):
            out.loc[at, f"Location{f}"] = levels.loc[at, f"Location{i}{f}"].fillna("").astype(str).str.strip()
    return out[ROW_COLUMNS]


def all_levels(df: pd.DataFrame) -> pd.DataFrame:
    """Every filled admin level of every row as its own record: a row with Location1 (Hirat) and Location2 (Gulran)
    gives one record with adminLevel 1 (Location1Name/Longitude/Latitude/PCode) and one with adminLevel 2. A level is
    used when its name or its P-code is filled. OneGMS_PCode_Upgraded is computed on these records
    (vt.upgrade_pcodes: country prefix, a child built from its parent's code)."""
    s = lambda c: df[c].fillna("").astype(str).str.strip()
    base = {"PooledFundId": s("PooledFundId"), "PooledFundName": s("PooledFundName"),
            "ISO3": df["CHFProjectCode"].map(vt.iso3_from_code), "LocationMappedCode": s("LocationMappedCode")}
    parts = []
    for i in range(1, MAX_LEVEL + 1):
        part = pd.DataFrame({**base,
                             "LocationName": s(f"Location{i}Name"),
                             "LocationLongitude": s(f"Location{i}Longitude"),
                             "LocationLatitude": s(f"Location{i}Latitude"),
                             "LocationPCode": s(f"Location{i}PCode"),
                             "adminLevel": str(i),
                             "ParentPCode": s(f"Location{i - 1}PCode") if i > 1 else "",
                             "ParentName": s(f"Location{i - 1}Name") if i > 1 else "",
                             "_chain": vt.ancestor_chain(df, pd.Series(str(i), index=df.index))}, index=df.index)
        part = part[(part["LocationName"] != "") | (part["LocationPCode"] != "")]
        # count repeats early (the raw extract has ~60k rows per level): the count picks the parent below
        parts.append(part.groupby(list(part.columns), sort=False).size().reset_index(name="_n"))
    out = pd.concat(parts, ignore_index=True)
    out = out.groupby([c for c in out.columns if c != "_n"], sort=False)["_n"].sum().reset_index()
    out["OneGMS_PCode_Upgraded"] = vt.upgrade_pcodes(out["PooledFundName"], out["adminLevel"], out["LocationPCode"],
                                                     out["_chain"])
    # the parent's upgraded P-code = what the parent got as a location of its own (one value per fund, level, code)
    up = dict(zip(zip(out["PooledFundName"], out["adminLevel"], out["LocationPCode"]), out["OneGMS_PCode_Upgraded"]))
    parent_level = (pd.to_numeric(out["adminLevel"], errors="coerce").fillna(0).astype(int) - 1).astype(str)
    out["OneGMS_ParentPCode_Upgraded"] = [up.get((f, l, p), p) if p else ""
                                          for f, l, p in zip(out["PooledFundName"], parent_level, out["ParentPCode"])]
    # one parent per location: the one most OneGMS rows give (a filled parent before an empty one)
    out["_filled"] = (out["ParentPCode"] != "") | (out["ParentName"] != "")
    out = out.sort_values(["_filled", "_n"], ascending=False, kind="stable")
    n_conflicts = int(out.drop_duplicates(KEY + ["ParentPCode", "ParentName"]).duplicated(KEY).sum())
    if n_conflicts:
        print(f"  {n_conflicts} locations appear under more than one parent; the most frequent parent is kept")
    return out.drop_duplicates(KEY)[OUT_COLUMNS]


def distinct_locations(df: pd.DataFrame) -> pd.DataFrame:
    """df = the raw extract or onegms_locations_levels. One record per distinct (fund, template, admin level, location),
    for EVERY filled level of a row, not only the finest one (see all_levels)."""
    out = all_levels(df).drop_duplicates()
    if out.duplicated(KEY).any():
        raise SystemExit("distinct table is not unique on " + ", ".join(KEY))
    out["_f"] = pd.to_numeric(out["PooledFundId"], errors="coerce")
    out["_t"] = pd.to_numeric(out["LocationMappedCode"], errors="coerce")
    out["_l"] = pd.to_numeric(out["adminLevel"], errors="coerce")
    out = out.sort_values(["_f", "_t", "_l", "LocationPCode", "LocationName"]).drop(columns=["_f", "_t", "_l"])
    return out.reset_index(drop=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", help="use this downloaded extract instead of calling the API")
    ap.add_argument("--sp", default="LOCATIONS_OneGMS_v2", help="API SPCode (default LOCATIONS_OneGMS_v2)")
    ap.add_argument("--fund-type", default="1", help="API FundTypeId (default 1)")
    ap.add_argument("--out", help="output CSV (default output/onegms_distinct_locations_<ts>.csv)")
    args = ap.parse_args()

    raw = Path(args.csv).read_bytes() if args.csv else fetch(args.sp, args.fund_type)
    df = pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False, encoding="utf-8-sig")
    print(f"Input rows: {len(df):,}")

    out = distinct_locations(df)
    dest = Path(args.out) if args.out else OUT_DIR / f"onegms_distinct_locations_{datetime.now():%Y%m%d_%H%M%S}.csv"
    dest.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(dest, index=False, encoding="utf-8-sig")

    print(f"Distinct rows: {len(out):,}  ->  {dest}")
    print(f"Funds: {out['PooledFundId'].nunique()}, fund x template: "
          f"{out[['PooledFundId', 'LocationMappedCode']].drop_duplicates().shape[0]}")
    print("Rows per adminLevel:", out["adminLevel"].replace("", "none").value_counts().sort_index().to_dict())


if __name__ == "__main__":
    main()
