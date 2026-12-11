"""
Fill the 'PAK Locations 2026.xlsx' template with the HDX COD-AB units (new P-codes).

- Keeps rows 1-16 of the template (title block + table header); clears everything from row 17 down.
- One row per unit of pak_admin0..4 in data/pak_admin_boundaries.xlsx, XJK (Kashmir, adm0_pcode XJK) skipped:
    names  = adm[N]_name   codes = adm[N]_pcode   level = N   parent code = adm[N-1]_pcode
- Latitude / Longitude come from the GDB layer pak_adminpoints (matched on pcode; they lie inside their unit).
  Units with no point there get polygon.representative_point() (always inside the polygon).
- Rows 5-9 (names of the levels) are updated to the COD structure.
Output: output/PAK Locations 2026_COD.xlsx
"""
from copy import copy
from pathlib import Path
import geopandas as gpd, pandas as pd, pyogrio
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "PAK Locations 2026.xlsx"
REF = ROOT / "data" / "pak_admin_boundaries.xlsx"
GDB = ROOT / "data" / "pak_admin_boundaries.gdb.zip"
DST = ROOT / "output" / "PAK Locations 2026_COD.xlsx"
LEVEL_NAMES = {0: "Country", 1: "Province", 2: "Division", 3: "District", 4: "Tehsil"}

# coordinates: point layer first, representative point as fallback
pts = pyogrio.read_dataframe(GDB, layer="pak_adminpoints")
coord = {r.pcode: (r.geometry.y, r.geometry.x) for r in pts.itertuples()}
rows, fallback = [], 0
for n in range(5):
    t = pd.read_excel(REF, sheet_name=f"pak_admin{n}", dtype=str)
    t = t[t["adm0_pcode"] == "PAK"]  # skip XJK
    poly = pyogrio.read_dataframe(GDB, layer=f"pak_admin{n}").set_index(f"adm{n}_pcode").geometry
    for _, r in t.sort_values(f"adm{n}_pcode").iterrows():
        pc = r[f"adm{n}_pcode"]
        if pc in coord: lat, lon = coord[pc]
        else:
            p = poly[pc].representative_point(); lat, lon = p.y, p.x; fallback += 1
        rows.append([r[f"adm{n}_name"], pc, n, round(lat, 6), round(lon, 6), r[f"adm{n-1}_pcode"] if n else None])

wb = load_workbook(SRC); ws = wb.active
hdr = next(r for r in range(1, 40) if ws.cell(r, 1).value == "Administrative level names")
first = hdr + 1
styles = [copy(ws.cell(first, c)._style) for c in range(1, 7)]
for r in range(first, ws.max_row + 1):
    for c in range(1, 7): ws.cell(r, c).value = None
for lvl_row in range(4, 11):               # rows 5-11 hold "0th Level" ... "6th Level"
    lab = str(ws.cell(lvl_row + 1, 1).value or "")
    for n in range(7):
        if lab.lower().startswith(("0th", "1st", "2nd", "3rd", "4th", "5th", "6th")[n]):
            ws.cell(lvl_row + 1, 2, LEVEL_NAMES.get(n))
for i, row in enumerate(rows):
    for c, v in enumerate(row, 1):
        cell = ws.cell(first + i, c, v); cell._style = copy(styles[c - 1])
DST.parent.mkdir(exist_ok=True)
try:
    wb.save(DST)
except PermissionError:  # open in Excel: write next to it under another name
    DST = DST.with_name(DST.stem + "_new.xlsx"); wb.save(DST)
print(len(rows), "rows;", fallback, "coordinates from representative_point ->", DST)
