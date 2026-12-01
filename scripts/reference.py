"""
Build the COD-AB reference table (global + country + historical lists) once, so that
split_merge_steps.py can read it locally instead of going to HDX every run.

Outputs (in ../output):
  reference_table.gpkg  one layer per admin level (admin1, admin2, ...): attributes + x,y + MultiPolygon (EPSG:4326)
  reference_table.csv   same attributes for all levels, no geometry

Usage: python reference.py
"""
import re, shutil, urllib.request
from pathlib import Path
import geopandas as gpd, pandas as pd, pyogrio

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data"
OUT = ROOT / "output"
GPKG = OUT / "reference_table.gpkg"
CSV = OUT / "reference_table.csv"

HDX = "https://data.humdata.org/dataset/"
SOURCES = [
    HDX + ("4aed4b8a-0b8c-4cd3-a1fb-8aee05667a96/resource/93b9d612-5ed8-4290-8837-bfb73146ea23/"
           "download/global_admin_boundaries_matched_historic.gdb.zip"),
    HDX + ("70f1cb54-a30c-43b2-a751-44e77d8f5ade/resource/733a9d4c-4e70-4f67-a5af-4138922cf43f/"
           "download/global_admin_boundaries_matched_latest.gdb.zip"),
]


def fetch(url):
    """Download the zip once into data/ and return a GDAL path to it."""
    dest = CACHE / url.rsplit("/", 1)[1]
    if not dest.exists():
        CACHE.mkdir(exist_ok=True)
        print("downloading", url)
        tmp = dest.with_suffix(".part")
        with urllib.request.urlopen(url) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f)
        tmp.replace(dest)
    return f"/vsizip/{dest.as_posix()}"


def read_level(src, level):
    layer = f"admin{level}"
    fields = set(pyogrio.read_info(src, layer=layer)["fields"])
    # same adm_origin filter as the original split_merge script
    where = f"adm_origin >= {level}" if "adm_origin" in fields else None
    g = pyogrio.read_dataframe(src, layer=layer, where=where)
    if level == 0:
        parent = None
    elif level == 1:
        parent = g["iso3"]
    else:
        parent = g[f"adm{level - 1}_pcode"]
    pt = g.geometry.representative_point()   # always inside the polygon, unlike centroid
    return gpd.GeoDataFrame(dict(
        iso3=g["iso3"], admin_level=level, pcode=g[f"adm{level}_pcode"], name=g[f"adm{level}_name"],
        parent_pcode=parent, valid_on=g["valid_on"], valid_to=g["valid_to"], version=g["version"],
        x=pt.x, y=pt.y), geometry=g.geometry, crs=g.crs)


def main():
    frames = {}
    for url in SOURCES:
        src = fetch(url)
        for name, _ in pyogrio.list_layers(src):
            m = re.fullmatch(r"admin(\d+)", name)
            if m:
                level = int(m.group(1))
                print("reading", url.rsplit("/", 1)[1], name)
                frames.setdefault(level, []).append(read_level(src, level))

    OUT.mkdir(exist_ok=True)
    GPKG.unlink(missing_ok=True)
    tables = []
    for level in sorted(frames):
        g = pd.concat(frames[level], ignore_index=True).drop_duplicates(["iso3", "version", "pcode"])
        g.to_file(GPKG, layer=f"admin{level}", driver="GPKG")
        tables.append(pd.DataFrame(g.drop(columns="geometry")))
        print(f"admin{level}: {len(g):,} rows")

    table = pd.concat(tables, ignore_index=True)
    table.to_csv(CSV, index=False)
    print("saved", GPKG, "and", CSV)


if __name__ == "__main__":
    main()
