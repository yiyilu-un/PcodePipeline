"""
Build a global old-to-new P-code mapping table from COD-AB versions.

Data source (unofficial mirror of the COD-AB ArcGIS server, layout may change):
    https://source.coop/hdx/cod-ab/matched/<iso3>/<version>/<iso3>_admin<N>/<iso3>_admin<N>.parquet

For every country and every admin level it runs `topo-tools change` on:
    1. adjacent pairs : v01->v02, v02->v03, ..., vN->latest
    2. to-latest pairs: v01->latest, v02->latest, ...
Pairs whose parquet files are byte-identical (same sha256 in versions.json) are
not run; a pair is skipped and logged when a level exists in only one version.

Outputs (in output/cod_change/):
    cod_change_master.parquet / .csv  - all changelog rows + run metadata
    cod_change_runlog.csv             - one row per country/level/pair with status and class counts
    parts/                            - one small parquet per pair (lets reruns resume)

The relationships are CANDIDATE mappings produced with default thresholds;
they are not results validated by the COD team.

Usage:
    python scripts/build_cod_change_master.py --countries afg
    python scripts/build_cod_change_master.py                # all countries
    python scripts/build_cod_change_master.py --tau-match 0.8 --tau-same 0.98 --rerun
"""

from __future__ import annotations

import argparse
import json
import re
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

BASE_DIR = Path(__file__).resolve().parents[2]  # scripts/legacy/ -> project root
OUT_DIR = BASE_DIR / "output" / "cod_change"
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
    "relocated", "split", "merged", "complex", "created", "removed",
    "seconds",
]
CLASSES = RUNLOG_FIELDS[8:17]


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

def plan_pairs(c: Country) -> list[tuple[str, str, str]]:
    """(old, new, comparison_type) pairs, deduplicated; adjacent wins over to_latest."""
    vers = c.versions
    pairs: list[tuple[str, str, str]] = []
    for a, b in zip(vers, vers[1:]):
        pairs.append((a, b, "adjacent"))
    if "latest" in vers:
        seen = {(a, b) for a, b, _ in pairs}
        for a in vers[:-1]:
            if (a, "latest") not in seen:
                pairs.append((a, "latest", "to_latest"))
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
# Main loop
# ------------------------------------------------------------------

def process_country(c: Country, con, exe, args, runlog: list[dict]):
    pairs = plan_pairs(c)
    if not pairs:
        runlog.append({"iso3": c.iso, "status": "skipped_single_version",
                       "detail": f"versions: {c.versions}"})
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
                    runlog.append({**base, "status": "level_missing",
                                   "detail": f"admin{lvl} not in {missing}"})
                    continue

                dest = part_path(c.iso, lvl, a, b)
                t0 = time.time()
                try:
                    sa, sb = sha(a, lvl), sha(b, lvl)
                    if sa and sa == sb:
                        runlog.append({**base, "status": "skipped_identical",
                                       "detail": f"same sha256 {sa[:12]}"})
                        continue
                    if dest.exists() and not args.rerun:
                        runlog.append({**base, "status": "ok_cached",
                                       **class_counts(con, dest)})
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
                    runlog.append({**base, "status": "ok", **class_counts(con, dest),
                                   "seconds": round(time.time() - t0, 1)})
                except Exception as e:
                    runlog.append({**base, "status": "error", "detail": str(e)[:500],
                                   "seconds": round(time.time() - t0, 1)})
                print(f"  {c.iso} adm{lvl} {a}->{b} [{ctype}] {runlog[-1]['status']}", flush=True)


def write_outputs(con, runlog: list[dict], countries: list[str] | None):
    import csv

    log_path = OUT_DIR / "cod_change_runlog.csv"
    with open(log_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=RUNLOG_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(runlog)

    parts = sorted(PARTS_DIR.glob("*.parquet"))
    if countries:
        parts = [p for p in parts if p.name[:3] in countries]
    if not parts:
        print("No changelog parts to combine.")
        return
    glob = (PARTS_DIR / ("*.parquet")).as_posix()
    where = ""
    if countries:
        where = "WHERE iso3 IN (" + ",".join(f"'{c}'" for c in countries) + ")"
    q = f"""
        SELECT * FROM read_parquet('{glob}', union_by_name=true) {where}
        ORDER BY iso3, adm_level, comparison_type, old_version, new_version,
                 old_code NULLS LAST, new_code NULLS LAST
    """
    con.sql(f"COPY ({q}) TO '{(OUT_DIR / 'cod_change_master.parquet').as_posix()}' (FORMAT parquet)")
    con.sql(f"COPY ({q}) TO '{(OUT_DIR / 'cod_change_master.csv').as_posix()}' (HEADER, DELIMITER ',')")
    n = con.sql(f"SELECT count(*) FROM ({q})").fetchall()[0][0]
    print(f"\nMaster: {n} rows -> {OUT_DIR / 'cod_change_master.parquet'}")
    print(f"Runlog: {len(runlog)} rows -> {log_path}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--countries", nargs="*", help="ISO3 codes (lowercase or upper); default all")
    ap.add_argument("--tau-match", type=float, default=0.8)
    ap.add_argument("--tau-same", type=float, default=0.98)
    ap.add_argument("--threads", type=int, default=None, help="DuckDB threads for topo-tools")
    ap.add_argument("--rerun", action="store_true", help="recompute pairs already in parts/")
    ap.add_argument("--workers", type=int, default=4, help="countries processed in parallel")
    args = ap.parse_args()

    countries = [c.lower() for c in args.countries] if args.countries else None
    PARTS_DIR.mkdir(parents=True, exist_ok=True)
    if args.rerun or args.tau_match != 0.8 or args.tau_same != 0.98:
        # parts are keyed by pair only, so other thresholds must not reuse them
        args.rerun = True

    exe = topo_tools_exe()
    con = duckdb.connect()
    con.sql("INSTALL spatial; LOAD spatial;")

    print("Listing source.coop ...", flush=True)
    found = discover(countries)
    print(f"{len(found)} countries found", flush=True)

    runlog: list[dict] = []

    def job(i_iso):
        i, iso = i_iso
        c = found[iso]
        print(f"[{i}/{len(found)}] {iso}: versions {c.versions}", flush=True)
        log: list[dict] = []
        try:
            process_country(c, con.cursor(), exe, args, log)
        except Exception as e:  # never stop the whole batch
            log.append({"iso3": iso, "status": "error", "detail": f"country-level: {e}"[:500]})
        return log

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for log in pool.map(job, enumerate(sorted(found), 1)):
            runlog += log

    write_outputs(con, runlog, countries)


TT_VERSION = pkg_version("topo-tools")
RUN_DATE = datetime.now(timezone.utc).strftime("%Y-%m-%d")

if __name__ == "__main__":
    main()
