"""List every country/admin level that is not present in ALL versions of that country's COD-AB data
on source.coop, with a plain-English description of each gap. Output: output/cod_level_gaps.xlsx (+ .csv).

Reads only the S3 file listing (no downloads) and the run log of the change-master run."""
import sys
from pathlib import Path
import pandas as pd
sys.path.insert(0, str(Path(__file__).parent))
import build_cod_change_master_v2 as m

OUT = m.OUTPUT_ROOT
RUNLOG = OUT / "cod_change" / "cod_change_runlog.csv"

def vkey(v): return m.version_sort_key(v)

countries = m.discover(None)
log = pd.read_csv(RUNLOG)
skipped = log[log.status == "level_missing"].groupby(["iso3", "adm_level"]).size().to_dict()

rows = []
for iso, c in sorted(countries.items()):
    numbered = [v for v in c.versions if v != "latest"]
    has_latest = "latest" in c.versions
    levels = sorted({l for _, l in c.layers})
    for lvl in levels:
        with_ = [v for v in numbered if lvl in c.levels(v)]
        without = [v for v in numbered if lvl not in c.levels(v)]
        in_latest = (lvl in c.levels("latest")) if has_latest else None
        if not without and in_latest in (True, None):
            continue                      # level exists everywhere: no gap
        first_with = numbered.index(with_[0]) if with_ else None
        if in_latest is False and with_:
            gap = "REMOVED_IN_LATEST"
            expl = (f"admin{lvl} exists in {', '.join(with_)} but NOT in the latest version, "
                    f"so old admin{lvl} P-codes cannot be compared with the latest COD.")
        elif without and with_ and any(numbered.index(v) < first_with for v in without) and \
                not any(numbered.index(v) > first_with for v in without):
            gap = "ADDED_IN_LATER_VERSION"
            expl = (f"admin{lvl} does not exist in {', '.join(without)} (older) and first appears in "
                    f"{with_[0]}; older versions cannot be compared at this level.")
        else:
            gap = "MISSING_IN_SOME_VERSIONS"
            expl = f"admin{lvl} is absent in {', '.join(without)} but present in {', '.join(with_)}."
        rows.append({
            "country_iso3": iso.upper(),
            "admin_level": lvl,
            "gap_type": gap,
            "versions_of_country": ", ".join(numbered),
            "versions_with_this_level": ", ".join(with_),
            "versions_without_this_level": ", ".join(without),
            "level_exists_in_latest": "yes" if in_latest else "no",
            "comparisons_skipped_in_change_table": skipped.get((iso, lvl), 0),
            "explanation": expl,
        })

df = pd.DataFrame(rows)
defs = pd.DataFrame([
 ("country_iso3", "ISO 3166 alpha-3 country code."),
 ("admin_level", "Administrative level number (1 = first-level division, e.g. region/state; 2 = district; 3 = sub-district; 4 = fourth level)."),
 ("gap_type", "REMOVED_IN_LATEST = level existed in older COD versions but the latest version does not have it. ADDED_IN_LATER_VERSION = level did not exist in the oldest version(s) and appears later. MISSING_IN_SOME_VERSIONS = absent in some versions but present before and after (or other pattern)."),
 ("versions_of_country", "All numbered COD-AB versions of this country on source.coop (the 'latest' folder is a copy of the newest numbered version and is not listed here)."),
 ("versions_with_this_level", "Versions that contain a boundary file for this admin level."),
 ("versions_without_this_level", "Versions that do NOT contain this admin level."),
 ("level_exists_in_latest", "yes/no: does the 'latest' folder contain this admin level."),
 ("comparisons_skipped_in_change_table", "Number of version-pair comparisons (adjacent + each-version-to-latest) that were skipped for this level in the change table because one side lacks the level. For these pairs there are no old-to-new P-code rows."),
 ("explanation", "One-sentence plain-English description of the gap."),
], columns=["field", "meaning"])

df.to_csv(OUT / "cod_level_gaps.csv", index=False, encoding="utf-8-sig")
with pd.ExcelWriter(OUT / "cod_level_gaps.xlsx") as xw:
    df.to_excel(xw, sheet_name="level_gaps", index=False)
    defs.to_excel(xw, sheet_name="field_definitions", index=False)
    for name, w in (("level_gaps", [14, 12, 26, 28, 26, 28, 20, 24, 90]), ("field_definitions", [38, 120])):
        ws = xw.sheets[name]
        for i, wd in enumerate(w):
            ws.column_dimensions[chr(65 + i)].width = wd
print(df.gap_type.value_counts().to_string())
print(df.drop(columns=["explanation", "versions_of_country"]).to_string(index=False))
