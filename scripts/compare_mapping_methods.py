"""
Compare the two ways of mapping OneGMS P-codes to the latest COD version:

    direct   source version -> latest in ONE step         (change table `to_latest`)
    chained  v01 > v02 > v03 > ... > latest, hop by hop   (change table `adjacent`)

Both use the same OneGMS rows and the same source version per row, so any difference comes from the method.
There is no ground truth, so the output shows coverage, agreement and how much area is carried, and lists every
P-code where the two methods disagree so a person can judge them.

Outputs (in <run>/curated_chained/; the direct side is <run>/curated/onegms_cod_mapped.csv)
    mapping_method_summary.csv     per country (+ TOTAL): rows, mapped, agreement, area share, manual-review counts
    mapping_method_differences.csv one line per distinct (country, source version, P-code) where the methods differ

Usage (run it AFTER run_pipeline.py and run_pipeline_chained.py, on the same run and the same countries)
    python scripts/compare_mapping_methods.py                 # newest run (output/latest_run.txt)
    python scripts/compare_mapping_methods.py --run output/runs/20261124_101209
"""
from __future__ import annotations

import argparse
from pathlib import Path

import sys

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_onegms_cod_candidate_mapping as vt  # noqa: E402  (iso3_from_code)

BASE_DIR = Path(__file__).resolve().parent.parent

KEY = ["CHFProjectCode", "PooledFundId", "LocationMappedCode", "OneGMS_AdminLevel", "OneGMS_PCode"]
RES = ["COD_SourceVersion", "COD_OldPCode", "COD_NewPCode", "COD_NewName", "COD_Relationship", "COD_AreaShare",
       "COD_Path", "COD_ManualReview"]


SHARE_GAP = 0.05  # same P-codes but total area share differs by more than this -> listed as a difference


def _codes(s: pd.Series) -> pd.Series:
    return s.fillna("").map(lambda x: frozenset(c for c in str(x).split("|") if c))


def _total_share(s: pd.Series) -> pd.Series:
    """Sum of the area shares of one row (capped at 1); empty when the row has none."""
    def one(x) -> float:
        vals = [float(v) for v in str(x or "").split("|") if v not in ("", "nan")]
        return min(1.0, sum(vals)) if vals else float("nan")
    return s.map(one)


def compare(direct: pd.DataFrame, chained: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """direct / chained: the output of map_country(method=...) for the SAME rows in the SAME order."""
    if len(direct) != len(chained):
        raise ValueError(f"row counts differ: direct {len(direct)} vs chained {len(chained)}")
    d, c = direct.reset_index(drop=True), chained.reset_index(drop=True)

    df = d[[k for k in KEY if k in d.columns]].copy()
    df.insert(0, "ISO3", d["CHFProjectCode"].map(vt.iso3_from_code))
    for pre, x in (("direct", d), ("chained", c)):
        for col in RES:
            df[f"{pre}_{col[4:]}"] = x[col].fillna("") if col in x else ""
        df[f"{pre}_share"] = _total_share(x["COD_AreaShare"]) if "COD_AreaShare" in x else float("nan")
    dn, cn = _codes(df["direct_NewPCode"]), _codes(df["chained_NewPCode"])
    dm, cm = dn.map(bool), cn.map(bool)
    has_code = df["direct_OldPCode"] != ""
    df["category"] = "no P-code / no version"
    df.loc[has_code & dm & cm & (dn == cn), "category"] = "same"
    df.loc[has_code & dm & cm & (dn != cn), "category"] = "different"
    far = (df["direct_share"] - df["chained_share"]).abs() > SHARE_GAP
    df.loc[(df["category"] == "same") & far, "category"] = "same codes, different area share"
    df.loc[has_code & dm & ~cm, "category"] = "only direct"
    df.loc[has_code & ~dm & cm, "category"] = "only chained"
    df.loc[has_code & ~dm & ~cm, "category"] = "neither"
    df["direct_review"] = df["direct_ManualReview"] != ""
    df["chained_review"] = df["chained_ManualReview"] != ""

    def summarise(g: pd.DataFrame) -> pd.Series:
        n = int(g["direct_OldPCode"].ne("").sum())
        cat = g["category"].value_counts()
        both = g[g["category"].isin(["same", "different", "same codes, different area share"])]
        return pd.Series({
            "rows": len(g), "rows_with_pcode": n,
            "direct_mapped": int((g["direct_NewPCode"] != "").sum()),
            "chained_mapped": int((g["chained_NewPCode"] != "").sum()),
            "same": int(cat.get("same", 0)), "same_codes_different_share": int(cat.get("same codes, different area share", 0)),
            "different": int(cat.get("different", 0)),
            "only_direct": int(cat.get("only direct", 0)), "only_chained": int(cat.get("only chained", 0)),
            "neither": int(cat.get("neither", 0)),
            "direct_manual_review": int(g["direct_review"].sum()),
            "chained_manual_review": int(g["chained_review"].sum()),
            "direct_mean_area_share": round(g["direct_share"].mean(), 3),
            "chained_mean_area_share": round(g["chained_share"].mean(), 3),
            "different_chained_higher_share": int((both["chained_share"] > both["direct_share"]).sum()),
            "different_direct_higher_share": int((both["direct_share"] > both["chained_share"]).sum()),
        })

    by = df.groupby("ISO3", dropna=False).apply(summarise, include_groups=False)
    total = summarise(df).rename("TOTAL")
    summary = pd.concat([by, total.to_frame().T]).reset_index(names="ISO3")

    diff = df[df["category"].isin(["different", "only direct", "only chained", "same codes, different area share"])]
    cols = ["ISO3", "OneGMS_AdminLevel", "direct_SourceVersion", "direct_OldPCode", "category"] + \
           [f"{p}_{c}" for c in ("NewPCode", "NewName", "Relationship", "AreaShare", "Path") for p in ("direct", "chained")] + \
           ["direct_ManualReview", "chained_ManualReview"]
    differences = (diff.groupby([c for c in cols if c in diff.columns], dropna=False).size()
                   .rename("rows").reset_index().sort_values(["ISO3", "category", "rows"], ascending=[True, True, False]))
    return summary, differences


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", help="run folder (default: output/latest_run.txt)")
    args = ap.parse_args()
    run = Path(args.run) if args.run else Path((BASE_DIR / "output" / "latest_run.txt").read_text(encoding="utf-8").strip())
    run = run if run.is_absolute() else BASE_DIR / run
    cur = run / "curated_chained"
    rd = lambda n: pd.read_csv(cur / n, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    summary, differences = compare(pd.read_csv(run / "curated" / "onegms_cod_mapped.csv", dtype=str, keep_default_na=False, encoding="utf-8-sig"), rd("onegms_cod_mapped_chained.csv"))
    summary.to_csv(cur / "mapping_method_summary.csv", index=False, encoding="utf-8-sig")
    differences.to_csv(cur / "mapping_method_differences.csv", index=False, encoding="utf-8-sig")
    print(summary.tail(1).T.to_string(header=False))
    print(f"-> {cur}")


if __name__ == "__main__":
    main()
