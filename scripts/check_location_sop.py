"""Locations Verification SOP, steps B-D, for a filled OneGMS location template.
 B  codes in column B match the administrative structure in rows 5-11 (levels present, dotted depth)
 C  no duplicate codes in column B
 D  every parent code in column F exists in column B
Usage: python check_location_sop.py "<xlsx>"
"""
import sys, shutil, tempfile
from pathlib import Path
import pandas as pd
from openpyxl import load_workbook

path = Path(sys.argv[1])
try: wb = load_workbook(path, data_only=True)
except PermissionError:  # locked by Excel: read a copy
    tmp = Path(tempfile.mkdtemp()) / "x.xlsx"
    with open(path, "rb") as _: pass
    shutil.copy(path, tmp); wb = load_workbook(tmp, data_only=True)
ws = wb.active
hdr = next(r for r in range(1, 40) if str(ws.cell(r, 1).value).strip() == "Administrative level names")
rows = [(r, *[ws.cell(r, c).value for c in range(1, 7)]) for r in range(hdr + 1, ws.max_row + 1)]
d = pd.DataFrame(rows, columns=["row", "name", "code", "level", "lat", "lon", "parent"])
d = d[d[["name", "code", "level"]].notna().any(axis=1)]
declared = {n: ws.cell(5 + n, 2).value for n in range(7) if ws.cell(5 + n, 2).value}
print(f"sheet {wb.sheetnames} | fund {ws['B1'].value} / {ws['B2'].value} / {ws['B3'].value} | {len(d)} rows ({d.row.min()}-{d.row.max()})")
print("declared structure rows 5-11:", declared)
print("levels in data:", d.groupby("level").size().to_dict())
d["depth"] = d.code.str.count(r"\.")

b1 = sorted(set(d.level.dropna().astype(int)) - set(declared))
b2 = d[(d.level > 0) & (d.depth != d.level)]
b3 = d[(d.level > 0) & (d.parent.astype(str).str.count(r"\.") != d.level - 1)]
b4 = d[d.code.astype(str) != d.code.astype(str).str.strip()]
print(f"\nB  levels in data but not declared: {b1} | code depth != level: {len(b2)} | parent depth wrong: {len(b3)} | whitespace in code: {len(b4)}")
c = d[d.code.duplicated(keep=False)]
print(f"C  duplicate codes: {c.code.nunique()} codes / {len(c)} rows"); print(c[["row", "name", "code", "level"]].head(10).to_string(index=False) if len(c) else "")
e = d[d.parent.notna() & ~d.parent.isin(set(d.code))]
print(f"D  parent codes (F) not in B: {len(e)}"); print(e[["row", "name", "code", "parent"]].head(10).to_string(index=False) if len(e) else "")
print(f"   missing parent where level>0: {len(d[(d.level > 0) & d.parent.isna()])} | empty coordinates: {int(d[['lat', 'lon']].isna().any(axis=1).sum())}")
