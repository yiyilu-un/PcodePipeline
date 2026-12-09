"""
Check the Latitude / Longitude columns of "PAK Locations 2026.xlsx" against pak_admin_boundaries.gdb.zip.

For every row the point (lon, lat) is tested against the boundary polygon of the SAME admin unit:
  Excel level 0 -> pak_admin0 (name match, single country)
  Excel level 1 -> pak_admin1   code = "PK" + adm1_srcid
  Excel level 2 -> pak_admin4 dissolved by "PK" + adm4_srcid[:-2]  (districts have no layer of their own that carries the code)
  Excel level 3 -> pak_admin4   code = "PK" + adm4_srcid

Status per row:
  OK                   point lies inside its own polygon
  NEAR_BOUNDARY        outside, but within --tol-km of the polygon (coordinate rounding / boundary generalisation)
  OUTSIDE_OWN_POLYGON  farther than --tol-km; reports distance, the unit the point really falls in, and whether swapping lat/lon fixes it
  COORD_OK_CODE_DIFFERS point falls in a unit with the SAME NAME as the row, but the GDB gives that unit a different code
                       (coordinate is fine; the Excel code and GDB srcid disagree -> check the code instead)
  CODE_NOT_IN_GDB      code has no polygon in the GDB; reports the unit the point falls in at that level instead
  MISSING_COORD / INVALID_COORD

Outputs (in ../output): pak_locations_check.xlsx (all rows + Issues sheet + Summary) and pak_locations_check.csv

Usage: python check_pak_locations.py [--tol-km 2]
"""
import argparse
import re
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio
from shapely.geometry import Point

ROOT = Path(__file__).resolve().parent.parent
XLSX = ROOT / "data" / "PAK Locations 2026.xlsx"
GDB = ROOT / "data" / "pak_admin_boundaries.gdb.zip"
OUT = ROOT / "output"
METRIC = "EPSG:32642"  # UTM 42N: good enough for km distances across Pakistan


def load_excel():
    raw = pd.read_excel(XLSX, header=None, dtype=str)
    hdr = raw.index[raw[0].str.strip().eq("Administrative level names")][0]
    df = raw.iloc[hdr + 1:, :6].copy()
    df.columns = ["name", "code", "level", "lat", "lon", "parent"]
    df = df.dropna(how="all").reset_index(drop=True)
    df["excel_row"] = df.index + hdr + 2  # 1-based Excel row number
    df["level"] = pd.to_numeric(df["level"], errors="coerce").astype("Int64")
    df["lat_num"] = pd.to_numeric(df["lat"], errors="coerce")
    df["lon_num"] = pd.to_numeric(df["lon"], errors="coerce")
    df["code"] = df["code"].str.strip()
    return df


def load_reference():
    """code -> polygon (EPSG:4326 GeoDataFrame per Excel level, indexed by code)."""
    rd = lambda i: pyogrio.read_dataframe(GDB, layer=f"pak_admin{i}")
    a0, a1, a4 = rd(0), rd(1), rd(4)
    ref = {}
    a0 = a0.assign(code=a0["adm0_name"].str.upper(), nm=a0["adm0_name"])
    ref[0] = a0[["code", "nm", "geometry"]]
    a1 = a1.assign(code="PK" + a1["adm1_srcid"].astype(str), nm=a1["adm1_name"])
    ref[1] = a1[["code", "nm", "geometry"]]
    s = a4["adm4_srcid"].astype(str)
    a3 = a4.assign(code="PK" + s, nm=a4["adm4_name"])
    ref[3] = a3[["code", "nm", "geometry"]]
    a2 = a4.assign(code="PK" + s.str[:-2], nm=a4["adm3_name"])
    d = a2.dissolve(by="code", aggfunc={"nm": "first"}).reset_index()
    ref[2] = d[["code", "nm", "geometry"]]
    return ref


def main(tol_km):
    df = load_excel()
    ref = load_reference()
    res = []
    for lvl, grp in df.groupby("level"):
        r = ref.get(int(lvl))
        gm = r.to_crs(METRIC)
        poly_by_code = dict(zip(gm["code"], gm.geometry))
        name_by_code = dict(zip(r["code"], r["nm"]))
        pts = gpd.GeoSeries([Point(x, y) for x, y in zip(grp["lon_num"], grp["lat_num"])],
                            index=grp.index, crs="EPSG:4326")
        ptm = pts.to_crs(METRIC)
        for i, row in grp.iterrows():
            out = {"idx": i, "status": "", "dist_km": None, "gdb_name": None,
                   "actual_code": None, "actual_name": None, "swap_fixes": None}
            lat, lon = row["lat_num"], row["lon_num"]
            key = "PAK" if lvl == 0 else row["code"]
            if pd.isna(lat) or pd.isna(lon):
                out["status"] = "MISSING_COORD"
            elif not (-90 <= lat <= 90 and -180 <= lon <= 180):
                out["status"] = "INVALID_COORD"
            else:
                p = ptm[i]
                # unit the point really falls in at this level
                hit = gm[gm.geometry.intersects(p)]
                if len(hit):
                    out["actual_code"] = hit["code"].iloc[0]
                    out["actual_name"] = name_by_code.get(out["actual_code"])
                if lvl == 0:
                    key = hit["code"].iloc[0] if len(hit) else gm["code"].iloc[0]
                if key not in poly_by_code:
                    out["status"] = "CODE_NOT_IN_GDB"
                else:
                    poly = poly_by_code[key]
                    out["gdb_name"] = name_by_code[key]
                    d = poly.distance(p) / 1000
                    out["dist_km"] = round(d, 3)
                    if d == 0:
                        out["status"] = "OK"
                    elif d <= tol_km:
                        out["status"] = "NEAR_BOUNDARY"
                    else:
                        out["status"] = "OUTSIDE_OWN_POLYGON"
                        sw = gpd.GeoSeries([Point(lat, lon)], crs="EPSG:4326").to_crs(METRIC).iloc[0]
                        out["swap_fixes"] = bool(poly.distance(sw) / 1000 <= tol_km)
            res.append(out)
    r = pd.DataFrame(res).set_index("idx")
    norm = lambda x: re.sub(r"[^a-z0-9]", "", str(x).lower())
    nm = df["name"].map(norm)
    same = r["actual_name"].map(norm).eq(nm.reindex(r.index)) & r["actual_code"].notna() & (r["actual_code"] != df["code"].reindex(r.index))
    r.loc[same & r["status"].isin(["OUTSIDE_OWN_POLYGON", "CODE_NOT_IN_GDB"]), "status"] = "COORD_OK_CODE_DIFFERS"
    out = df.join(r).drop(columns=["lat_num", "lon_num"]).sort_values("excel_row")
    out = out.rename(columns={"lat": "Administrative level Latitude", "lon": "Administrative level Longitude",
                              "level": "Administrative level"})
    cols = ["excel_row", "name", "code", "Administrative level", "Administrative level Latitude",
            "Administrative level Longitude", "status", "dist_km", "gdb_name", "actual_code",
            "actual_name", "swap_fixes", "parent"]
    out = out[cols]

    summary = (out.groupby(["Administrative level", "status"]).size().unstack(fill_value=0))
    issues = out[~out["status"].isin(["OK"])].sort_values(["status", "dist_km"], ascending=[True, False])

    OUT.mkdir(exist_ok=True)
    out.to_csv(OUT / "pak_locations_check.csv", index=False, encoding="utf-8-sig")
    with pd.ExcelWriter(OUT / "pak_locations_check.xlsx") as w:
        summary.to_excel(w, sheet_name="Summary")
        issues.to_excel(w, sheet_name="Issues", index=False)
        out.to_excel(w, sheet_name="All rows", index=False)
    print(summary.to_string())
    print(f"\n{len(out)} rows; {len(issues)} not OK (tol {tol_km} km)")
    print(issues[~issues.status.isin(["NEAR_BOUNDARY", "COORD_OK_CODE_DIFFERS"])].head(40).to_string(index=False))
    print("\nwrote", OUT / "pak_locations_check.xlsx")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tol-km", type=float, default=2.0)
    main(ap.parse_args().tol_km)
