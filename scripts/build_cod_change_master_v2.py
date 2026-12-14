"""
Build a global old-to-new P-code mapping table from COD-AB versions.

Data source (unofficial mirror of the COD-AB ArcGIS server, layout may change):
    https://source.coop/hdx/cod-ab/matched/<iso3>/<version>/<iso3>_admin<N>/<iso3>_admin<N>.parquet

For every country and every admin level it runs `topo-tools change` on (--only-compare-with-latest):
    1 (default) every version -> latest only: v01->latest, v02->latest, ...        comparison_type to_latest
    0           every older -> every newer version: v01->v02, v01->v03, ..., v01->latest, v02->v03, ...
                comparison_type adjacent (next version), non_adjacent (a later vNN), to_latest (latest)
The vNN that 'latest' is a copy of (from output/cod_versions_sourcecoop.csv) is never compared with latest.
Other pairs whose parquet files are byte-identical (same sha256 in versions.json) are
not run; a pair is skipped and logged when a level exists in only one version.

Outputs go to a NEW timestamped folder  output/cod_change_YYYYMMDD_HHMMSS/ :
    cod_change_master.csv             - appended to after EVERY finished pair (usable while running)
    cod_change_runlog.csv             - appended to after every pair: status and class counts
    cod_change_master.parquet         - written once at the end (same rows, sorted)
    parts/                            - one small parquet per pair (lets an interrupted run resume)
    run_info.json                     - thresholds, versions, start/end time

--known-pairs FILE (run_pipeline.py: the pairs already in the database) lists pairs that need not be computed again:
a pair whose two parquet files have the same sha256 as a known pair is logged as "stored" and not run. The result of
a pair depends only on the two files, the thresholds and the topo-tools version, which the caller matches.

The relationships are CANDIDATE mappings produced with default thresholds;
they are not results validated by the COD team.

Usage:
    python scripts/build_cod_change_master_v2.py --countries afg
    python scripts/build_cod_change_master_v2.py --workers 6          # all countries
    python scripts/build_cod_change_master_v2.py --out-dir output/cod_change_20261113_134500
                                                                      # resume an interrupted run
    python scripts/build_cod_change_master_v2.py --tau-match 0.6      # other thresholds (new folder)
    python scripts/build_cod_change_master_v2.py --countries afg --only-compare-with-latest 0   # all version pairs
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import threading
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from importlib.metadata import version as pkg_version
from pathlib import Path

import duckdb

BASE_DIR = Path(__file__).resolve().parent.parent
OUTPUT_ROOT = BASE_DIR / "output"
# Set in main(): a fresh timestamped folder per run (or the folder given by --out-dir).
OUT_DIR = OUTPUT_ROOT / "cod_change"
PARTS_DIR = OUT_DIR / "parts"

BUCKET_URL = "https://data.source.coop/hdx"
DATA_URL = f"{BUCKET_URL}/cod-ab/matched"
PREFIX = "cod-ab/matched/"
S3_NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"

KEY_RE = re.compile(
    r"^cod-ab/matched/(?P<iso>[a-z]{3})/(?P<ver>v\d+|latest)/"
    r"(?P=iso)_admin(?P<lvl>\d+)/(?P=iso)_admin(?P=lvl)\.parquet$"
)

RUNLOG_FIELDS = [
    "iso3", "adm_level", "old_version", "new_version", "comparison_type",
    "status", "detail", "n_rows", "unchanged", "renamed", "modified",
    "relocated", "split", "merge", "complex", "created", "removed",
    "seconds", "old_sha256", "new_sha256",
]
CLASSES = RUNLOG_FIELDS[8:17]
# (iso3, adm_level, old_version, new_version, old_sha256, new_sha256) already computed elsewhere (--known-pairs)
KNOWN: set[tuple] = set()


# ------------------------------------------------------------------
# Discovery
# ------------------------------------------------------------------

def http_get(url: str, retries: int = 3) -> bytes:
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                return r.read()
        except Exception:
            if attempt == retries - 1:
                raise
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("unreachable")


def list_matched_parquets(prefix: str = PREFIX) -> list[str]:
    """List all object keys under prefix (S3 ListObjectsV2, paginated)."""
    keys, token = [], None
    while True:
        q = {"list-type": "2", "prefix": prefix}
        if token:
            q["continuation-token"] = token
        root = ET.fromstring(http_get(f"{BUCKET_URL}/?{urllib.parse.urlencode(q)}"))
        keys += [k.text for k in root.iter(f"{S3_NS}Key")]
        trunc = root.find(f"{S3_NS}IsTruncated")
        if trunc is None or trunc.text != "true":
            return keys
        token = root.find(f"{S3_NS}NextContinuationToken").text


def version_sort_key(v: str) -> int:
    return 10**6 if v == "latest" else int(v[1:])


@dataclass
class Layer:
    iso: str
    ver: str
    lvl: int

    @property
    def url(self) -> str:
        n = f"{self.iso}_admin{self.lvl}"
        return f"{DATA_URL}/{self.iso}/{self.ver}/{n}/{n}.parquet"

    @property
    def versions_json_url(self) -> str:
        n = f"{self.iso}_admin{self.lvl}"
        return f"{DATA_URL}/{self.iso}/{self.ver}/{n}/versions.json"


@dataclass
class Country:
    iso: str
    layers: dict[tuple[str, int], Layer] = field(default_factory=dict)

    @property
    def versions(self) -> list[str]:
        return sorted({v for v, _ in self.layers}, key=version_sort_key)

    def levels(self, ver: str) -> set[int]:
        return {l for v, l in self.layers if v == ver}


def discover(countries: list[str] | None) -> dict[str, Country]:
    out: dict[str, Country] = {}
    prefixes = [f"{PREFIX}{c}/" for c in countries] if countries else [PREFIX]
    for p in prefixes:
        for key in list_matched_parquets(p):
            m = KEY_RE.match(key)
            if not m:
                continue
            iso, ver, lvl = m["iso"], m["ver"], int(m["lvl"])
            out.setdefault(iso, Country(iso)).layers[(ver, lvl)] = Layer(iso, ver, lvl)
    return out


def parquet_sha(layer: Layer) -> str | None:
    """sha256 of the parquet in the current entry of versions.json (None if unavailable)."""
    try:
        d = json.loads(http_get(layer.versions_json_url))
        cur = next(v for v in d["versions"] if v["version"] == d["current_version"])
        name = f"{layer.iso}_admin{layer.lvl}.parquet"
        return cur["assets"][name]["sha256"]
    except Exception:
        return None


# ------------------------------------------------------------------
# Pair planning
# ------------------------------------------------------------------

def load_latest_alias() -> dict[str, str]:
    """iso3 (lowercase) -> vNN that the 'latest' folder is a copy of, from the admin1 version table
    (output/cod_versions_sourcecoop.csv, written by build_onegms_cod_candidate_mapping.py).
    Empty dict if the table is missing; then only the sha256 check removes identical pairs."""
    f = OUTPUT_ROOT / "cod_versions_sourcecoop.csv"
    if not f.exists():
        return {}
    out: dict[str, str] = {}
    with open(f, encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            if r["folder"] == "latest" and r["version"]:
                out[r["iso3"].lower()] = r["version"]
    return out


LATEST_ALIAS: dict[str, str] = {}


def latest_alias_for(c: Country, con) -> str | None:
    """Which vNN is 'latest' a copy of? Version table first; if the country is not in it, read the
    `version` column of the lowest-level latest parquet (one download per country)."""
    if c.iso in LATEST_ALIAS:
        return LATEST_ALIAS[c.iso]
    lv = sorted(c.levels("latest"))
    if not lv:
        return None
    try:
        with tempfile.TemporaryDirectory(prefix=f"cod_{c.iso}_alias_") as tmp:
            f = Path(tmp) / "latest.parquet"
            f.write_bytes(http_get(c.layers[("latest", lv[0])].url))
            rows = con.sql(f"SELECT DISTINCT version FROM read_parquet('{f.as_posix()}')").fetchall()
        vs = {r[0] for r in rows if r[0]}
        return next(iter(vs)) if len(vs) == 1 else None
    except Exception:
        return None


def plan_pairs(c: Country, alias: str | None = None, only_latest: bool = True) -> list[tuple[str, str, str]]:
    """(old, new, comparison_type) pairs.
    only_latest=True : every vNN -> latest                               (comparison_type to_latest)
    only_latest=False: every older -> every newer version, latest included:
                       next version = adjacent, latest = to_latest, any other newer version = non_adjacent
                       (vN -> latest, the last real version, is adjacent).
    The vNN that 'latest' is a copy of (LATEST_ALIAS) is never compared with 'latest'."""
    vers = c.versions  # sorted, 'latest' last
    pairs: list[tuple[str, str, str]] = []
    if only_latest:
        if "latest" in vers:
            pairs = [(a, "latest", "to_latest") for a in vers if a != "latest"]
    else:
        for i, a in enumerate(vers):
            for j in range(i + 1, len(vers)):
                b = vers[j]
                ctype = "adjacent" if j == i + 1 else ("to_latest" if b == "latest" else "non_adjacent")
                pairs.append((a, b, ctype))
    if alias:
        pairs = [p for p in pairs if not (p[0] == alias and p[1] == "latest")]
    return pairs


# ------------------------------------------------------------------
# Running topo-tools
# ------------------------------------------------------------------

def topo_tools_exe() -> str:
    exe = shutil.which("topo-tools")
    if exe:
        return exe
    cand = Path(sys.executable).parent / ("topo-tools.exe" if sys.platform == "win32" else "topo-tools")
    if cand.exists():
        return str(cand)
    raise SystemExit("topo-tools not found; activate the venv where it is installed.")


def part_path(iso, lvl, a, b) -> Path:
    return PARTS_DIR / f"{iso}_adm{lvl}_{a}__{b}.parquet"


def run_change(con, exe, old_file, new_file, work: Path, args) -> Path:
    out_csv = work / "changelog.csv"
    for f in work.glob("changelog*"):
        f.unlink()
    cmd = [
        exe, "change", str(old_file), str(new_file), str(out_csv),
        "--overlay-file", str(work / "changelog_overlay.parquet"),
        "--tau-match", str(args.tau_match),
        "--tau-same", str(args.tau_same),
        "--tmp-dir", str(work / "tt_tmp"),
    ]
    if args.threads:
        cmd += ["--threads", str(args.threads)]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0 or not out_csv.exists():
        tail = (p.stderr or p.stdout or "").strip().splitlines()[-5:]
        raise RuntimeError(" | ".join(tail) or f"exit code {p.returncode}")
    return out_csv


def valid_on(con, f: Path) -> str | None:
    try:
        r = con.sql(f"SELECT CAST(min(valid_on) AS DATE) FROM read_parquet('{f.as_posix()}')").fetchall()
        return str(r[0][0]) if r and r[0][0] else None
    except Exception:
        return None


def save_part(con, csv: Path, dest: Path, meta: dict):
    lits = ", ".join(
        f"{('NULL' if v is None else repr(v) if isinstance(v, str) else v)} AS {k}"
        for k, v in meta.items()
    )
    con.sql(f"""
        COPY (
          SELECT {lits},
                 code_a AS old_code, name_a AS old_name,
                 code_b AS new_code, name_b AS new_name,
                 relationship_class, match_method,
                 TRY_CAST(a_in_b AS DOUBLE) AS a_in_b,
                 TRY_CAST(b_in_a AS DOUBLE) AS b_in_a,
                 TRY_CAST(similarity AS DOUBLE) AS similarity,
                 TRY_CAST(threshold_match AS DOUBLE) AS threshold_match,
                 TRY_CAST(threshold_same AS DOUBLE) AS threshold_same,
                 * EXCLUDE (code_a, name_a, code_b, name_b, relationship_class, match_method,
                            a_in_b, b_in_a, similarity, threshold_match, threshold_same)
          FROM read_csv('{csv.as_posix()}', header=true, all_varchar=true)
        ) TO '{dest.as_posix()}' (FORMAT parquet)
    """)


def class_counts(con, part: Path) -> dict:
    rows = con.sql(
        f"SELECT relationship_class, count(*) FROM read_parquet('{part.as_posix()}') GROUP BY 1"
    ).fetchall()
    d = {k: 0 for k in CLASSES}
    for k, n in rows:
        if k in d:
            d[k] = n
    d["n_rows"] = sum(n for _, n in rows)
    return d


# ------------------------------------------------------------------
# Incremental output
# ------------------------------------------------------------------

class Sink:
    """Thread-safe writer: appends to the master CSV and the run log after every pair."""

    def __init__(self, con, out_dir: Path):
        self.con = con.cursor()
        self.lock = threading.Lock()
        self.master_path = out_dir / "cod_change_master.csv"
        self.log_path = out_dir / "cod_change_runlog.csv"
        self.master_rows = 0
        self.master_started = False
        # always rebuilt from scratch: cached parts are re-appended as they are met
        self.master_path.unlink(missing_ok=True)
        with open(self.log_path, "w", newline="", encoding="utf-8-sig") as f:
            csv.DictWriter(f, fieldnames=RUNLOG_FIELDS).writeheader()

    def add_log(self, row: dict):
        with self.lock, open(self.log_path, "a", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=RUNLOG_FIELDS, extrasaction="ignore").writerow(row)

    def add_part(self, part: Path):
        with self.lock:
            rel = self.con.sql(f"SELECT * FROM read_parquet('{part.as_posix()}')")
            cols = rel.columns
            rows = rel.fetchall()
            with open(self.master_path, "a", newline="",
                      encoding="utf-8" if self.master_started else "utf-8-sig") as f:
                w = csv.writer(f)
                if not self.master_started:
                    w.writerow(cols)
                    self.master_started = True
                w.writerows(rows)
            self.master_rows += len(rows)


# ------------------------------------------------------------------
# Main loop
# ------------------------------------------------------------------

def process_country(c: Country, con, exe, args, runlog: list[dict], sink: Sink):
    def emit(row: dict):
        runlog.append(row)
        sink.add_log(row)

    alias = latest_alias_for(c, con) if "latest" in c.versions else None
    if alias and alias not in c.versions:
        alias = None
    only_latest = bool(args.only_compare_with_latest)
    pairs = plan_pairs(c, alias, only_latest)
    if alias and "latest" in c.versions:
        emit({"iso3": c.iso, "old_version": alias, "new_version": "latest",
              "status": "skipped_is_latest",
              "detail": f"latest is a copy of {alias} (version table)"})
    if not pairs:
        status = "skipped_no_latest" if only_latest and "latest" not in c.versions else "skipped_single_version"
        emit({"iso3": c.iso, "status": status, "detail": f"versions: {c.versions}"})
        return

    shas: dict[tuple[str, int], str | None] = {}
    vdates: dict[tuple[str, int], str | None] = {}

    with tempfile.TemporaryDirectory(prefix=f"cod_{c.iso}_") as tmp:
        work = Path(tmp)
        files: dict[tuple[str, int], Path] = {}

        def local(ver, lvl) -> Path:
            k = (ver, lvl)
            if k not in files:
                f = work / f"{c.iso}_admin{lvl}_{ver}.parquet"
                f.write_bytes(http_get(c.layers[k].url))
                files[k] = f
                vdates[k] = valid_on(con, f)
            return files[k]

        def sha(ver, lvl):
            k = (ver, lvl)
            if k not in shas:
                shas[k] = parquet_sha(c.layers[k])
            return shas[k]

        for a, b, ctype in pairs:
            la, lb = c.levels(a), c.levels(b)
            for lvl in sorted(la | lb):
                base = {"iso3": c.iso, "adm_level": lvl, "old_version": a,
                        "new_version": b, "comparison_type": ctype}
                if lvl not in la or lvl not in lb:
                    missing = a if lvl not in la else b
                    emit({**base, "status": "level_missing",
                          "detail": f"admin{lvl} not in {missing}"})
                    continue

                dest = part_path(c.iso, lvl, a, b)
                t0 = time.time()
                try:
                    sa, sb = sha(a, lvl), sha(b, lvl)
                    if sa and sa == sb:
                        emit({**base, "status": "skipped_identical",
                              "detail": f"same sha256 {sa[:12]}"})
                        continue
                    if sa and sb and (c.iso, lvl, a, b, sa, sb) in KNOWN:
                        emit({**base, "status": "stored", "detail": "computed before (--known-pairs)",
                              "old_sha256": sa, "new_sha256": sb})
                        continue
                    if dest.exists() and not args.rerun:
                        sink.add_part(dest)
                        emit({**base, "status": "ok_cached", **class_counts(con, dest),
                              "old_sha256": sa, "new_sha256": sb})
                        continue
                    fa, fb = local(a, lvl), local(b, lvl)
                    csv = run_change(con, exe, fa, fb, work, args)
                    meta = {
                        **base,
                        "old_valid_on": vdates.get((a, lvl)),
                        "new_valid_on": vdates.get((b, lvl)),
                        "old_sha256": sa, "new_sha256": sb,
                        "topo_tools_version": TT_VERSION,
                        "run_date": RUN_DATE,
                    }
                    save_part(con, csv, dest, meta)
                    sink.add_part(dest)
                    emit({**base, "status": "ok", **class_counts(con, dest),
                          "seconds": round(time.time() - t0, 1), "old_sha256": sa, "new_sha256": sb})
                except Exception as e:
                    emit({**base, "status": "error", "detail": str(e)[:500],
                          "seconds": round(time.time() - t0, 1)})
                print(f"  [{elapsed()}] {c.iso} adm{lvl} {a}->{b} [{ctype}] {runlog[-1]['status']}"
                      f" ({runlog[-1].get('seconds', 0)} s)", flush=True)


def write_final_parquet(con, countries: list[str] | None):
    """Sorted parquet of everything in parts/ (the CSV was already written incrementally)."""
    parts = sorted(PARTS_DIR.glob("*.parquet"))
    if countries:
        parts = [p for p in parts if p.name[:3] in countries]
    if not parts:
        print("No changelog parts to combine.")
        return
    glob = (PARTS_DIR / "*.parquet").as_posix()
    where = ""
    if countries:
        where = "WHERE iso3 IN (" + ",".join(f"'{c}'" for c in countries) + ")"
    q = f"""
        SELECT * FROM read_parquet('{glob}', union_by_name=true) {where}
        ORDER BY iso3, adm_level, comparison_type, old_version, new_version,
                 old_code NULLS LAST, new_code NULLS LAST
    """
    con.sql(f"COPY ({q}) TO '{(OUT_DIR / 'cod_change_master.parquet').as_posix()}' (FORMAT parquet)")
    n = con.sql(f"SELECT count(*) FROM ({q})").fetchall()[0][0]
    print(f"\nMaster parquet: {n} rows -> {OUT_DIR / 'cod_change_master.parquet'}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--countries", nargs="*", help="ISO3 codes (lowercase or upper); default all")
    ap.add_argument("--tau-match", type=float, default=0.8)
    ap.add_argument("--tau-same", type=float, default=0.98)
    ap.add_argument("--threads", type=int, default=None, help="DuckDB threads for topo-tools")
    ap.add_argument("--rerun", action="store_true",
                    help="with --out-dir: recompute pairs already in parts/")
    ap.add_argument("--workers", type=int, default=4, help="countries processed in parallel")
    ap.add_argument("--out-dir", help="resume/reuse this folder instead of creating a new timestamped one")
    ap.add_argument("--known-pairs", help="JSON list of [iso3, adm_level, old_version, new_version, old_sha256, "
                                         "new_sha256] that are not computed again (status stored)")
    ap.add_argument("--only-compare-with-latest", type=int, choices=[0, 1], default=1,
                    help="1 (default): every version is compared with latest only (fastest; enough for "
                         "map_onegms_pcodes_to_latest). 0: every older version with every newer version "
                         "(v01->v02, v01->v03, ..., v01->latest, v02->v03, ...); needed by run_pipeline_chained.py")
    args = ap.parse_args()

    global OUT_DIR, PARTS_DIR, LATEST_ALIAS
    if args.known_pairs:
        KNOWN.update((str(i).lower(), int(lv), a, b, sa, sb) for i, lv, a, b, sa, sb in
                     json.loads(Path(args.known_pairs).read_text(encoding="utf-8")))
        print(f"{len(KNOWN)} known pairs: not computed again", flush=True)
    started = datetime.now()
    if args.out_dir:
        OUT_DIR = Path(args.out_dir)
        if not OUT_DIR.is_absolute():
            OUT_DIR = BASE_DIR / OUT_DIR
        if args.tau_match != 0.8 or args.tau_same != 0.98:
            args.rerun = True  # parts are keyed by pair only, so other thresholds must not reuse them
    else:
        OUT_DIR = OUTPUT_ROOT / f"cod_change_{started:%Y%m%d_%H%M%S}"
    PARTS_DIR = OUT_DIR / "parts"
    PARTS_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Output folder: {OUT_DIR}", flush=True)
    LATEST_ALIAS = load_latest_alias()
    print(f"latest-alias table: {len(LATEST_ALIAS)} countries", flush=True)

    countries = [c.lower() for c in args.countries] if args.countries else None

    exe = topo_tools_exe()
    con = duckdb.connect()
    con.sql("INSTALL spatial; LOAD spatial;")
    sink = Sink(con, OUT_DIR)

    print("Listing source.coop ...", flush=True)
    found = discover(countries)
    print(f"{len(found)} countries found", flush=True)

    runlog: list[dict] = []

    def job(i_iso):
        i, iso = i_iso
        c = found[iso]
        print(f"[{elapsed()}] [{i}/{len(found)}] {iso}: versions {c.versions}", flush=True)
        try:
            process_country(c, con.cursor(), exe, args, runlog, sink)
        except Exception as e:  # never stop the whole batch
            row = {"iso3": iso, "status": "error", "detail": f"country-level: {e}"[:500]}
            runlog.append(row)
            sink.add_log(row)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(job, enumerate(sorted(found), 1)))

    write_final_parquet(con, countries)

    finished = datetime.now()
    status_counts: dict[str, int] = {}
    for r in runlog:
        status_counts[r["status"]] = status_counts.get(r["status"], 0) + 1
    info = {
        "started": started.isoformat(timespec="seconds"),
        "finished": finished.isoformat(timespec="seconds"),
        "elapsed_minutes": round((finished - started).total_seconds() / 60, 1),
        "tau_match": args.tau_match, "tau_same": args.tau_same,
        "only_compare_with_latest": args.only_compare_with_latest, "known_pairs": len(KNOWN),
        "topo_tools_version": TT_VERSION,
        "countries": len(found), "master_csv_rows": sink.master_rows,
        "runlog_status_counts": status_counts,
        "elapsed_hms": elapsed(),
    }
    print(f"\nTotal elapsed: {elapsed()}", flush=True)
    (OUT_DIR / "run_info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(json.dumps(info, indent=2))


TT_VERSION = pkg_version("topo-tools")
RUN_DATE = datetime.now(timezone.utc).strftime("%Y-%m-%d")
T0 = time.time()  # script start, used for elapsed-time messages


def elapsed() -> str:
    """Time since the script started, as HH:MM:SS."""
    s = int(time.time() - T0)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"

if __name__ == "__main__":
    main()
