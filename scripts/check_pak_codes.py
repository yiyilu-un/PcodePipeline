"""
Check whether the codes in 'PAK Locations 2026.xlsx' can be found in data/pak_admin_boundaries.xlsx (HDX COD-AB),
using  code = "PK" + adm[N]_srcid.

Two readings of "level N" are tested for every Excel row:
  literal  : Excel level N  <->  GDB adm[N]_srcid                (the rule as first stated)
  shifted  : L1 <-> adm1 (province), L2 <-> district, L3 <-> adm4 (tehsil)
             (in this dataset adm2 = Division, adm3 = District with only a local srcid, adm4 = Tehsil;
              district code is rebuilt as adm4_srcid[:-2])
Status (shifted reading is the one used for marking):
  MATCH                 code found and name equal
  CODE_NAME_DIFFERS     code found but it is a different unit (name differs)  -> code points to the wrong place
  MATCH_SPELLING        code found, name only spelled differently (similarity >= 0.8)
  NOT_FOUND             code not in GDB at that level (a same-name unit is suggested when there is one)
Also lists GDB units that no Excel row uses.

Output: output/PAK Locations 2026_code_check.xlsx  (copy of the original with marks + extra sheets). Original untouched.
"""
import re
from difflib import SequenceMatcher
from pathlib import Path
import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import PatternFill, Font

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "PAK Locations 2026.xlsx"
REF = ROOT / "data" / "pak_admin_boundaries.xlsx"
DST = ROOT / "output" / "PAK Locations 2026_code_check.xlsx"
norm = lambda x: re.sub(r"[^a-z0-9]", "", str(x).lower())

ref = {i: pd.read_excel(REF, sheet_name=f"pak_admin{i}", dtype=str) for i in range(5)}
a4 = ref[4].copy()
a4["d"] = a4["adm4_srcid"].str[:-2]

# GDB units per Excel level in the shifted reading: code -> set(names), plus (name, parent name, code) list
units = {}
r1 = ref[1].dropna(subset=["adm1_srcid"])
units[1] = pd.DataFrame({"code": "PK" + r1["adm1_srcid"], "name": r1["adm1_name"], "parent": r1["adm0_name"]})
units[2] = pd.DataFrame({"code": "PK" + a4["d"], "name": a4["adm3_name"], "parent": a4["adm1_name"]}).drop_duplicates()
units[3] = pd.DataFrame({"code": "PK" + a4["adm4_srcid"], "name": a4["adm4_name"], "parent": a4["adm3_name"]})
for u in units.values():
    u["n"] = u["name"].map(norm)

# literal reading: Excel level N <-> adm[N]_srcid
literal = {n: set("PK" + ref[n][f"adm{n}_srcid"].dropna()) for n in (1, 2, 3)}

wb = load_workbook(SRC); ws = wb.active
hdr = next(r for r in range(1, 40) if ws.cell(r, 1).value == "Administrative level names")
heads = ["Code check", "GDB name for this code", "GDB code for same name (suggested)", "GDB parent of that unit",
         "Literal rule (adm[N]_srcid) finds code?"]
for j, t in enumerate(heads):
    ws.cell(hdr, 8 + j, t).font = Font(bold=True); ws.column_dimensions[ws.cell(hdr, 8 + j).column_letter].width = 30
fill = {"CODE_NAME_DIFFERS": "FFEB9C", "NOT_FOUND": "FFC7CE", "MATCH_SPELLING": "DDEBF7"}

excel = {}
rows = []
r = hdr + 1
while ws.cell(r, 1).value is not None:
    name, code, lvl = ws.cell(r, 1).value, str(ws.cell(r, 2).value).strip(), ws.cell(r, 3).value
    excel[code] = name
    rows.append((r, name, code, int(lvl), ws.cell(r, 6).value)); r += 1

out, used = [], {1: set(), 2: set(), 3: set()}
for r, name, code, lvl, parent in rows:
    if lvl == 0:
        ok = code in set(ref[0]["adm0_pcode"]); st = "MATCH" if ok else "NOT_FOUND"
        res = dict(status=st, gname="Pakistan" if ok else None, sug=None, par=None, lit="n/a (adm0_pcode)")
    else:
        u = units[lvl]; hit = u[u["code"] == code]
        lit = "yes" if code in literal[lvl] else "no"
        if len(hit):
            used[lvl].add(code)
            same = (hit["n"] == norm(name)).any()
            spell = (not same) and any(SequenceMatcher(None, n, norm(name)).ratio() >= 0.8 for n in hit["n"])
            res = dict(status="MATCH" if same else "MATCH_SPELLING" if spell else "CODE_NAME_DIFFERS", gname=" / ".join(sorted(set(hit["name"]))), sug=None, par=None, lit=lit)
        else:
            res = dict(status="NOT_FOUND", gname=None, sug=None, par=None, lit=lit)
        if res["status"] != "MATCH":
            c = u[u["n"] == norm(name)]
            pn = norm(excel.get(parent, ""))
            if len(c) > 1 and pn:
                c2 = c[c["parent"].map(norm) == pn]
                c = c2 if len(c2) else c
            if len(c):
                res["sug"] = " | ".join(c["code"]); res["par"] = " | ".join(c["parent"])
    out.append(dict(excel_row=r, name=name, code=code, level=lvl, **res))
    if res["status"] != "MATCH":
        for col, v in enumerate([res["status"], res["gname"], res["sug"], res["par"], res["lit"]]):
            if v: ws.cell(r, 8 + col, v)
        ws.cell(r, 2).fill = PatternFill("solid", fgColor=fill[res["status"]])
        ws.cell(r, 8).fill = PatternFill("solid", fgColor=fill[res["status"]])
    else:
        ws.cell(r, 12, res["lit"])
ws.cell(hdr - 1, 8, "Blue = same unit, spelling differs; yellow = code exists in GDB but is a different unit; red = code not in GDB. Rows with no mark = code and name both match.").font = Font(italic=True)

o = pd.DataFrame(out)
summ = o.groupby(["level", "status"]).size().unstack(fill_value=0)
lit = o[o.level > 0].groupby(["level", "lit"]).size().unstack(fill_value=0)
miss = []
for lvl, u in units.items():
    for _, x in u[~u["code"].isin(used[lvl])].iterrows():
        miss.append(dict(excel_level=lvl, gdb_code=x["code"], gdb_name=x["name"], gdb_parent=x["parent"]))
miss = pd.DataFrame(miss)

DST.parent.mkdir(exist_ok=True)
wb.save(DST)
with pd.ExcelWriter(DST, engine="openpyxl", mode="a") as w:
    summ.to_excel(w, sheet_name="Summary (shifted)")
    lit.to_excel(w, sheet_name="Summary (literal rule)")
    o[o.status != "MATCH"].to_excel(w, sheet_name="Differences", index=False)
    miss.to_excel(w, sheet_name="GDB units not in Excel", index=False)
print(summ.to_string()); print(); print("literal rule (code found at adm[N]):"); print(lit.to_string())
print("\nGDB units not used by any Excel row:", miss.groupby("excel_level").size().to_dict())
print("saved", DST)
