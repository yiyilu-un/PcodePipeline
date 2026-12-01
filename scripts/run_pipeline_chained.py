"""
CHAINED mapping of OneGMS P-codes to the latest COD version:  v01 > v02 > v03 > ... > latest, hop by hop.

This is a separate script: it changes nothing in run_pipeline.py or map_onegms_pcodes_to_latest.py. It reads the
staged and curated files of a FINISHED run of run_pipeline.py (default: output/latest_run.txt) and writes its own
folder inside that run:

    <run>/curated_chained/
        onegms_cod_mapped_chained.csv    every OneGMS row with the COD_* columns (same columns as onegms_cod_mapped.csv)
        manifest.json

It does NOT compare with the direct mapping (source version -> latest in one step). To compare, run
compare_mapping_methods.py afterwards.

How the chain works
    For one OneGMS P-code at source version vA the adjacent change rows (vA>vB, vB>vC, ...) are followed up to the
    latest version. COD_AreaShare is the share of the LAST hop only (previous version -> latest), not a product over
    the hops; when several branches end in the same code the largest last-hop share is kept. A unit that is removed
    on the way ends there. A hop without change rows means the versions are identical at that level: the code passes
    on (share 1) if it exists in the next version.

Usage
    python scripts/run_pipeline_chained.py
    python scripts/run_pipeline_chained.py --run output/runs/20261124_101511
    python scripts/run_pipeline_chained.py --iso3 MLI AFG    # only these countries
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import duckdb
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_onegms_cod_candidate_mapping as vt  # noqa: E402
import map_onegms_pcodes_to_latest as mp  # noqa: E402

BASE_DIR = Path(__file__).resolve().parent.parent


def read_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")


def write_csv(df: pd.DataFrame, path: Path) -> Path:
    df.to_csv(path, index=False, encoding="utf-8-sig")
    return path


def load_adjacent(iso3: str, change_master: Path) -> pd.DataFrame:
    return duckdb.sql(f"""
        SELECT adm_level, old_version, new_version, old_code, new_code, new_name, relationship_class, a_in_b
        FROM read_parquet('{change_master.as_posix()}')
        WHERE iso3 = '{iso3.lower()}' AND comparison_type = 'adjacent' AND old_code IS NOT NULL
    """).df()


class AllPairs:
    """Stands in for `pairs_present` of mp.map_row: every (level, version) is treated as having change rows."""
    def __contains__(self, item) -> bool:
        return True


class ChainedChanges:
    """Stands in for the `changes` dict of mp.map_row: .get((level, source_version, p_code)) returns the rows
    (new_code, new_name, relationship_class, a_in_b) of the chain source version -> latest, in the same shape as the
    direct change table, so mp.map_row formats the result in the same way."""

    def __init__(self, cod: mp.Cod, adj: pd.DataFrame):
        self.cod = cod
        self.rows = {k: g for k, g in adj.groupby(["adm_level", "old_version", "old_code"])}
        self.next_of = {(int(l), v): nv for l, v, nv in
                        adj[["adm_level", "old_version", "new_version"]].drop_duplicates().itertuples(index=False)}
        self.cache: dict = {}

    def get(self, key, default=None):
        if key not in self.cache:
            self.cache[key] = self.chain(*key)
        return self.cache[key]

    def chain(self, l: int, src: str, p: str) -> pd.DataFrame:
        cod = self.cod
        cur_v, cur = src, {p: (1.0, "")}  # code -> (share of the last hop, name)
        rels: set[str] = set()
        broken = ""
        while cur_v != cod.latest and cur:
            nxt = self.next_of.get((l, cur_v)) or f"v{mp.vnum(cur_v) + 1:02d}"
            nxt = cod.latest if nxt == "latest" else nxt
            if nxt not in cod.versions:
                broken = f"no version {nxt}"
                break
            new: dict[str, tuple[float, str]] = {}
            for code in cur:
                rel = self.rows.get((l, cur_v, code))
                if rel is None:
                    if (nxt, l, code) in cod.idx:  # identical at this level: the code carries on
                        new[code] = (1.0, cod.name_of(nxt, l, code))
                    continue
                for r in rel[rel["new_code"].notna()].itertuples(index=False):
                    a = 1.0 if pd.isna(r.a_in_b) else float(r.a_in_b)
                    new[r.new_code] = (max(new.get(r.new_code, (0.0, ""))[0], a), r.new_name or "")
                rels.update(rel["relationship_class"])
            cur_v, cur = nxt, new
        if broken:
            return pd.DataFrame()  # map_row reports "not in change table"
        if not cur:  # every branch removed on the way
            return pd.DataFrame([{"new_code": None, "new_name": None, "relationship_class": "removed", "a_in_b": None}])
        label = "|".join(sorted(rels - {"unchanged"})) or "unchanged"
        order = sorted(cur.items(), key=lambda kv: -kv[1][0])
        return pd.DataFrame([{"new_code": c, "new_name": s[1], "relationship_class": label, "a_in_b": s[0]}
                             for c, s in order])


def map_country_chained(og_all: pd.DataFrame, vtab: pd.DataFrame, versions: pd.DataFrame, iso3: str,
                        pcodes: pd.DataFrame, change_master: Path) -> pd.DataFrame:
    """Same as mp.map_country, but the new P-codes come from the chain of adjacent comparisons."""
    orig_cols = list(og_all.columns)
    og = og_all[og_all["CHFProjectCode"].map(vt.iso3_from_code) == iso3].copy()
    if og.empty:
        return og.reindex(columns=orig_cols + mp.NEW_COLUMNS)
    cands = {(r["Fund ID"], r["LocationMappedCode"]): r["Candidate historical COD version(s)"]
             for _, r in vtab[vtab["ISO3"] == iso3].iterrows()}
    latest = versions.loc[(versions["iso3"] == iso3) & (versions["status"] == "LATEST"), "version"]
    if latest.empty:
        for c in mp.NEW_COLUMNS:
            og[c] = ""
        og["COD_ManualReview"] = f"no COD for {iso3} in the HDX COD version table"
        return og[orig_cols + mp.NEW_COLUMNS]

    cod = mp.Cod(pcodes, latest.iloc[0])
    changes, pairs = ChainedChanges(cod, load_adjacent(iso3, change_master)), AllPairs()
    results = {}
    for (fid, lmc), tg in og.groupby(["PooledFundId", "LocationMappedCode"], sort=False):
        date_cands = [v for v in cands.get((fid, lmc), "").split(", ") if v]
        tv = mp.template_version(tg, cod, date_cands)
        for idx, row in tg.iterrows():
            results[idx] = mp.map_row(row, cod, changes, pairs, tv, date_cands)
    add = pd.DataFrame.from_dict(results, orient="index").reindex(index=og.index, columns=mp.NEW_COLUMNS)
    return pd.concat([og[orig_cols], add], axis=1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", help="finished run folder of run_pipeline.py (default: output/latest_run.txt)")
    ap.add_argument("--iso3", nargs="*", default=[], help="only these countries, e.g. MLI AFG")
    args = ap.parse_args()

    run = Path(args.run) if args.run else Path((BASE_DIR / "output" / "latest_run.txt").read_text(encoding="utf-8").strip())
    run = run if run.is_absolute() else BASE_DIR / run
    out_dir = run / "curated_chained"
    out_dir.mkdir(exist_ok=True)
    cm = mp.CHANGE_MASTER
    print(f"Run:          {run}\nChange table: {cm}")
    t0 = time.time()

    versions = read_csv(run / "staged/cod_versions.csv")
    pcodes_all = read_csv(run / "staged/cod_pcodes.csv")
    pcodes_all["level"] = pcodes_all["level"].astype(int)
    og = read_csv(run / "staged/onegms_locations_levels.csv")
    vtab = read_csv(run / "curated/location_master_year_cod_versions.csv")

    iso3s = [i.upper() for i in args.iso3] or sorted(set(og["CHFProjectCode"].map(vt.iso3_from_code)) - {""})
    parts = []
    for iso in iso3s:
        print(f"  {iso} ...")
        parts.append(map_country_chained(og, vtab, versions, iso, pcodes_all[pcodes_all["iso3"] == iso], cm))
    out = pd.concat(parts)
    write_csv(out, out_dir / "onegms_cod_mapped_chained.csv")

    review = out["COD_ManualReview"].fillna("")
    info = {"created": datetime.now().isoformat(timespec="seconds"), "run": str(run), "change_table": str(cm),
            "countries": iso3s, "rows": len(out), "rows_mapped": int((out["COD_NewPCode"].fillna("") != "").sum()),
            "rows_manual_review": int((review != "").sum()), "seconds": round(time.time() - t0, 1)}
    (out_dir / "manifest.json").write_text(json.dumps(info, indent=2, default=str), encoding="utf-8")
    mp.print_summary(out)
    print(f"\n{info['rows']} rows, {info['rows_mapped']} mapped -> {out_dir}")


if __name__ == "__main__":
    main()
