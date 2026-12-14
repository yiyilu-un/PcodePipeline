"""
OneGMS -> COD pipeline. Results go straight into the database of the app (app/backend, settings in app/backend/.env).

    python scripts/run_pipeline.py                 # all funds, all countries -> database
    python scripts/run_pipeline.py --fund MLI86    # one fund (CBPF PoolfundCodeAbbrv)
    python scripts/run_pipeline.py --iso3 MLI      # map only these countries in step 6 (test)
    python scripts/run_pipeline.py --dry-run       # compute only: nothing is written to the database (implies --write-csv)
    python scripts/run_pipeline.py --write-csv     # also write the staged/ and curated/ CSV files, to look at them
    python scripts/run_pipeline.py --keep-files    # keep the run folder (downloads, change table) under output/runs/
    python scripts/run_pipeline.py --no-download-pcodes   # never download P-codes from source.coop
    python scripts/run_pipeline.py --cod-from-run 20261207_100939   # COD version files from that run, not from HDX
    python scripts/run_pipeline.py --only-compare-with-latest 0   # change table (step 3c): every older -> newer pair
                                                                  # (default 1: every version -> latest only)
    python scripts/run_pipeline.py --reuse-change-table   # skip building: use the newest output/cod_change_<ts>/
    python scripts/run_pipeline.py --reuse-change-table output/runs/<ts>/cod_change   # ... or this one (folder, .csv or .parquet)

Where things go:
    database   the run and its steps (pcodeppl_runs), kept up to date while the run goes on;
               at the end (step 8), in ONE transaction: the OneGMS master table (pcodeppl_onegms_locations, SCD2),
               distinct locations and their mapping (pcodeppl_onegms_location_master, SCD2), COD version per template
               (pcodeppl_run_template_versions), COD versions / P-codes / change table (pcodeppl_cod_*), HPC severity
               (pcodeppl_hpc, SCD2) and the counts of what changed since the previous run.
               A failure rolls the whole step back; the run then shows status failed.
    run folder   downloads and files the steps read from disk. A temporary folder, deleted at the end (also when the
                 run fails): the database is the only store. With --keep-files, --write-csv or --dry-run it is
                 output/runs/<YYYYMMDD_HHMMSS>/ and stays:
        raw/            data exactly as downloaded (onegms_locations.csv, global_pcodes.csv.gz,
                        global_admin_boundaries_metadata_historic.csv, hpc.csv) and cod_boundaries/ (split resolution)
        cod_change/     the COD change table, when step 3c builds it (build_cod_change_master_v2.py)
        manifest.json   inputs, parameters, git commit, rows and time per step, status (the same as in the database)
        staged/, curated/   only with --write-csv / --dry-run: the tables as CSV, as earlier pipeline versions wrote them
                            (staged/onegms_locations_levels.csv, cod_versions.csv, cod_pcodes.csv;
                             curated/onegms_distinct_locations.csv, location_master_year_cod_versions.csv,
                             onegms_cod_mapped.csv, onegms_cod_mapped_JIAF.csv)

Change table (step 3c): for the OneGMS countries (--iso3 limits it), one topo-tools comparison per country, level and
version pair. A pair is computed once and kept in pcodeppl_cod_change_pairs / pcodeppl_cod_changes: a run computes
only the pairs whose two COD files (sha256) it has not seen with the same thresholds and topo-tools version (e.g. after
a new COD version), stores them at once, and reads its whole change table from the database. With
--reuse-change-table [PATH] the newest output/cod_change_<ts>/ (or PATH) is used and its pairs are stored, which also
fills the database from an earlier build.

Inputs that are not downloaded each run:
    P-codes       the old versions stored in pcodeppl_cod_pcode_master; for a country that has none there: the change
                  table (older versions) + raw/global_pcodes.csv.gz (latest version), and where those lack a
                  version/admin level the country's history is loaded from source.coop into pcodeppl_cod_pcode_master
                  (--refresh-pcodes: every country again)
"""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import platform
import shutil
import subprocess
import sys
import tempfile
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
TAU_MATCH, TAU_SAME = 0.8, 0.98   # change table thresholds, passed to the builder; part of a stored pair's key
LATEST_RUN = BASE_DIR / "output" / "latest_run.txt"
BACKEND_DIR = BASE_DIR / "app" / "backend"


def read_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")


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


def connect_db():
    """The app's RunRecorder (app/backend/cod_app/modules/runs/publish.py); fails before any work is done when the
    database cannot be reached or is not migrated."""
    sys.path.insert(0, str(BACKEND_DIR))
    try:
        from cod_app.modules.runs.publish import RunRecorder
    except ImportError as e:
        raise SystemExit(f"Cannot import the app ({e}). Install the database packages into this venv:\n"
                         f"  pip install -r {BASE_DIR / 'scripts' / 'requirements.txt'}\n"
                         "or run with --dry-run.")
    return RunRecorder()


class Run:
    """The run folder and its manifest. The manifest is saved after every step, to manifest.json and (unless
    --dry-run) to the database. The folder is temporary unless it is kept (--keep-files, --write-csv, --dry-run)."""

    def __init__(self, args: argparse.Namespace, recorder):
        self.id = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.write_csv = args.write_csv or args.dry_run
        self.keep = self.write_csv or args.keep_files
        self.dir = RUNS_DIR / self.id if self.keep else Path(tempfile.mkdtemp(prefix=f"cod_pipeline_{self.id}_"))
        self.recorder = recorder
        (self.dir / "raw").mkdir(parents=True, exist_ok=True)
        self.manifest = {
            "run_id": self.id, "status": "running", "started": datetime.now().isoformat(timespec="seconds"),
            "finished": None, "parameters": vars(args), "git_commit": git_commit(),
            "python": platform.python_version(),
            "sources": {
                "onegms": f"{vt.API_URL} SPCode=LOCATIONS_OneGMS_v2 fund={args.fund or 'ALL'}",
                "cod_versions": f"HDX files of run {args.cod_from_run}" if args.cod_from_run
                else "pcodeppl_cod_versions (legacy COD, frozen)",
                "change_table": file_info(mp.CHANGE_MASTER),
                "pcodes": "pcodeppl_cod_pcode_master (old versions); change table + global_pcodes where it has none",
            },
            "steps": [],
        }
        self.save()

    def path(self, rel: str) -> Path:
        return self.dir / rel

    def csv(self, df: pd.DataFrame, rel: str) -> dict:
        """Write df to <run>/rel only with --write-csv / --dry-run; returns {"output": path} for the step record."""
        if not self.write_csv:
            return {}
        path = self.path(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(path, index=False, encoding="utf-8-sig")
        return {"output": str(path)}

    def save(self) -> None:
        (self.dir / "manifest.json").write_text(json.dumps(self.manifest, indent=2, default=str), encoding="utf-8")
        if self.recorder:   # a temporary folder is not recorded: it is gone after the run
            self.recorder.save(self.manifest, self.dir if self.keep else None)

    def step(self, name: str, fn):
        """Run fn() -> dict of facts (rows, outputs, ...); record time and status. A failure stops the run."""
        print(f"\n=== {name} ===")
        rec = {"step": name, "status": "running"}
        self.manifest["steps"].append(rec)
        self.save()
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
        if self.write_csv:
            LATEST_RUN.write_text(str(self.dir), encoding="utf-8")

    def cleanup(self) -> None:
        if not self.keep:
            shutil.rmtree(self.dir, ignore_errors=True)


def write_change_table(table: pd.DataFrame, path: Path) -> None:
    """The change table in the builder's parquet layout, as the later steps read it (duckdb read_parquet)."""
    import duckdb
    con = duckdb.connect()
    con.register("t", table)
    text = ", ".join(f"CAST({c} AS VARCHAR) AS {c}" for c in (
        "iso3", "old_version", "new_version", "comparison_type", "old_valid_on", "new_valid_on", "old_code", "old_name",
        "new_code", "new_name", "relationship_class", "match_method"))
    con.sql(f"""COPY (SELECT {text}, CAST(adm_level AS INTEGER) AS adm_level, CAST(a_in_b AS DOUBLE) AS a_in_b,
                       CAST(b_in_a AS DOUBLE) AS b_in_a, CAST(similarity AS DOUBLE) AS similarity FROM t)
                TO '{path.as_posix()}' (FORMAT parquet)""")
    con.close()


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
    ap.add_argument("--iso3", nargs="*", default=[], help="map only these countries in step 6, e.g. MLI AFG")
    ap.add_argument("--refresh-pcodes", action="store_true",
                    help="load the old COD versions of every country from source.coop into the database again")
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
    ap.add_argument("--cod-from-run", default=None, metavar="RUN_ID",
                    help="step 2: do not download the two HDX COD files; copy them from output/runs/<RUN_ID>/raw/ "
                         "(a run made with --keep-files)")
    ap.add_argument("--no-download-pcodes", action="store_true",
                    help="never download P-codes from source.coop (a version/level that neither the database nor the "
                         "change table has stays missing)")
    ap.add_argument("--dry-run", action="store_true",
                    help="compute only: write nothing to the database; the tables go to staged/ and curated/ as CSV")
    ap.add_argument("--write-csv", action="store_true",
                    help="also write the staged/ and curated/ CSV files (for looking at them; the database is the record)")
    ap.add_argument("--keep-files", action="store_true",
                    help="keep the run folder under output/runs/ (default: a temporary folder, deleted at the end)")
    args = ap.parse_args()
    vt.NO_PCODE_DOWNLOAD = args.no_download_pcodes

    if args.cod_from_run:
        for name in (hdx.LATEST_FILE, hdx.HISTORIC_FILE):
            if not (RUNS_DIR / args.cod_from_run / "raw" / name).is_file():
                ap.error(f"--cod-from-run: {RUNS_DIR / args.cod_from_run / 'raw' / name} not found")
    recorder = None if args.dry_run else connect_db()
    run = Run(args, recorder)
    print(f"Run {run.id}: folder {run.dir}" + ("" if run.keep else " (temporary)")
          + (" (dry run: nothing is written to the database)" if args.dry_run else ""))
    s: dict = {}  # data passed between steps

    def extract_onegms():
        out = run.path("raw/onegms_locations.csv")
        vt.fetch_onegms(args.fund, out)
        s["og_raw"] = read_csv(out)
        return {"rows": len(s["og_raw"]), "download": str(out)}

    def extract_cod_versions():
        # the legacy COD (old P-codes, v01, v02, ...) is frozen: HDX publishes only the new format. Its version table
        # is in the database (flask cod freeze-legacy-cod); --cod-from-run reads the HDX files of an earlier run.
        if args.cod_from_run:
            s["versions"] = hdx.build(raw_dir=run.dir / "raw", from_dir=RUNS_DIR / args.cod_from_run / "raw")
        elif recorder:
            s["versions"] = recorder.cod_versions()
            if s["versions"].empty:
                raise SystemExit("The database has no legacy COD versions. Load them once (in app/backend):\n"
                                 "  flask --app app cod freeze-legacy-cod <folder with the last old-format HDX files>")
            print(f"  legacy COD versions from the database")
        else:
            raise SystemExit("--dry-run needs --cod-from-run <run_id>: the legacy COD versions come from the database "
                             "or from the HDX files of an earlier run")
        hdx.report(s["versions"])
        return {"rows": len(s["versions"]), "countries": int(s["versions"]["iso3"].nunique()),
                "rows_with_issue": int((s["versions"]["issue"] != "").sum()),
                **run.csv(s["versions"], "staged/cod_versions.csv")}

    def stage_onegms():
        s["levels"] = vt.add_level_columns(s["og_raw"])
        s["og"] = vt.prepare_onegms(s["levels"])
        no_iso = int((s["og"]["_iso3"].fillna("") == "").sum())
        if no_iso:
            print(f"WARNING: {no_iso} rows have no ISO3 in CHFProjectCode")
        return {"rows": len(s["og"]), "rows_without_iso3": no_iso,
                "rows_without_pcode": int(s["og"]["OneGMS_PCode"].fillna("").eq("").sum()),
                **run.csv(s["levels"], "staged/onegms_locations_levels.csv")}

    def distinct_locations():
        out_df = distinct.distinct_locations(s["levels"])
        s["dist"] = out_df
        print(f"  {len(s['levels']):,} rows -> {len(out_df):,} distinct locations")
        return {"rows_in": len(s["levels"]), "rows": len(out_df),
                "fund_templates": int(out_df[["PooledFundId", "LocationMappedCode"]].drop_duplicates().shape[0]),
                "rows_per_admin_level": out_df["adminLevel"].replace("", "none").value_counts().sort_index().to_dict()}

    def change_table():
        if args.reuse_change_table:
            cm = mp.CHANGE_MASTER if args.reuse_change_table == "newest" else resolve_change_table(args.reuse_change_table)
            s["change_master"] = cm
            info = cm.parent / "run_info.json"
            mode = json.loads(info.read_text(encoding="utf-8")).get("only_compare_with_latest") if info.exists() else None
            print(f"  using existing {cm} (only_compare_with_latest: {mode if mode is not None else 'not recorded'})")
            facts = {"built": False, "change_table": file_info(cm), "only_compare_with_latest": mode}
            if recorder:   # keep its pairs: later runs reuse them instead of computing them
                stored = recorder.store_change_folder(cm.parent)
                s["change_pair_ids"] = stored["pair_ids"]
                facts.update({"pairs_planned": len(stored["pair_ids"]), "pairs_computed": 0,
                              "pairs_stored_now": stored["pairs_added"],
                              **{k: stored[k] for k in ("tau_match", "tau_same", "topo_tools_version")}})
            return facts
        # default: only the countries that occur in OneGMS; --iso3 narrows it; --change-all-countries = every COD country
        if args.change_all_countries:
            iso3s = [i.lower() for i in args.iso3]  # empty = every country on source.coop COD-AB
        else:
            iso3s = [i.lower() for i in args.iso3] or sorted(i.lower() for i in set(s["og"]["_iso3"].dropna()) - {""})
        out_dir = run.path("cod_change")
        out_dir.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, str(Path(__file__).resolve().parent / "build_cod_change_master_v2.py"),
               "--out-dir", str(out_dir), "--only-compare-with-latest", str(args.only_compare_with_latest),
               "--workers", str(args.change_workers), "--tau-match", str(TAU_MATCH), "--tau-same", str(TAU_SAME)] \
            + (["--countries", *iso3s] if iso3s else [])
        tt = importlib.metadata.version("topo-tools")
        settings = {"tau_match": TAU_MATCH, "tau_same": TAU_SAME, "topo_tools_version": tt}
        if recorder:   # the pairs computed before are not computed again
            known = recorder.change_pair_keys(TAU_MATCH, TAU_SAME, tt, iso3s or None)
            (out_dir / "known_pairs.json").write_text(json.dumps(known), encoding="utf-8")
            cmd += ["--known-pairs", str(out_dir / "known_pairs.json")]
            print(f"  {len(known)} pairs in the database")
        print("  " + " ".join(cmd[1:]))
        subprocess.run(cmd, check=True)
        log = read_csv(out_dir / "cod_change_runlog.csv")
        facts = {"built": True, "countries": iso3s or "ALL", "only_compare_with_latest": args.only_compare_with_latest,
                 "runlog_status": log["status"].value_counts().to_dict(), **settings}
        if not recorder:   # dry run: the builder's own table
            s["change_master"] = out_dir / "cod_change_master.parquet"
            if not s["change_master"].exists():
                raise FileNotFoundError(f"change table was not written: {s['change_master']}")
            return {**facts, "change_table": file_info(s["change_master"])}
        # store what was computed now (committed at once), then read the run's whole change table back
        stored = recorder.store_change_folder(out_dir)
        s["change_pair_ids"] = stored["pair_ids"]
        table = recorder.change_rows(stored["pair_ids"])
        s["change_master"] = out_dir / "run_change_table.parquet"
        write_change_table(table, s["change_master"])
        print(f"  {len(stored['pair_ids'])} pairs, {stored['pairs_added']} computed now, {len(table):,} rows")
        return {**facts, "pairs_planned": len(stored["pair_ids"]), "pairs_computed": stored["pairs_added"],
                "pairs_from_database": int((log["status"] == "stored").sum()), "rows": len(table),
                "change_table": file_info(s["change_master"])}

    def stage_pcodes():
        # old-format HDX P-codes only with --cod-from-run; otherwise they are in the database (HDX_LEGACY)
        gp_file = run.path("raw/global_pcodes.csv.gz")
        s["global_pcodes"] = gp = read_csv(gp_file) if gp_file.exists() else None
        derived = vt.derive_pcodes(s["change_master"], gp)
        iso3s = sorted(set(s["versions"]["iso3"]) - {""})  # every country in the COD version table, not only OneGMS ones
        stored, loaded = None, {}
        if recorder:
            # the old versions are kept in pcodeppl_cod_pcode_master; a country that needs them and has none there
            # is loaded from source.coop first
            stored = recorder.history_pcodes(iso3s)
            have = set(stored["iso3"])
            need = iso3s if args.refresh_pcodes else [
                i for i in iso3s if i not in have and vt.pcode_gaps(i, derived[derived["iso3"] == i], s["versions"])]
            if need and not args.no_download_pcodes:
                print(f"  loading the old versions of {len(need)} countries into the database: {need}")
                loaded = recorder.load_pcode_history(need, refresh=args.refresh_pcodes)
                stored = recorder.history_pcodes(iso3s)
        s["pcodes"], src = vt.collect_pcodes(iso3s, derived, s["versions"], stored=stored,
                                             no_download=args.no_download_pcodes or recorder is not None,
                                             download_all=args.refresh_pcodes and recorder is None)
        by = {k: sorted(i for i, v in src.items() if v.startswith(k)) for k in ("database", "change table", "source.coop")}
        for k, v in by.items():
            print(f"  {k}: {len(v)} countries {v}")
        return {"rows": len(s["pcodes"]), "countries": len(src), "change_table": str(s["change_master"]),
                "downloaded_from_source_coop": {i: v for i, v in src.items() if v.startswith("source.coop")},
                "from_change_table": by["change table"], "from_database": by["database"],
                **({"loaded_into_database": loaded} if loaded else {}),
                **run.csv(s["pcodes"], "staged/cod_pcodes.csv")}

    def version_table():
        iso3s = sorted(set(s["og"]["_iso3"].dropna()) - {""})
        cod = s["versions"][s["versions"]["iso3"].isin(iso3s)]
        s["vtab"] = vt.build_table(s["og"], cod, lambda iso: s["pcodes"][s["pcodes"]["iso3"] == iso])
        print(s["vtab"]["Mapping status"].value_counts().to_string())
        return {"rows": len(s["vtab"]), "mapping_status": s["vtab"]["Mapping status"].value_counts().to_dict(),
                "low_match_warnings": int(s["vtab"]["note"].fillna("").str.contains("WARNING").sum()),
                **run.csv(s["vtab"], "curated/location_master_year_cod_versions.csv")}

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
        # every location is kept; countries not mapped (--iso3) have empty COD_* columns
        rest = dist[~dist["ISO3"].isin(iso3s)].reindex(columns=list(dist.columns) + mp.MAP_COLUMNS)
        s["dist_all"] = pd.concat([dist_mapped, rest]).sort_index()
        # b) every OneGMS row looks its distinct location up
        out_df = mp.lookup_to_rows(s["levels"], dist_mapped)
        s["mapped"] = out_df
        mp.print_summary(out_df)
        d_review = dist_mapped["COD_ManualReview"].fillna("")
        review = out_df["COD_ManualReview"].fillna("")
        out_d = run.csv(s["dist_all"], "curated/onegms_distinct_locations.csv")
        out_m = run.csv(out_df, "curated/onegms_cod_mapped.csv")
        return {"distinct_rows": len(dist_mapped), "distinct_manual_review": int((d_review != "").sum()),
                "rows": len(out_df), "countries": iso3s, "rows_manual_review": int((review != "").sum()),
                "splits_by_point": splits,
                **({"output_distinct": out_d["output"], "output": out_m["output"]} if out_d else {})}

    def add_jiaf_severity():
        path = jiaf.download_hpc(run.path("raw/hpc.csv"))
        s["hpc"] = read_csv(path)
        lookup = jiaf.hpc_lookup(path)
        out_df = jiaf.add_jiaf(s["mapped"], lookup)
        n = int((out_df["Pcode_JIAF"] != "").sum())
        print(f"  {n} of {len(out_df)} rows got a JIAF severity")
        return {"rows": len(out_df), "rows_with_jiaf": n, "hpc_rows": len(s["hpc"]), "hpc_pcodes": len(lookup),
                "hpc_source": jiaf.HPC_URL, **run.csv(out_df, "curated/onegms_cod_mapped_JIAF.csv")}

    def publish():
        from cod_app.modules.runs.ingest import RunFrames
        frames = RunFrames(dist=s["dist_all"], levels=s["levels"], mapped=s["mapped"], versions=s["versions"],
                           change_pair_ids=s.get("change_pair_ids"),
                           template_versions=s["vtab"], hpc=s["hpc"])
        summary = recorder.publish(run.manifest, run.dir if run.keep else None, frames)
        for k, v in summary.items():
            print(f"  {k:>20}: {v}")
        return {k: v for k, v in summary.items() if k != "run_id"}

    try:
        run.step("1 extract OneGMS (CBPF API)", extract_onegms)
        run.step("2 legacy COD versions (database)", extract_cod_versions)
        run.step("3 stage OneGMS (admin level + P-code)", stage_onegms)
        run.step("3b distinct OneGMS locations (baseline P-codes)", distinct_locations)
        run.step("3c COD change table (existing or built)", change_table)
        run.manifest["sources"]["change_table"] = file_info(s["change_master"])
        run.step("4 stage COD P-codes (database; change table + HDX where it has none)", stage_pcodes)
        run.step("5 candidate + final COD version", version_table)
        run.step("6 map distinct locations to latest COD + look up every OneGMS row", map_to_latest)
        run.step("7 add JIAF severity (HPC)", add_jiaf_severity)
        if recorder:
            run.step("8 write the run to the database", publish)
        run.finish()
    finally:
        run.cleanup()
    print(f"\nDone: run {run.id}" + ("" if recorder else f" (dry run; CSV files in {run.dir})"))


if __name__ == "__main__":
    main()
