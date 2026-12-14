"""
Which COD version were the OneGMS P-codes taken from?

One row per OneGMS pooled fund x AllocationYear x LocationMappedCode (Location Master year). The
COD version is chosen from LocationMappedCode only (not from AllocationYear): the version(s) whose
validity [valid_on, valid_to) overlaps that year; if none does, the NEAREST version is taken. The result tells the next script which
old-to-new mapping to use (v01 -> latest, v02 -> latest, ...), using the tables built by
build_cod_change_master_v2.py.

Inputs
    OneGMS locations: CBPF API, GlobalGenericDataExtractSecure, SPCode=LOCATIONS_OneGMS
        Credentials come from scripts/.env (keys `username` and `passward`), or from the
        environment variables CBPF_USERNAME / CBPF_PASSWORD.
        The plain `username` variable is NOT read from the environment: on Windows it collides
        with the system variable USERNAME.
    COD versions: output/cod_versions_hdx_<ts>.csv, built every run by build_cod_versions_hdx.py from HDX
        (latest version: global_pcodes.csv; historic versions: global_admin_boundaries_metadata_historic.csv;
        an empty valid_to is set to the next version's valid_on). --use-cache reuses the existing file.

Outputs (output/, one timestamp per run)
    onegms_locations_<fund>_<ts>.csv           API extract, with OneGMS_AdminLevel and OneGMS_PCode added as the first two columns
    cod_versions_hdx_<ts>.csv                  COD versions per country with admin levels (rebuilt every run; --use-cache to reuse)
    onegms_location_master_year_cod_versions_<fund>_<ts>.csv   the result (incl. final_cod_version, note)

Year window
    Master year Y -> [Y-01-01, (Y+1)-01-01). A COD version [valid_on, valid_to) is a candidate when
    it overlaps the window; an empty valid_to means still valid.

Mapping status
    UNIQUE_MATCH              one version covers the whole year
    MULTIPLE_MATCH            the version changed during the year; all candidates are listed
    PARTIAL_MATCH             only part of the year is covered by the candidate version(s)
    NO_INTERSECTION_NEAREST_OLDER  no version overlaps the year; the nearest version that ENDED
                              BEFORE the year is taken (a template cannot use a newer version)
    NO_INTERSECTION_NEAREST_NEWER  no older version exists either (e.g. Afghanistan 2017, first
                              COD version from 2018); the nearest newer version is taken
    NO_COD_DATA               country not in the HDX COD version table
    NO_MASTER_YEAR            LocationMappedCode is empty or not a year

Country match rule
    ISO3 = 2nd token of CHFProjectCode (CBPF-AFG-23-R-INGO-26924 -> AFG); a few tokens are mapped
    (CAR, DRC, LEB, SUD, OPT, MM, TUR; see CODE_TOKEN_TO_ISO3).

Final version (columns final_cod_version, pcode_rows, note)
    pcode_rows          OneGMS rows of the template that have a P-code (OneGMS_PCode not empty)
    final_cod_version   one candidate: that candidate. Several candidates: the P-codes decide. Each row's
                        (OneGMS_AdminLevel, OneGMS_PCode) is looked up in every candidate version (all admin
                        levels: the database in the pipeline, else source.coop); the version with the most
                        matched rows is final. A tie (identical P-codes) takes the newest tied version.
    note                how the final version was chosen: matched rows per version and admin level, the
                        conclusion, and a WARNING when even the final version matches < 50% of the rows.
A P-code match only says the code exists in that version; it does not prove the unit is the same place.

Usage
    python scripts/build_onegms_cod_candidate_mapping.py --fund MLI86
    python scripts/build_onegms_cod_candidate_mapping.py                  # all funds
"""

from __future__ import annotations

import argparse
import base64
import csv
import os
import re
import tempfile
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date, datetime
from pathlib import Path

import duckdb
import pandas as pd

import build_cod_versions_hdx as hdx  # COD version table built from the HDX files

BASE_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = BASE_DIR / "output"
ENV_FILE = Path(__file__).resolve().parent / ".env"
NO_PCODE_DOWNLOAD = False  # True: never download P-codes from source.coop; a gap stays a gap
LOW_MATCH_PCT = 50.0  # note a warning when the chosen version matches fewer rows than this

API_URL = "https://cbpfapi.unocha.org/vo3/odata/GlobalGenericDataExtractSecure"
BUCKET_URL = "https://data.source.coop/hdx"
DATA_URL = f"{BUCKET_URL}/cod-ab/matched"
S3_NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"

# OneGMS has no ISO3 column: the country is the 2nd token of CHFProjectCode (CBPF-AFG-23-R-INGO-26924 -> AFG).
# Most funds use the real ISO3. These tokens are not an ISO3 of the country the locations belong to:
CODE_TOKEN_TO_ISO3 = {
    "CAR": "CAF",   # Central African Republic
    "DRC": "COD",   # DR Congo
    "LEB": "LBN",   # Lebanon
    "SUD": "SDN",   # Sudan
    "OPT": "PSE",   # occupied Palestinian territory
    "MM": "MMR",    # Myanmar (2-letter token)
    "TUR": "SYR",   # Syria Cross border Humanitarian Fund: managed from Turkey, locations are in Syria
}
PROJECT_CODE_RE = re.compile(r"^[A-Za-z]+-([A-Za-z]{2,3})-")


def code_token(project_code) -> str:
    m = PROJECT_CODE_RE.match(str(project_code or "").strip())
    return m[1].upper() if m else ""


def iso3_from_code(project_code) -> str:
    tok = code_token(project_code)
    return CODE_TOKEN_TO_ISO3.get(tok, tok)


OUT_COLUMNS = [
    "Fund ID", "Pooled fund", "ISO3", "AllocationYear", "LocationMappedCode",
    "Latest COD version", "Candidate historical COD version(s)", "Candidate version validity", "Mapping status",
    "final_cod_version", "Location records", "pcode_rows", "Country match rule", "note",
]


# ------------------------------------------------------------------
# OneGMS from the CBPF API
# ------------------------------------------------------------------

def credentials() -> tuple[str, str]:
    kv: dict[str, str] = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                kv[k.strip().lower()] = v.strip().strip('"').strip("'")
    user = kv.get("username") or os.environ.get("CBPF_USERNAME")
    pwd = kv.get("passward") or kv.get("password") or os.environ.get("CBPF_PASSWORD")
    if not user or not pwd:
        raise SystemExit(f"No CBPF credentials: set username/passward in {ENV_FILE} "
                         "or CBPF_USERNAME/CBPF_PASSWORD.")
    return user, pwd


def fetch_onegms(fund: str, dest: Path) -> Path:
    q = {"SPCode": "LOCATIONS_OneGMS_v2", "PoolfundCodeAbbrv": fund, "AllocationYear": "",
         "FundTypeId": "1", "$format": "csv"}
    url = f"{API_URL}?{urllib.parse.urlencode(q, safe='$')}"
    user, pwd = credentials()
    token = base64.b64encode(f"{user}:{pwd}".encode()).decode()
    req = urllib.request.Request(url, headers={"Authorization": f"Basic {token}"})
    with urllib.request.urlopen(req, timeout=600) as r:
        dest.write_bytes(r.read())
    return dest


MAX_LEVEL = 6  # Location1PCode .. Location6PCode


def add_level_columns(og: pd.DataFrame) -> pd.DataFrame:
    """Put OneGMS_AdminLevel and OneGMS_PCode in front: the finest admin level that has a P-code in the row
    (e.g. 4 when Location4PCode is filled) and the P-code of that level."""
    og = og.drop(columns=["OneGMS_AdminLevel", "OneGMS_PCode", "OneGMS_PCode_Upgraded", "OneGMS_locationName"],
                 errors="ignore")
    level = pd.Series("", index=og.index, dtype=object)
    code = pd.Series("", index=og.index, dtype=object)
    name = pd.Series("", index=og.index, dtype=object)
    for lvl in range(1, MAX_LEVEL + 1):
        p = og[f"Location{lvl}PCode"].str.strip()
        has = p != ""
        level[has] = str(lvl)  # a deeper level overwrites a shallower one
        code[has] = p[has]
        name[has] = og.loc[has, f"Location{lvl}Name"].str.strip()  # Location<level>Name of the same level
    out = og.copy()
    out.insert(0, "OneGMS_PCode", code)
    out.insert(0, "OneGMS_AdminLevel", level)
    out.insert(2, "OneGMS_PCode_Upgraded",
               upgrade_pcodes(out["PooledFundName"], level, code, ancestor_chain(og, level)))
    out.insert(3, "OneGMS_locationName", name)
    return out


# Funds whose OneGMS P-codes never carry a country prefix, so it cannot be learnt from their other codes.
FIXED_PREFIX = {"Colombia (RhPF)": "CO", "Haiti (RhPF)": "HT"}
# Funds whose P-codes carry a marker that COD does not have: DRC health zones CD5409ZS01 -> CD540901.
DROP_MARKER = {"DRC": "ZS"}
_NUMERIC = re.compile(r"^\d+(-\d+)?$")  # 523, 731-09


def ancestor_chain(og: pd.DataFrame, level: pd.Series) -> pd.Series:
    """Per row: the raw P-codes of Location1 .. Location<level-1> (the parents of the row's own level), as a tuple."""
    cols = [og[f"Location{i}PCode"].fillna("").astype(str).str.strip() for i in range(1, MAX_LEVEL + 1)]
    lv = pd.to_numeric(level, errors="coerce").fillna(0).astype(int)
    return pd.Series([tuple(c.iat[k] for c in cols[:max(n - 1, 0)]) for k, n in enumerate(lv)], index=og.index,
                     dtype=object)


def upgrade_pcodes(fund: pd.Series, level: pd.Series, code: pd.Series, chain: pd.Series | None = None) -> pd.Series:
    """OneGMS_PCode_Upgraded. A code that is only digits (or digits-digits, Haiti 731-09) is rebuilt like the COD
    P-codes, where a child code is its parent's code + its own digits (Haiti: HT01 -> HT0111 -> HT0111-01):
      admin1   country prefix + the digits padded to 2 (Haiti 9 -> HT09, 10 -> HT10; Afghanistan 30 -> AF30).
      admin2+  the raw code starts with its parent's raw code: upgraded parent + the rest
               (Haiti 111 under 1 -> HT01 + 11 = HT0111; Colombia 5031 under 5 -> CO05 + 031 = CO05031;
               Haiti 731-09 under 731 -> HT0731-09; Yemen 1505210011 under YE1505 -> YE1505210011). The parent
               is upgraded the same way, from its own parents.
               When it does NOT start with its parent's code the numbering is a different one (CAR Bossangoa 173
               under Ouham 32 is CF321 in COD), so the code is left unchanged. Without a known parent: prefix + code.
    The country prefix is FIXED_PREFIX[fund], else the one prefix the fund's prefixed codes use at that level (else in
    the whole fund); none or several (Somalia admin3 NA/NB/NC/SA) -> unchanged. Codes with letters are copied, after
    DROP_MARKER (DRC CD5409ZS01 -> CD540901).
    chain: per row the raw codes of the parents (ancestor_chain); None = parents unknown.
    A code that gets different results from different parents gets its most frequent one."""
    pre = code.str.extract(r"^([A-Za-z]+)", expand=False)
    by_level: dict[tuple, set] = {}
    by_fund: dict[str, set] = {}
    for f, l, p in zip(fund, level, pre):
        if isinstance(p, str):
            by_level.setdefault((f, str(l)), set()).add(p)
            by_fund.setdefault(f, set()).add(p)

    def prefix_of(f: str, l: str) -> str | None:
        if f in FIXED_PREFIX:
            return FIXED_PREFIX[f]
        ps = by_level.get((f, l)) or by_fund.get(f) or set()
        return next(iter(ps)) if len(ps) == 1 else None

    def one(f: str, l: int, c: str, parents: tuple | None) -> str:
        marker = DROP_MARKER.get(f)
        if marker:
            c = re.sub(marker, "", c, flags=re.IGNORECASE)
        if not _NUMERIC.match(c):
            return c
        p = prefix_of(f, str(l))
        if p is None:
            return c
        if l <= 1:
            head, sep, tail = c.partition("-")
            return p + head.zfill(2) + sep + tail
        parent = parents[-1] if parents else ""
        if not parent:
            return p + c  # parent unknown: prefix only
        digits = re.sub(r"^[A-Za-z]+", "", parent)  # a parent may already carry its prefix (Yemen YE1505)
        if not (_NUMERIC.match(digits) and c.startswith(digits) and len(c) > len(digits)):
            return c  # not numbered under its parent: leave it for name matching / review
        return one(f, l - 1, parent, parents[:-1]) + c[len(digits):]

    levels = pd.to_numeric(level, errors="coerce").fillna(0).astype(int)
    chains = chain if chain is not None else pd.Series([None] * len(code), index=code.index, dtype=object)
    cache: dict[tuple, str] = {}
    out = []
    for key in zip(fund, levels, code, chains):
        if key not in cache:
            cache[key] = one(*key)
        out.append(cache[key])
    res = pd.Series(out, index=code.index, dtype=object)
    # one result per (fund, level, code): the most frequent
    k = pd.DataFrame({"f": fund.values, "l": levels.values, "c": code.values, "r": res.values}, index=code.index)
    best = (k.groupby(["f", "l", "c", "r"], sort=False).size().reset_index(name="n")
            .sort_values(["n", "r"], ascending=[False, True]).drop_duplicates(["f", "l", "c"]))
    return k.merge(best, on=["f", "l", "c"], how="left", suffixes=("", "_best")).set_axis(code.index)["r_best"]


def load_onegms(path: Path) -> pd.DataFrame:
    return prepare_onegms(pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""]))


def prepare_onegms(d: pd.DataFrame) -> pd.DataFrame:
    """OneGMS rows (str; "" or NaN for empty) + _csv_row, _token, _iso3, _master_year. Empty strings become NaN, as
    load_onegms reads them from a file."""
    d = d.replace("", float("nan"))
    # CSV row number as in a spreadsheet: header = row 1, first record = row 2
    d["_csv_row"] = range(2, len(d) + 2)
    d["_token"] = d["CHFProjectCode"].map(code_token)
    d["_iso3"] = d["CHFProjectCode"].map(iso3_from_code)
    d["_master_year"] = pd.to_numeric(d["LocationMappedCode"], errors="coerce").astype("Int64")
    return d


# ------------------------------------------------------------------
# COD versions (HDX, built by build_cod_versions_hdx.py)
# ------------------------------------------------------------------

def http_get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=300) as r:
        return r.read()


def list_keys(prefix: str) -> list[str]:
    keys, token = [], None
    while True:
        q = {"list-type": "2", "prefix": prefix}
        if token:
            q["continuation-token"] = token
        root = ET.fromstring(http_get(f"{BUCKET_URL}/?{urllib.parse.urlencode(q)}"))
        keys += [k.text for k in root.iter(f"{S3_NS}Key")]
        t = root.find(f"{S3_NS}IsTruncated")
        if t is None or t.text != "true":
            return keys
        token = root.find(f"{S3_NS}NextContinuationToken").text


def latest_cod_versions_path() -> Path | None:
    """Newest output/cod_versions_hdx_<ts>.csv, or None when there is none."""
    files = sorted(OUT_DIR.glob("cod_versions_hdx_*.csv"))
    return files[-1] if files else None


def load_cod_versions(iso3s: list[str], use_cache: bool) -> pd.DataFrame:
    """COD version table for iso3s. By default build_cod_versions_hdx builds a new cod_versions_hdx_<ts>.csv from HDX
    first (latest from global_pcodes.csv, historic from the metadata file, empty valid_to filled with the
    next version's valid_on); with use_cache the newest existing file is read as it is."""
    path = latest_cod_versions_path() if use_cache else None
    if path is None:
        print("Building COD versions from HDX ...")
        path = hdx.main()
    cod = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    print(f"Using {path}")
    return cod[cod["iso3"].isin(iso3s)]


def to_date(s) -> date | None:
    s = "" if s is None else str(s).strip()
    if not s:
        return None
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").date()
    except ValueError:
        # The CSV may have been re-saved by Excel as M/D/YYYY (optionally followed by a time).
        return datetime.strptime(s.split()[0], "%m/%d/%Y").date()


def version_intervals(cod_iso: pd.DataFrame) -> tuple[dict[str, tuple[date, date | None]], int, int, str]:
    """(intervals per version, n source rows, n invalid rows, latest version) for one country.
    valid_to is already filled by build_cod_versions_hdx (empty only for the newest version)."""
    n_rows = len(cod_iso)
    latest = cod_iso.loc[cod_iso["status"] == "LATEST", "version"]
    latest_version = latest.iloc[0] if len(latest) else ""
    intervals: dict[str, tuple[date, date | None]] = {}
    invalid = 0
    for r in cod_iso.itertuples(index=False):
        von, vto = to_date(r.valid_on), to_date(r.valid_to)
        if von is None or (vto is not None and vto <= von):
            invalid += 1
            continue
        intervals[r.version] = (von, vto)
    return intervals, n_rows, invalid, latest_version


# ------------------------------------------------------------------
# COD P-codes per version (source.coop) and the P-code comparison of candidate versions
# ------------------------------------------------------------------

def load_cod_pcodes(iso3: str, refresh: bool = False) -> pd.DataFrame:
    """version, level, pcode, names ('|' joined, all name columns) for every vNN folder on source.coop, downloaded
    into memory (nothing is cached on disk: the pipeline keeps these in pcodeppl_cod_pcode_master). refresh is kept
    for the callers and has no effect."""
    if NO_PCODE_DOWNLOAD:
        return pd.DataFrame(columns=["version", "level", "pcode", "names"])
    low = iso3.lower()
    pat = re.compile(rf"^cod-ab/matched/{low}/(v\d+)/{low}_admin(\d+)/{low}_admin\2\.parquet$")
    files = [(m[1], int(m[2])) for k in list_keys(f"cod-ab/matched/{low}/") if (m := pat.match(k))]
    rows = []
    con = duckdb.connect()
    with tempfile.TemporaryDirectory() as tmp:
        for ver, lvl in sorted(files):
            name = f"{low}_admin{lvl}"
            f = Path(tmp) / f"{name}_{ver}.parquet"
            f.write_bytes(http_get(f"{DATA_URL}/{low}/{ver}/{name}/{name}.parquet"))
            cols = [c[0] for c in con.sql(f"DESCRIBE SELECT * FROM read_parquet('{f.as_posix()}')").fetchall()]
            name_cols = [c for c in cols if re.fullmatch(rf"adm{lvl}_name\d?", c)]
            sel = ", ".join([f"adm{lvl}_pcode"] + name_cols)
            for rec in con.sql(f"SELECT {sel} FROM read_parquet('{f.as_posix()}')").fetchall():
                names = "|".join(str(n) for n in rec[1:] if n)
                rows.append({"version": ver, "level": lvl, "pcode": rec[0], "names": names})
            f.unlink()
    return pd.DataFrame(rows, columns=["version", "level", "pcode", "names"])


def derive_pcodes(change_master: Path, global_pcodes: pd.DataFrame | None) -> pd.DataFrame:
    """P-codes and names per country, version and admin level WITHOUT downloading from source.coop:
      - older versions: the codes/names the change table already holds (old_code/old_name, and new_code/new_name of
        the adjacent comparisons) - the change table lists every code of both versions it compared;
      - the latest version: HDX global_pcodes.csv, when given (the old format; the pipeline now gets those P-codes
        from the database instead: pcodeppl_cod_pcode_master, source HDX_LEGACY).
    Columns: iso3, version, level (int), pcode, names ('|' joined). Levels a comparison was not run for
    (e.g. a level that does not exist in the latest version) are NOT in here; see collect_pcodes."""
    q = f"""
        SELECT upper(iso3) AS iso3, old_version AS version, adm_level AS level, old_code AS pcode, old_name AS name
        FROM read_parquet('{change_master.as_posix()}') WHERE old_code IS NOT NULL AND old_version <> 'latest'
        UNION ALL
        SELECT upper(iso3), new_version, adm_level, new_code, new_name
        FROM read_parquet('{change_master.as_posix()}') WHERE new_code IS NOT NULL AND new_version <> 'latest'
    """
    old = duckdb.sql(q).df()
    parts = [old.assign(level=old["level"].astype(int))]
    if global_pcodes is not None:
        g = global_pcodes[global_pcodes["Admin Level"].str.strip().str.isdigit()]
        parts.append(pd.DataFrame({"iso3": g["Location"].str.upper(), "version": g["Version"],
                                   "level": g["Admin Level"].astype(int), "pcode": g["P-Code"], "name": g["Name"]}))
    both = pd.concat(parts, ignore_index=True)
    both["name"] = both["name"].fillna("").astype(str)
    out = both.groupby(["iso3", "version", "level", "pcode"], sort=True)["name"].agg(
        lambda s: "|".join(dict.fromkeys(n for n in s if n))).reset_index()
    return out.rename(columns={"name": "names"})


def pcode_gaps(iso: str, df: pd.DataFrame, versions: pd.DataFrame) -> list[tuple[str, int]]:
    """(version, admin level) pairs the HDX version table lists for iso and df lacks."""
    expected = {(r.version, int(lv)) for r in versions[versions["iso3"] == iso].itertuples()
                for lv in r.admin_levels.split(",") if lv}
    return sorted(expected - set(zip(df["version"], df["level"].astype(int))))


def collect_pcodes(iso3s: list[str], derived: pd.DataFrame, versions: pd.DataFrame, stored: pd.DataFrame | None = None,
                   no_download: bool = False, download_all: bool = False) -> tuple[pd.DataFrame, dict[str, str]]:
    """The P-code table (iso3, version, level, pcode, names) for iso3s, and where each country came from.
    Order per country:
      1. stored: the old versions in the database (pcodeppl_cod_pcode_master; run_pipeline.py loads a country there
         from source.coop when it needs it), with the version/admin levels it lacks taken from derive_pcodes() (source.coop
         does not have every level that HDX global_pcodes has for the latest version, e.g. MMR admin4-5);
      2. else derive_pcodes() (change table + HDX global_pcodes);
      3. a download from source.coop into memory, ONLY when the HDX version table lists a version/admin level that
         derive_pcodes() lacks (without a database: --dry-run).
    no_download: never 3 (a gap stays a gap). download_all: 3 for every country (--refresh-pcodes, dry run)."""
    parts, source = [], {}
    for iso in iso3s:
        mine = stored[stored["iso3"] == iso] if stored is not None else stored
        if mine is not None and not mine.empty and not download_all:
            df, source[iso] = mine, "database"
            more = derived[derived["iso3"] == iso]
            have = set(zip(mine["version"], mine["level"].astype(int)))
            more = more[[(v, int(lv)) not in have for v, lv in zip(more["version"], more["level"])]]
            if not more.empty:
                df = pd.concat([mine, more], ignore_index=True)
                source[iso] += " + change table (" + ", ".join(
                    f"{v}/admin{lv}" for v, lv in sorted(set(zip(more["version"], more["level"].astype(int))))) + ")"
        else:
            df = derived[derived["iso3"] == iso]
            gaps = pcode_gaps(iso, df, versions)
            if download_all or (gaps and not no_download):
                df = load_cod_pcodes(iso)
                source[iso] = "source.coop" if download_all else \
                    "source.coop (change table lacks " + ", ".join(f"{v}/admin{lv}" for v, lv in gaps) + ")"
            else:
                source[iso] = "change table + global_pcodes" + \
                    (" (missing " + ", ".join(f"{v}/admin{lv}" for v, lv in gaps) + ")" if gaps else "")
        df = df[["version", "level", "pcode", "names"]].copy()
        df["level"] = df["level"].astype(int)
        df.insert(0, "iso3", iso)
        parts.append(df)
    table = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["iso3", "version", "level", "pcode", "names"])
    return table, source


def pcode_sets(pcodes: pd.DataFrame) -> dict[str, dict[int, set[str]]]:
    """version -> admin level -> set of P-codes."""
    sets: dict[str, dict[int, set[str]]] = {}
    for r in pcodes.itertuples(index=False):
        sets.setdefault(r.version, {}).setdefault(int(r.level), set()).add(r.pcode)
    return sets


def choose_version(g: pd.DataFrame, cands: list[str], sets: dict[str, dict[int, set[str]]]) -> tuple[str, str]:
    """(final version, note) for a template with several candidates: every row's (OneGMS_AdminLevel,
    OneGMS_PCode) is looked up in each candidate version; the version with the most matched rows wins.
    A tie (the versions share these P-codes) takes the newest tied version."""
    pairs = [(int(l), p) for l, p in zip(g["OneGMS_AdminLevel"], g["OneGMS_PCode"]) if p]
    if not pairs:
        return "", f"Several candidates ({', '.join(cands)}) but no OneGMS row has a P-code: cannot compare."
    total = Counter(l for l, _ in pairs)
    parts, score, missed = [], {}, {}
    for v in cands:
        vs = sets.get(v)
        if vs is None:
            parts.append(f"{v}: no P-codes available (not on source.coop, or not cached)")
            continue
        hit = Counter(l for l, p in pairs if p in vs.get(l, ()))
        n = sum(hit.values())
        score[v] = n
        missed[v] = sorted({f"{p} (admin{l})" for l, p in pairs if p not in vs.get(l, ())})
        by_level = ", ".join(f"admin{l} {hit[l]}/{total[l]}" for l in sorted(total))
        parts.append(f"{v} {n}/{len(pairs)} rows matched ({100 * n / len(pairs):.1f}%; {by_level})")
    head = "P-code comparison: " + "; ".join(parts) + "."
    if not score:
        return "", head + " No candidate has P-codes available: no final version."
    best = max(score.values())
    winners = [v for v in cands if score.get(v) == best]
    final = max(winners, key=lambda v: int(v[1:]))
    if len(winners) == 1:
        concl = f" {final} matches the most rows -> final {final}."
    else:
        concl = (f" {' and '.join(winners)} match the same rows (their P-codes are identical for this template),"
                 f" so the P-codes cannot tell them apart -> final {final} (newest of the tied versions).")
    share = 100 * best / len(pairs)
    if share < LOW_MATCH_PCT:
        sample = missed[final][:3]
        more = len(missed[final]) - len(sample)
        concl += (f" WARNING: even {final} matches only {share:.1f}% of rows; the OneGMS P-codes may not follow"
                  f" the COD. Not found in {final}: {', '.join(sample)}" + (f" (+{more} more)" if more > 0 else "") + ".")
    return final, head + concl


# ------------------------------------------------------------------
# Year window vs version intervals
# ------------------------------------------------------------------

def coverage(year: int, intervals: dict[str, tuple[date, date | None]]):
    ws, we = date(year, 1, 1), date(year + 1, 1, 1)
    cands, pieces = [], []
    for v in sorted(intervals, key=lambda x: int(x[1:])):
        s, e = intervals[v]
        lo, hi = max(s, ws), min(e or we, we)
        if lo < hi:
            cands.append(v)
            pieces.append((lo, hi))
    pieces.sort()
    merged: list[list[date]] = []
    for lo, hi in pieces:
        if merged and lo <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    covered = sum((hi - lo).days for lo, hi in merged)
    gaps, cur = [], ws
    for lo, hi in merged:
        if lo > cur:
            gaps.append((cur, lo))
        cur = max(cur, hi)
    if cur < we:
        gaps.append((cur, we))
    year_days = (we - ws).days
    if not cands:
        v, direction = nearest_version(ws, we, intervals)
        status = f"NO_INTERSECTION_NEAREST_{direction}"
        cands = [v] if v else []
    elif covered < year_days:
        status = "PARTIAL_MATCH"
    elif len(cands) == 1:
        status = "UNIQUE_MATCH"
    else:
        status = "MULTIPLE_MATCH"
    gap_txt = "; ".join(f"{a.isoformat()}..{b.isoformat()}" for a, b in gaps)
    return ws, we, cands, covered, year_days, gap_txt, status


def nearest_version(ws: date, we: date, intervals: dict[str, tuple[date, date | None]]) -> tuple[str, str]:
    """Version for a year that no version covers: the nearest version that ended BEFORE the year;
    only if there is none, the nearest version that starts AFTER it. Returns (version, OLDER|NEWER)."""
    older = [v for v, (s, e) in intervals.items() if e is not None and e <= ws]
    if older:
        return max(older, key=lambda v: (intervals[v][1], int(v[1:]))), "OLDER"
    newer = [v for v, (s, e) in intervals.items() if s >= we]
    if newer:
        return min(newer, key=lambda v: (intervals[v][0], int(v[1:]))), "NEWER"
    return "", "NONE"


def country_rule(token: str) -> str:
    if not token:
        return "no ISO3 in CHFProjectCode"
    if token in CODE_TOKEN_TO_ISO3:
        return f"CHFProjectCode token {token} -> {CODE_TOKEN_TO_ISO3[token]}"
    return "CHFProjectCode"


def build_table(og: pd.DataFrame, cod: pd.DataFrame, pcodes_for=None) -> pd.DataFrame:
    """pcodes_for(iso3) -> P-code table (version, level, pcode, names); default: load_cod_pcodes (source.coop)."""
    og = og.copy()
    og["OneGMS_AdminLevel"] = og["OneGMS_AdminLevel"].fillna("")
    og["OneGMS_PCode"] = og["OneGMS_PCode"].fillna("")
    cod_by_iso = {k: g for k, g in cod.groupby("iso3")}
    sets_by_iso: dict[str, dict[str, dict[int, set[str]]]] = {}  # P-codes, loaded only for countries that need them
    rows = []
    keys = ["PooledFundName", "PooledFundId", "_iso3", "AllocationYear", "LocationMappedCode"]
    for (fname, fid, iso, ay, lmc), g in og.groupby(keys, dropna=False, sort=True):
        year = g["_master_year"].iloc[0]
        cod_iso = cod_by_iso.get(iso)
        base = {
            "Fund ID": fid, "Pooled fund": fname, "ISO3": iso,
            "AllocationYear": ay, "LocationMappedCode": lmc,
            "Location records": len(g),
            "pcode_rows": int((g["OneGMS_PCode"] != "").sum()),
            "Country match rule": country_rule(g["_token"].iloc[0]),
        }
        if pd.isna(year):
            rows.append({**base, "Mapping status": "NO_MASTER_YEAR",
                         "note": "LocationMappedCode is not a year: no COD version."})
            continue
        ws, we = date(int(year), 1, 1), date(int(year) + 1, 1, 1)
        if cod_iso is None or cod_iso.empty:
            rows.append({**base, "Mapping status": "NO_COD_DATA",
                         "note": f"{iso or 'country'} is not in the HDX COD version table: no COD version."})
            continue
        intervals, _, _, latest = version_intervals(cod_iso)
        _, _, cands, _, _, _, status = coverage(int(year), intervals)
        if len(cands) > 1:
            if iso not in sets_by_iso:
                print(f"  {iso}: comparing P-codes of candidate versions ...")
                sets_by_iso[iso] = pcode_sets(pcodes_for(iso) if pcodes_for else load_cod_pcodes(iso, False))
            final, note = choose_version(g, cands, sets_by_iso[iso])
        else:
            final = cands[0] if cands else ""
            note = (f"Only one candidate by date ({status}): {final}." if final
                    else "No COD version found for this year.")
        rows.append({**base, "final_cod_version": final, "note": note,
                     "Latest COD version": latest,
                     "Candidate historical COD version(s)": ", ".join(cands),
                     "Candidate version validity": "; ".join(
                         f"{v} {intervals[v][0]}..{intervals[v][1] or 'open'}" for v in cands if v in intervals),
                     "Mapping status": status})
    out = pd.DataFrame(rows).reindex(columns=OUT_COLUMNS)
    out["_ay"] = pd.to_numeric(out["AllocationYear"], errors="coerce")
    out["_lmc"] = pd.to_numeric(out["LocationMappedCode"], errors="coerce")
    return out.sort_values(["Pooled fund", "_ay", "_lmc"]).drop(columns=["_ay", "_lmc"])


# ------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fund", default="", help="PoolfundCodeAbbrv, e.g. MLI86 (default: all funds)")
    ap.add_argument("--refresh-pcodes", action="store_true",
                    help="has no effect: P-codes are always downloaded from source.coop (nothing is cached)")
    ap.add_argument("--use-cache", action="store_true",
                    help="reuse the newest output/cod_versions_hdx_<ts>.csv instead of building a new one from HDX (default: build every run)")
    args = ap.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    tag = args.fund or "ALL"

    # The OneGMS extract is always pulled fresh from the CBPF API (no local CSV is read).
    og_path = OUT_DIR / f"onegms_locations_{tag}_{ts}.csv"
    print(f"Calling CBPF API (fund={tag}) ...")
    fetch_onegms(args.fund, og_path)
    raw = pd.read_csv(og_path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    add_level_columns(raw).to_csv(og_path, index=False, encoding="utf-8-sig")  # API columns + the two level columns
    print(f"OneGMS saved (with OneGMS_AdminLevel, OneGMS_PCode first): {og_path}")

    og = load_onegms(og_path)
    noiso = og[og["_iso3"] == ""]
    if len(noiso):
        print(f"WARNING: {len(noiso)} rows have no ISO3 in CHFProjectCode "
              f"(funds: {sorted(noiso['PooledFundName'].unique())})")
    iso3s = sorted(set(og["_iso3"]) - {""})
    cod = load_cod_versions(iso3s, args.use_cache)  # default: build a new cod_versions_hdx_<ts>.csv from HDX, then map from it

    table = build_table(og, cod, (lambda iso: load_cod_pcodes(iso, True)) if args.refresh_pcodes else None)
    out = OUT_DIR / f"onegms_location_master_year_cod_versions_{tag}_{ts}.csv"
    table.to_csv(out, index=False, encoding="utf-8-sig", quoting=csv.QUOTE_MINIMAL)
    print(f"\n{len(table)} rows -> {out}")
    print(table["Mapping status"].value_counts().to_string())


if __name__ == "__main__":
    main()
