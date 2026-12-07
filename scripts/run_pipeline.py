"""
OneGMS -> COD pipeline, one run = one folder.

    python scripts/run_pipeline.py                 # all funds, all countries
    python scripts/run_pipeline.py --fund MLI86    # one fund (CBPF PoolfundCodeAbbrv)
    python scripts/run_pipeline.py --iso3 MLI      # map only these countries in step 5 (test)
    python scripts/run_pipeline.py --no-download-pcodes   # never download P-codes from source.coop
    python scripts/run_pipeline.py --only-compare-with-latest 0   # change table (step 3c): every older -> newer pair
                                                                  # (default 1: every version -> latest only)
    python scripts/run_pipeline.py --reuse-change-table   # skip building: use the newest output/cod_change_<ts>/
    python scripts/run_pipeline.py --reuse-change-table output/runs/<ts>/cod_change   # ... or this one (folder, .csv or .parquet)

Every run writes to output/runs/<YYYYMMDD_HHMMSS>/ and reads nothing from other runs:

    raw/       data exactly as downloaded
        onegms_locations.csv                         CBPF API (LOCATIONS_OneGMS)
        global_pcodes.csv.gz                         HDX, latest COD version per country (gzip)
        global_admin_boundaries_metadata_historic.csv  HDX, historic COD versions
        hpc.csv                                      HPC/JIAF severity (downloaded in step 7)
    staged/    cleaned / standardised
        cod_versions.csv                             COD version table (valid_on, valid_to, admin levels)
    cod_change/  COD change table built in step 3c for the OneGMS countries (--iso3: only those; --change-all-countries: all COD countries)
                 (build_cod_change_master_v2.py):
        cod_change_master.csv / .parquet, cod_change_runlog.csv, run_info.json, parts/
        onegms_locations_levels.csv                  OneGMS + OneGMS_AdminLevel, OneGMS_PCode, OneGMS_PCode_Upgraded, OneGMS_locationName in front
        cod_pcodes.csv                               P-codes + names per country, version and admin level (every country in cod_versions.csv)
    curated/   results for people
        onegms_distinct_locations.csv                baseline OneGMS P-codes: distinct fund x template x location
                                                     (step 3b), + the mapping columns after step 6. The mapping is done
                                                     HERE; COD_SourceVersion = final_cod_version of the template
        location_master_year_cod_versions.csv        candidate + final COD version per template, with note
        onegms_cod_mapped.csv                        every OneGMS row with the mapping columns (COD_SourceVersion, COD_OldPCode,
                                                     old_name, new_code, new_name, relationship_class, match_method,
                                                     a_in_b, b_in_a, similarity, COD_ManualReview), looked up in
                                                     onegms_distinct_locations.csv (map_onegms_pcodes_to_latest.py)
        onegms_cod_mapped_JIAF.csv                   the same + Pcode_JIAF, IC_Severity_JIAF, Disaggregation_location_JIAF,
                                                     AdmLevel_JIAF (from the HPC file, see add_jiaf_severity.py)
    manifest.json   inputs, parameters, git commit, rows and time per step, status

output/latest_run.txt holds the folder of the last SUCCESSFUL run.

Change table: built in every run for ALL COD countries (step 3c, <run>/cod_change/; --iso3 limits it; slow: topo-tools per country, level and version
pair). With --reuse-change-table [PATH] the newest output/cod_change_<ts>/cod_change_master.parquet (or PATH) is used instead and
its path is recorded in the manifest.

Inputs that are not downloaded each run (recorded in the manifest with their date):
    P-codes       from the change table (older versions) + raw/global_pcodes.csv.gz (latest version);
                  source.coop is used only where the change table lacks a version/admin level
                  (cache output/cod_pcodes_sourcecoop/<iso3>.csv; --refresh-pcodes downloads everything again)
    The change table is the NEWEST output/cod_change_<ts>/cod_change_master.parquet (or output/cod_change/).
"""
from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_cod_versions_hdx as hdx  # noqa: E402
import build_onegms_cod_candidate_mapping as vt  # noqa: E402
import map_onegms_pcodes_to_latest as mp  # noqa: E402
import resolve_splits as rs  # noqa: E402
import add_jiaf_severity as jiaf  # noqa: E402
import extract_onegms_distinct_locations as distinct  # noqa: E402

BASE_DIR = Path(__file__).resolve().parent.parent
RUNS_DIR = BASE_DIR / "output" / "runs"
LATEST_RUN = BASE_DIR / "output" / "latest_run.txt"


def read_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")


def write_csv(df: pd.DataFrame, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8-sig")
    return path


def git_commit() -> str:
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=BASE_DIR,
                             capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "scripts"], cwd=BASE_DIR,
                               capture_output=True, text=True, check=True).stdout.strip()
        return sha + (" (scripts modified, not committed)" if dirty else "")
    except Exception:
        return "unknown"


def file_info(path: Path) -> dict:
    if not path.exists():
        return {"path": str(path), "exists": False}
    st = path.stat()
    return {"path": str(path), "exists": True, "modified": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
            "bytes": st.st_size}


class Run:
    """The run folder and its manifest; the manifest is rewritten after every step."""

    def __init__(self, args: argparse.Namespace):
        self.id = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.dir = RUNS_DIR / self.id
        for sub in ("raw", "staged", "curated"):
            (self.dir / sub).mkdir(parents=True, exist_ok=True)
        self.manifest = {
            "run_id": self.id, "status": "running", "started": datetime.now().isoformat(timespec="seconds"),
            "finished": None, "parameters": vars(args), "git_commit": git_commit(),
            "python": platform.python_version(),
            "sources": {
                "onegms": f"{vt.API_URL} SPCode=LOCATIONS_OneGMS_v2 fund={args.fund or 'ALL'}",
                "cod_latest": hdx.LATEST_URL, "cod_historic": hdx.HISTORIC_URL,
                "change_table": file_info(mp.CHANGE_MASTER),
                "pcode_cache": str(vt.PCODE_CACHE),
            },
            "steps": [],
        }
        self.save()

    def path(self, rel: str) -> Path:
        return self.dir / rel

    def save(self) -> None:
        (self.dir / "manifest.json").write_text(json.dumps(self.manifest, indent=2, default=str), encoding="utf-8")

    def step(self, name: str, fn):
        """Run fn() -> dict of facts (rows, outputs, ...); record time and status. A failure stops the run."""
        print(f"\n=== {name} ===")
        rec = {"step": name, "status": "running"}
        self.manifest["steps"].append(rec)
        t0 = time.time()
        try:
            rec.update(fn() or {})
            rec["status"] = "ok"
        except Exception as e:
            rec.update({"status": "failed", "error": f"{type(e).__name__}: {e}", "traceback": traceback.format_exc()})
            self.manifest.update({"status": "failed", "finished": datetime.now().isoformat(timespec="seconds")})
            raise
        finally:
            rec["seconds"] = round(time.time() - t0, 1)
            self.save()
        return rec

    def finish(self) -> None:
        self.manifest.update({"status": "ok", "finished": datetime.now().isoformat(timespec="seconds")})
        self.save()
        LATEST_RUN.write_text(str(self.dir), encoding="utf-8")


def resolve_change_table(path: str) -> Path:
    """--reuse-change-table PATH -> the cod_change_master.parquet to read. PATH may be the .parquet, the .csv next to
    it, or the folder holding them. The steps read the parquet (and cod_change_runlog.csv from the same folder)."""
    p = Path(path)
    if not p.is_absolute():
        p = BASE_DIR / p
    if p.is_dir():
        p = p / "cod_change_master.parquet"
    elif p.suffix.lower() == ".csv":
        p = p.with_suffix(".parquet")
    if not p.exists():
        raise FileNotFoundError(f"change table not found: {p} (the parquet must exist next to the csv)")
    return p


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fund", default="", help="CBPF PoolfundCodeAbbrv, e.g. MLI86 (default: all funds)")
    ap.add_argument("--iso3", nargs="*", default=[], help="map only these countries in step 5, e.g. MLI AFG")
    ap.add_argument("--refresh-pcodes", action="store_true", help="re-download COD P-codes from source.coop")
    ap.add_argument("--reuse-change-table", nargs="?", const="newest", default=None, metavar="PATH",
                    help="step 3c: do NOT build the COD change table. Without PATH: the newest output/cod_change_<ts>/; "
                         "with PATH: that cod_change_master.csv / .parquet or its folder, e.g. an earlier run's "
                         "<run>/cod_change/ (default: build it for the OneGMS countries, or only the --iso3 ones, "
                         "into <run>/cod_change/)")
    ap.add_argument("--only-compare-with-latest", type=int, choices=[0, 1], default=1,
                    help="change table build: 1 (default) every version -> latest only (fastest); "
                         "0 every older version -> every newer version")
    ap.add_argument("--change-all-countries", action="store_true",
                    help="change table build: every COD country on source.coop (default: only countries in OneGMS)")
    ap.add_argument("--change-workers", type=int, default=4, help="change table build: countries in parallel")
    ap.add_argument("--no-download-pcodes", action="store_true",
                    help="never download P-codes from source.coop (a version/level the change table lacks stays missing)")
    ap.add_argument("--publish-db", action="store_true",
                    help="after a successful run, load it into the app database "
                         "(app/backend: flask cod ingest-run, using app/backend/.venv and app/backend/.env)")
    args = ap.parse_args()
    vt.PCODE_CACHE_ONLY = args.no_download_pcodes

    run = Run(args)
    print(f"Run folder: {run.dir}")
    s: dict = {}  # data passed between steps

    def extract_onegms():
        out = run.path("raw/onegms_locations.csv")
        vt.fetch_onegms(args.fund, out)
        s["og_raw"] = read_csv(out)
        return {"rows": len(s["og_raw"]), "output": str(out)}

    def extract_cod_versions():
        s["versions"] = hdx.build(raw_dir=run.dir / "raw")
        hdx.report(s["versions"])
        out = write_csv(s["versions"], run.path("staged/cod_versions.csv"))
        return {"rows": len(s["versions"]), "countries": int(s["versions"]["iso3"].nunique()),
                "rows_with_issue": int((s["versions"]["issue"] != "").sum()), "output": str(out)}

    def stage_onegms():
        s["levels"] = vt.add_level_columns(s["og_raw"])
        out = write_csv(s["levels"], run.path("staged/onegms_locations_levels.csv"))
        s["og"] = vt.load_onegms(out)
        no_iso = int((s["og"]["_iso3"] == "").sum())
        if no_iso:
            print(f"WARNING: {no_iso} rows have no ISO3 in CHFProjectCode")
        return {"rows": len(s["og"]), "rows_without_iso3": no_iso,
                "rows_without_pcode": int(s["og"]["OneGMS_PCode"].fillna("").eq("").sum()), "output": str(out)}

    def distinct_locations():
        out_df = distinct.distinct_locations(s["levels"])
        s["dist"] = out_df
        out = write_csv(out_df, run.path("curated/onegms_distinct_locations.csv"))
        print(f"  {len(s['levels']):,} rows -> {len(out_df):,} distinct locations")
        return {"rows_in": len(s["levels"]), "rows": len(out_df),
                "fund_templates": int(out_df[["PooledFundId", "LocationMappedCode"]].drop_duplicates().shape[0]),
                "rows_per_admin_level": out_df["adminLevel"].replace("", "none").value_counts().sort_index().to_dict(),
                "output": str(out)}

    def stage_pcodes():
        gp = pd.read_csv(run.path("raw/global_pcodes.csv.gz"), dtype=str, keep_default_na=False, encoding="utf-8-sig")
        derived = vt.derive_pcodes(s["change_master"], gp)
        iso3s = sorted(set(s["versions"]["iso3"]) - {""})  # every country in cod_versions.csv, not only OneGMS ones
        s["pcodes"], src = vt.collect_pcodes(iso3s, derived, s["versions"], args.refresh_pcodes, args.no_download_pcodes)
        out = write_csv(s["pcodes"], run.path("staged/cod_pcodes.csv"))
        by = {k: sorted(i for i, v in src.items() if v.startswith(k)) for k in ("cache", "change table", "source.coop")}
        for k, v in by.items():
            print(f"  {k}: {len(v)} countries {v}")
        return {"rows": len(s["pcodes"]), "countries": len(src), "change_table": str(s["change_master"]),
                "downloaded_from_source_coop": {i: v for i, v in src.items() if v.startswith("source.coop")},
                "from_change_table": by["change table"], "from_cache": by["cache"], "output": str(out)}

    def version_table():
        iso3s = sorted(set(s["og"]["_iso3"]) - {""})
        cod = s["versions"][s["versions"]["iso3"].isin(iso3s)]
        s["vtab"] = vt.build_table(s["og"], cod, lambda iso: s["pcodes"][s["pcodes"]["iso3"] == iso])
        out = write_csv(s["vtab"], run.path("curated/location_master_year_cod_versions.csv"))
        print(s["vtab"]["Mapping status"].value_counts().to_string())
        return {"rows": len(s["vtab"]), "mapping_status": s["vtab"]["Mapping status"].value_counts().to_dict(),
                "low_match_warnings": int(s["vtab"]["note"].fillna("").str.contains("WARNING").sum()),
                "output": str(out)}

    def map_to_latest():
        if not s["change_master"].exists():
            raise FileNotFoundError(f"change table missing: {s['change_master']} (run build_cod_change_master_v2.py)")
        vtab = s["vtab"].astype(str).replace({"nan": ""})
        dist = s["dist"]
        iso3s = [i.upper() for i in args.iso3] or sorted(set(dist["ISO3"]) - {""})
        # a) map the distinct locations (COD_SourceVersion = final_cod_version)
        parts, splits = [], {}
        for iso in iso3s:
            print(f"  {iso} ...")
            part = mp.map_distinct(dist, vtab, s["versions"], iso, change_master=s["change_master"],
                                   pcodes=s["pcodes"][s["pcodes"]["iso3"] == iso])
            if not part.empty:
                # splits: place the location in the new unit its map point falls in (resolve_splits.py)
                part, facts = rs.resolve(part, iso, str(part["COD_LatestVersion"].iloc[0]), raw_dir=run.path("raw"))
                if facts:
                    splits[iso] = facts
                    print(f"    splits: {facts['methods']}")
            parts.append(part)
        dist_mapped = pd.concat(parts) if parts else dist.reindex(columns=list(dist.columns) + mp.MAP_COLUMNS).iloc[0:0]
        # the distinct file keeps every location; countries not mapped (--iso3) have empty COD_* columns
        rest = dist[~dist["ISO3"].isin(iso3s)].reindex(columns=list(dist.columns) + mp.MAP_COLUMNS)
        dist_all = pd.concat([dist_mapped, rest]).sort_index()
        dist_out = write_csv(dist_all, run.path("curated/onegms_distinct_locations.csv"))
        # b) every OneGMS row looks its distinct location up
        out_df = mp.lookup_to_rows(s["levels"], dist_mapped)
        s["mapped"] = out_df
        out = write_csv(out_df, run.path("curated/onegms_cod_mapped.csv"))
        mp.print_summary(out_df)
        d_review = dist_mapped["COD_ManualReview"].fillna("")
        review = out_df["COD_ManualReview"].fillna("")
        return {"distinct_rows": len(dist_mapped), "distinct_manual_review": int((d_review != "").sum()),
                "rows": len(out_df), "countries": iso3s, "rows_manual_review": int((review != "").sum()),
                "splits_by_point": splits, "output_distinct": str(dist_out), "output": str(out)}

    run.step("1 extract OneGMS (CBPF API)", extract_onegms)
    run.step("2 extract COD versions (HDX)", extract_cod_versions)
    run.step("3 stage OneGMS (admin level + P-code)", stage_onegms)
    run.step("3b distinct OneGMS locations (baseline P-codes)", distinct_locations)
    def change_table():
        if args.reuse_change_table:
            cm = mp.CHANGE_MASTER if args.reuse_change_table == "newest" else resolve_change_table(args.reuse_change_table)
            s["change_master"] = cm
            info = cm.parent / "run_info.json"
            mode = json.loads(info.read_text(encoding="utf-8")).get("only_compare_with_latest") if info.exists() else None
            print(f"  using existing {cm} (only_compare_with_latest: {mode if mode is not None else 'not recorded'})")
            return {"built": False, "change_table": file_info(cm), "only_compare_with_latest": mode}
        # default: only the countries that occur in OneGMS; --iso3 narrows it; --change-all-countries = every COD country
        if args.change_all_countries:
            iso3s = [i.lower() for i in args.iso3]  # empty = every country on source.coop COD-AB
        else:
            iso3s = [i.lower() for i in args.iso3] or sorted(i.lower() for i in set(s["og"]["_iso3"]) - {""})
        out_dir = run.path("cod_change")
        cmd = [sys.executable, str(Path(__file__).resolve().parent / "build_cod_change_master_v2.py"),
               "--out-dir", str(out_dir), "--only-compare-with-latest", str(args.only_compare_with_latest),
               "--workers", str(args.change_workers)] + (["--countries", *iso3s] if iso3s else [])
        print("  " + " ".join(cmd[1:]))
        subprocess.run(cmd, check=True)
        s["change_master"] = out_dir / "cod_change_master.parquet"
        if not s["change_master"].exists():
            raise FileNotFoundError(f"change table was not written: {s['change_master']}")
        log = read_csv(out_dir / "cod_change_runlog.csv")
        return {"built": True, "countries": iso3s or "ALL", "only_compare_with_latest": args.only_compare_with_latest,
                "runlog_status": log["status"].value_counts().to_dict(), "change_table": file_info(s["change_master"])}

    run.step("3c COD change table (existing or built)", change_table)
    run.manifest["sources"]["change_table"] = file_info(s["change_master"])
    run.step("4 stage COD P-codes (change table + HDX; source.coop only for gaps)", stage_pcodes)
    run.step("5 candidate + final COD version", version_table)
    def add_jiaf_severity():
        hpc = jiaf.download_hpc(run.path("raw/hpc.csv"))
        lookup = jiaf.hpc_lookup(hpc)
        out_df = jiaf.add_jiaf(s["mapped"], lookup)
        out = write_csv(out_df, run.path("curated/onegms_cod_mapped_JIAF.csv"))
        n = int((out_df["Pcode_JIAF"] != "").sum())
        print(f"  {n} of {len(out_df)} rows got a JIAF severity")
        return {"rows": len(out_df), "rows_with_jiaf": n, "hpc_pcodes": len(lookup), "hpc_source": jiaf.HPC_URL,
                "output": str(out)}

    run.step("6 map distinct locations to latest COD + look up every OneGMS row", map_to_latest)
    run.step("7 add JIAF severity (HPC)", add_jiaf_severity)
    run.finish()
    print(f"\nDone: {run.dir}")
    if args.publish_db:
        publish_db(run.dir)


def publish_db(run_dir: Path) -> None:
    """Ingest the run with the web app's CLI. The app has its own venv (no geopandas there, no DB driver here)."""
    backend = BASE_DIR / "app" / "backend"
    py = backend / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if not py.exists():
        print(f"--publish-db: {py} not found; set up app/backend first (see app/README.md)")
        return
    print("\nLoading the run into the app database ...")
    subprocess.run([str(py), "-m", "flask", "--app", "app", "cod", "ingest-run", str(run_dir)],
                   cwd=backend, check=True)


if __name__ == "__main__":
    main()
