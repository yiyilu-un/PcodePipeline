"""Copy 'PAK Locations 2026.xlsx' to output/ and mark the rows whose coordinates differ from the GDB.
Needs output/pak_locations_check.xlsx from check_pak_locations.py. The original file is not touched."""
from pathlib import Path
import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import PatternFill, Font
from openpyxl.comments import Comment

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "PAK Locations 2026.xlsx"
DST = ROOT / "output" / "PAK Locations 2026_checked.xlsx"
chk = pd.read_excel(ROOT / "output" / "pak_locations_check.xlsx", sheet_name="All rows")

FILL = {"OUTSIDE_OWN_POLYGON": "FFC7CE", "CODE_NOT_IN_GDB": "FFC7CE",
        "COORD_OK_CODE_DIFFERS": "FFEB9C", "NEAR_BOUNDARY": "E2EFDA"}
TEXT = {"OUTSIDE_OWN_POLYGON": "Coordinate outside its own GDB polygon",
        "CODE_NOT_IN_GDB": "Code not in GDB",
        "COORD_OK_CODE_DIFFERS": "Coordinate OK, code differs from GDB",
        "NEAR_BOUNDARY": "Within 2 km of polygon"}

wb = load_workbook(SRC); ws = wb.active
hdr = next(r for r in range(1, 40) if ws.cell(r, 1).value == "Administrative level names")
new = ["Check status", "Distance to own polygon (km)", "GDB name (own code)", "Point actually falls in (code)", "Point actually falls in (name)"]
for j, t in enumerate(new):
    c = ws.cell(hdr, 8 + j, t); c.font = Font(bold=True)
    ws.column_dimensions[c.column_letter].width = 28
bad = 0
for _, r in chk.iterrows():
    row = int(r["excel_row"])
    assert str(ws.cell(row, 2).value).strip() == str(r["code"]), (row, ws.cell(row, 2).value, r["code"])
    st = r["status"]
    if st == "OK": continue
    bad += 1
    vals = [TEXT[st], r["dist_km"], r["gdb_name"], r["actual_code"], r["actual_name"]]
    for j, v in enumerate(vals):
        if pd.notna(v): ws.cell(row, 8 + j, v)
    f = PatternFill("solid", fgColor=FILL[st])
    cols = (4, 5) if st in ("OUTSIDE_OWN_POLYGON", "NEAR_BOUNDARY") else (2,) if st == "COORD_OK_CODE_DIFFERS" else (1, 2)
    for col in cols: ws.cell(row, col).fill = f
    ws.cell(row, 8).fill = f
ws.cell(hdr - 1, 8, "Legend: red = coordinate wrong / code missing; yellow = coordinate OK but code differs; green = <2 km from boundary").font = Font(italic=True)
DST.parent.mkdir(exist_ok=True); wb.save(DST); print("marked", bad, "rows ->", DST)
