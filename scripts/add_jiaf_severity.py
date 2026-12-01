"""
Add the JIAF severity (from the HPC file) to onegms_cod_mapped.csv  ->  onegms_cod_mapped_JIAF.csv

Input    <run>/curated/onegms_cod_mapped.csv  (run_pipeline.py; default: the run in output/latest_run.txt)
         https://pfbi-webjob-contribution-prod-g7b3h4b9ftfahnbk.eastus2-01.azurewebsites.net/download/hpc/hpc.csv
         (downloaded on every run and kept unchanged in <run>/raw/hpc.csv)
Output   <run>/curated/onegms_cod_mapped_JIAF.csv   = the input + 4 columns at the end

New columns (copied from the HPC columns of the same name without _JIAF)
    Pcode_JIAF                    Pcode
    IC_Severity_JIAF              IC_Severity
    Disaggregation_location_JIAF  Disaggregation_location
    AdmLevel_JIAF                 AdmLevel

Columns read: new_code, relationship_class, similarity (run_pipeline.py). An input with the older names
COD_NewPCode, COD_Relationship (run_pipeline_chained.py) has no similarity; COD_AreaShare is used there instead.

Rule, for every row of onegms_cod_mapped
    new_code is not empty
    AND relationship_class is same_as_latest, unchanged, merge or modified (a "|"-joined value counts if one part is in the list)
    AND the similarity of that P-code is bigger than 0.8         (new_code / similarity hold "|"-separated
                                                                 values, in the same order; each P-code is checked
                                                                 with its own value, the first one that matches wins;
                                                                 same_as_latest rows have similarity 1)
    AND that P-code = Pcode of an HPC row AND OneGMS_AdminLevel = AdmLevel of that row
  -> the four columns are filled; otherwise they stay empty.

HPC has many rows per Pcode (one per cluster). IC_Severity and AdmLevel are the same on all of them. The
Disaggregation_location text differs for a few Pcodes (cluster-specific spelling): the most frequent one is used.

Usage
    python scripts/add_jiaf_severity.py
    python scripts/add_jiaf_severity.py --input output/runs/20261124_101511/curated_chained/onegms_cod_mapped_chained.csv
    python scripts/add_jiaf_severity.py --hpc-csv path/to/hpc.csv      # use a local copy, no download
"""
from __future__ import annotations

import argparse
import urllib.request
from pathlib import Path

import sys

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_onegms_cod_candidate_mapping as vt  # noqa: E402  (iso3_from_code)

BASE_DIR = Path(__file__).resolve().parent.parent
HPC_URL = "https://pfbi-webjob-contribution-prod-g7b3h4b9ftfahnbk.eastus2-01.azurewebsites.net/download/hpc/hpc.csv"
RELATIONSHIPS = {"same_as_latest", "unchanged", "merge", "modified"}
MIN_SIMILARITY = 0.8  # strictly bigger
HPC_COLS = ["Pcode", "IC_Severity", "Disaggregation_location", "AdmLevel"]
NEW_COLS = [f"{c}_JIAF" for c in HPC_COLS]


def download_hpc(dest: Path) -> Path:
    req = urllib.request.Request(HPC_URL, headers={"User-Agent": "cod-pipeline"})
    with urllib.request.urlopen(req, timeout=180) as r:
        data = r.read()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return dest


def hpc_lookup(path: Path) -> dict[tuple[str, str], dict[str, str]]:
    """(Pcode, AdmLevel) -> the four HPC values (one entry per key, see module doc)."""
    h = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    missing = [c for c in HPC_COLS if c not in h.columns]
    if missing:
        raise SystemExit(f"hpc.csv has no column(s) {missing}; columns: {list(h.columns)}")
    h = h[(h["Pcode"] != "") & (h["AdmLevel"] != "")]
    out = {}
    for (p, a), g in h.groupby(["Pcode", "AdmLevel"], sort=False):
        out[(p, a)] = {"Pcode": p, "AdmLevel": a,
                       "IC_Severity": g["IC_Severity"].iloc[0],
                       "Disaggregation_location": g["Disaggregation_location"].mode().iloc[0]}
    return out


def rule_columns(df: pd.DataFrame) -> tuple[str, str, str]:
    """(new code, relationship, score) column names: the pipeline's (score = similarity), or the older COD_* ones
    (score = COD_AreaShare, the only score they have)."""
    if "new_code" in df.columns:
        return "new_code", "relationship_class", "similarity"
    return "COD_NewPCode", "COD_Relationship", "COD_AreaShare"


def match_row(row: pd.Series, lookup: dict, cols: tuple[str, str, str] = ("new_code", "relationship_class", "similarity")
              ) -> dict[str, str] | None:
    code_col, rel_col, score_col = cols
    codes = str(row[code_col] or "").split("|")  # same positions as the scores; empty = removed
    if not any(codes):
        return None
    if not RELATIONSHIPS & set(str(row[rel_col] or "").split("|")):
        return None
    scores = str(row[score_col] or "").split("|")
    for i, code in enumerate(codes):
        if not code:
            continue
        try:
            score = float(scores[i])
        except (IndexError, ValueError):
            continue
        if score > MIN_SIMILARITY and (code, str(row["OneGMS_AdminLevel"])) in lookup:
            return lookup[(code, str(row["OneGMS_AdminLevel"]))]
    return None


def add_jiaf(df: pd.DataFrame, lookup: dict) -> pd.DataFrame:
    """df (onegms_cod_mapped) + the four *_JIAF columns at the end (see the rule in the module doc)."""
    df = df.drop(columns=[c for c in NEW_COLS if c in df.columns])
    cols = rule_columns(df)
    res = [match_row(r, lookup, cols) for _, r in df.iterrows()]
    for hc, nc in zip(HPC_COLS, NEW_COLS):
        df[nc] = [m[hc] if m else "" for m in res]
    return df


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", help="default: <latest run>/curated/onegms_cod_mapped.csv")
    ap.add_argument("--hpc-csv", help="local hpc.csv (default: download)")
    args = ap.parse_args()

    if args.input:
        src = Path(args.input)
        src = src if src.is_absolute() else BASE_DIR / src
        run = src.parent.parent
    else:
        run = Path((BASE_DIR / "output" / "latest_run.txt").read_text(encoding="utf-8").strip())
        src = run / "curated" / "onegms_cod_mapped.csv"
    hpc_path = Path(args.hpc_csv) if args.hpc_csv else download_hpc(run / "raw" / "hpc.csv")
    print(f"Input: {src}\nHPC:   {hpc_path}")

    df = pd.read_csv(src, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    lookup = hpc_lookup(hpc_path)
    df = add_jiaf(df, lookup)

    out = src.with_name("onegms_cod_mapped_JIAF.csv")
    df.to_csv(out, index=False, encoding="utf-8-sig")

    got = df["Pcode_JIAF"] != ""
    code_col, rel_col, _ = rule_columns(df)
    eligible = (df[code_col].str.replace("|", "", regex=False) != "") & df[rel_col].map(lambda s: bool(RELATIONSHIPS & set(s.split("|"))))
    print(f"\n{len(df)} rows; relationship ok + P-code: {int(eligible.sum())}; with JIAF severity: {int(got.sum())}")
    print(f"HPC: {len(lookup)} distinct (Pcode, AdmLevel)")
    iso = df["CHFProjectCode"].map(vt.iso3_from_code)
    print(pd.DataFrame({"rows": iso.value_counts(), "with_JIAF": iso[got].value_counts()}).fillna(0).astype(int).to_string())
    print(f"\n-> {out}")


if __name__ == "__main__":
    main()
