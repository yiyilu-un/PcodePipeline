"""
Point every OneGMS location row to the P-code of the LATEST COD version.

Flow (run_pipeline.py step 6, and this script's CLI)
    a. map_distinct: the DISTINCT locations (onegms_distinct_locations.csv, one row per fund x LocationMappedCode x
       level x location) get MAP_COLUMNS. COD_SourceVersion = final_cod_version of the template
       (location_master_year_cod_versions). The change table (old_version = COD_SourceVersion -> latest, same
       adm_level) is searched for old_code = OneGMS_PCode_Upgraded, then old_code = LocationPCode; the code found is
       COD_OldPCode and old_name, new_code, new_name, relationship_class, match_method, a_in_b, b_in_a, similarity are
       copied from the change table ("|"-joined for several rows). Neither code found -> the location name is looked
       up in the source version (same level, exact name) and its P-code is used; COD_ManualReview says
       "matched by name: ...". Not found -> these stay empty.
    b. lookup_to_rows: every row of onegms_locations_levels.csv gets the COD_* columns of its distinct location
       (key: PooledFundId, LocationMappedCode, OneGMS_locationName, coordinates of the finest level, OneGMS_PCode,
       OneGMS_AdminLevel) -> onegms_cod_mapped.csv. The original columns are kept unchanged.
    map_country (below) is the older row-by-row mapping with the date-candidate fallback; it is kept for
    run_pipeline_chained.py / compare_mapping_methods.py.

Rule
    1. Reference = the FINEST level of the row (last part of LocationPath, e.g.
       Mali > Bandiagara > Bankass > Bankass -> Location3PCode). The P-code is the key; the
       LocationNName only confirms it (case/accents ignored, similar spelling accepted).
    2. Source COD version = final_cod_version of the fund x LocationMappedCode (version table).
       (map_country only: the date candidates, best-fitting first, are tried one after another.)
    3. If the latest COD has no such level (e.g. Mali admin3), the row is NOT mapped.
    4. The P-code is looked up in the change table (source version -> latest) for the new
       P-code(s), name(s), relationship and area share.
    5. A split (several new codes) is placed by the location's map point (resolve_splits.py): COD_SplitPCode is
       the new unit the point falls in; COD_SplitMethod says how, or why it could not be placed.
    Everything that cannot be mapped cleanly is explained in COD_ManualReview.

Added columns
    COD_SourceVersion   COD version the OneGMS P-code belongs to (e.g. v02)
    COD_LatestVersion   version behind `latest` (e.g. v03)
    COD_OldPCode        P-code found in the source COD version: OneGMS_PCode, or else OneGMS_PCode_Upgraded
                        (digit-only code with the fund's prefix, e.g. 3008 -> AF3008); the mapping starts from it
    COD_NewPCode        new P-code(s) in the latest version; several = split, "|"-separated
    COD_NewName         name(s) of the new P-code(s), same order
    COD_Relationship    unchanged | renamed | modified | relocated | split | merge | complex |
                        removed | same_as_latest
    COD_AreaShare       share of the old unit's AREA in each new unit, same order (geographic
                        only, not beneficiaries/budget; only units above the threshold are listed)
    COD_ManualReview    empty = OK; otherwise the reason a person must check the row

Inputs (defaults: newest file in output/)
    onegms_locations_*.csv                      OneGMS extract (raw, or with the OneGMS_* level columns)
    onegms_location_master_year_cod_versions_ALL_*.csv   version table (build_onegms_cod_candidate_mapping.py)
    output/cod_change/cod_change_master.parquet change table (build_cod_change_master*.py)
    source.coop                                 P-codes + names per version (downloaded; the pipeline passes them in)

Results are candidates based on unvalidated COD change tables.

Usage
    python scripts/map_onegms_pcodes_to_latest.py --iso3 MLI
Output: output/onegms_distinct_locations_mapped_<ISO3>_<ts>.csv and output/onegms_cod_mapped_<ISO3>_<ts>.csv
"""

from __future__ import annotations

import argparse
import difflib
import re
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

import duckdb
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_onegms_cod_candidate_mapping as vt  # noqa: E402  (iso3_from_code, source.coop helpers)
import extract_onegms_distinct_locations as distinct  # noqa: E402  (distinct table + lookup key)
import resolve_splits as rs  # noqa: E402  (splits placed by map point)

BASE_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = BASE_DIR / "output"


def find_change_master() -> Path:
    """The newest change table: output/cod_change_<ts>/cod_change_master.parquet (build_cod_change_master_v2.py)
    or the older output/cod_change/cod_change_master.parquet, whichever was written last."""
    found = [p for p in [*OUT_DIR.glob("cod_change_*/cod_change_master.parquet"),
                         OUT_DIR / "cod_change" / "cod_change_master.parquet"] if p.exists()]
    return max(found, key=lambda p: p.stat().st_mtime) if found else OUT_DIR / "cod_change" / "cod_change_master.parquet"


CHANGE_MASTER = find_change_master()
MAX_LEVEL = 6
SIMILAR = 0.85  # difflib ratio for "similar name" (Bandiangara ~ Bandiagara)

NEW_COLUMNS = [
    "COD_SourceVersion", "COD_LatestVersion", "COD_OldPCode", "COD_NewPCode", "COD_NewName",
    "COD_Relationship", "COD_AreaShare", "COD_ManualReview",
]


# columns of the pipeline path (map_distinct / lookup_to_rows): the change-table fields are copied as they are
CHANGE_FIELDS = ["old_name", "new_code", "new_name", "relationship_class", "match_method", "a_in_b", "b_in_a",
                 "similarity"]
# COD_SplitPCode / COD_SplitName / COD_SplitMethod: filled by resolve_splits.resolve (split placed by map point)
MAP_COLUMNS = ["COD_SourceVersion", "COD_LatestVersion", "COD_OldPCode", *CHANGE_FIELDS, *rs.SPLIT_COLUMNS,
               "COD_ManualReview"]
NUMERIC_FIELDS = {"a_in_b", "b_in_a", "similarity"}


def newest(pattern: str) -> Path:
    files = sorted(OUT_DIR.glob(pattern), key=lambda p: p.stat().st_mtime)
    if not files:
        raise SystemExit(f"No file matching output/{pattern}")
    return files[-1]


def vnum(v: str) -> int:
    return int(v[1:])


def norm(s) -> str:
    if s is None or (isinstance(s, float) and pd.isna(s)):
        return ""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)


# ------------------------------------------------------------------
# COD P-codes and names per version (source.coop)
# ------------------------------------------------------------------

def load_cod_pcodes(iso3: str, refresh: bool = False) -> pd.DataFrame:
    """version, level, pcode, names for every vNN folder (shared with build_onegms_cod_candidate_mapping.py)."""
    return vt.load_cod_pcodes(iso3, refresh)


class Cod:
    def __init__(self, pcodes: pd.DataFrame, latest_version: str):
        self.latest = latest_version
        self.versions = sorted(pcodes["version"].unique(), key=vnum)
        self.idx: dict[tuple[str, int, str], list[str]] = {}
        for r in pcodes.itertuples(index=False):
            self.idx[(r.version, int(r.level), r.pcode)] = [n for n in r.names.split("|") if n]
        self.levels_latest = {int(l) for v, l in zip(pcodes["version"], pcodes["level"]) if v == latest_version}
        self.by_name: dict[tuple[str, int, str], list[str]] = {}
        for (ver, lvl, pcode), names in self.idx.items():
            for n in {norm(x) for x in names} - {""}:
                self.by_name.setdefault((ver, lvl, n), []).append(pcode)

    def find_by_name(self, ver: str, lvl: int, name: str, parent: str = "") -> tuple[str, str]:
        """(pcode, "") for the one P-code of version ver, level lvl whose name equals name (case, accents and
        punctuation ignored; no fuzzy matching). Several such P-codes: the one under parent (its code starts with the
        parent's upgraded P-code), else ("", why). None: ("", why)."""
        found = sorted(set(self.by_name.get((ver, lvl, norm(name)), [])))
        if len(found) > 1 and parent:
            found = [c for c in found if c.startswith(parent)] or found
        if len(found) == 1:
            return found[0], ""
        if not found:
            return "", f"no admin{lvl} named '{name}' in COD {ver}"
        return "", f"'{name}' is the name of several admin{lvl} units in COD {ver}: {', '.join(found[:5])}"

    def match(self, ver: str, lvl: int, pcode: str, name: str) -> str | None:
        """'name' (same or similar name), 'code_only' (name differs) or None (code not in version)."""
        names = self.idx.get((ver, lvl, pcode))
        if names is None:
            return None
        n = norm(name)
        cand = [norm(x) for x in names]
        if n and (n in cand or any(difflib.SequenceMatcher(None, n, c).ratio() >= SIMILAR for c in cand)):
            return "name"
        return "code_only"

    def name_of(self, ver: str, lvl: int, pcode: str) -> str:
        return (self.idx.get((ver, lvl, pcode)) or [""])[0]


def load_changes(iso3: str, change_master: Path = CHANGE_MASTER) -> pd.DataFrame:
    return duckdb.sql(f"""
        SELECT adm_level, old_version, old_code, old_name, new_code, new_name, relationship_class, match_method,
               a_in_b, b_in_a, similarity
        FROM read_parquet('{change_master.as_posix()}')
        WHERE iso3 = '{iso3.lower()}' AND new_version = 'latest' AND old_code IS NOT NULL
    """).df()


def load_identical(iso3: str, change_master: Path = CHANGE_MASTER) -> set[tuple[int, str]]:
    """(adm_level, old_version) pairs whose comparison with latest was SKIPPED because the two versions are identical,
    from cod_change_runlog.csv next to the change table: status skipped_identical (same file hash), or
    skipped_is_latest ('latest' is a copy of that version; logged without a level, stored as level 0 = every level).
    Only these may be treated as unchanged when the change table has no rows; a missing or failed comparison may not."""
    log = change_master.parent / "cod_change_runlog.csv"
    if not log.exists():
        return set()
    r = pd.read_csv(log, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    r = r[(r["iso3"] == iso3.lower()) & (r["new_version"] == "latest")
          & r["status"].isin(["skipped_identical", "skipped_is_latest"])]
    return {(int(l) if l else 0, v) for l, v in zip(r["adm_level"], r["old_version"])}


# ------------------------------------------------------------------
# Decisions
# ------------------------------------------------------------------

def location_levels(row: pd.Series) -> list[tuple[int, str, str]]:
    out = []
    for l in range(1, MAX_LEVEL + 1):
        p = str(row.get(f"Location{l}PCode", "") or "").strip()
        if p:
            out.append((l, p, str(row.get(f"Location{l}Name", "") or "").strip()))
    return out


def template_version(rows: pd.DataFrame, cod: Cod, date_cands: list[str]) -> str:
    """The date candidate for this template; with several, the one that fits its P-codes + names best."""
    allowed = [v for v in date_cands if v in cod.versions]
    if len(allowed) <= 1:
        return allowed[0] if allowed else ""
    items = {x for _, r in rows.iterrows() for x in location_levels(r)}
    score = {v: sum(1 for l, p, n in items if cod.match(v, l, p, n) == "name") for v in allowed}
    return max(allowed, key=lambda v: (score[v], vnum(v)))


def map_row(row: pd.Series, cod: Cod, changes: dict, pairs_present: set,
            tmpl_version: str, date_cands: list[str], identical: set | None = None) -> dict:
    """identical = load_identical(); None = old behaviour (no change rows for a level/version means identical)."""
    out = {"COD_LatestVersion": cod.latest}
    levels = location_levels(row)
    if not levels:
        return {**out, "COD_ManualReview": "no P-code in the row"}

    l, p, n = levels[-1]  # finest level = reference
    order = [v for v in dict.fromkeys([tmpl_version] + date_cands) if v and v in cod.versions]
    out.update({"COD_OldPCode": p, "COD_SourceVersion": order[0] if order else ""})
    if not order:
        return {**out, "COD_ManualReview": "no COD version for this country / LocationMappedCode"}
    if l not in cod.levels_latest:
        return {**out, "COD_ManualReview":
                f"admin{l} does not exist in latest COD {cod.latest}: not mapped"}

    # the P-code is looked up as OneGMS_PCode first, then as OneGMS_PCode_Upgraded (prefix added, e.g. 3008 -> AF3008);
    # the one found in the source version becomes COD_OldPCode and is mapped from there
    up = str(row.get("OneGMS_PCode_Upgraded", "") or "").strip()
    codes = [p] + ([up] if up and up != p and str(row.get("OneGMS_AdminLevel", "")) == str(l) else [])
    tries = [(c, v) for c in codes for v in order]
    found = next(((c, v, "name") for c, v in tries if cod.match(v, l, c, n) == "name"), None) \
        or next(((c, v, "code_only") for c, v in tries if cod.match(v, l, c, n)), None)
    if not found:
        msg = f"{'/'.join(codes)} '{n}' not found in COD {'/'.join(order)} admin{l}"
        if any(cod.match(cod.latest, l, c, n) == "name" for c in codes):
            msg += f"; the same code+name exists in latest {cod.latest} (OneGMS may have used newer codes)"
        return {**out, "COD_ManualReview": msg}

    p, src, how = found
    out.update({"COD_OldPCode": p, "COD_SourceVersion": src})
    review = []
    if how == "code_only":
        review.append(f"name differs: OneGMS '{n}' vs COD {src} '{cod.name_of(src, l, p)}'")

    if (l, src) not in pairs_present and src != cod.latest and identical is not None \
            and (l, src) not in identical and (0, src) not in identical:
        # no change rows, and the run log does not say the versions are identical: the comparison is missing or failed
        return {**out, "COD_ManualReview": "; ".join(review + [
            f"no comparison {src}->latest admin{l} in the change table (see cod_change_runlog.csv)"])}
    if src == cod.latest or (l, src) not in pairs_present:
        # same version as latest, or no change rows because the two versions are identical
        return {**out, "COD_NewPCode": p, "COD_NewName": cod.name_of(cod.latest, l, p) or n,
                "COD_Relationship": "same_as_latest", "COD_AreaShare": "1",
                "COD_ManualReview": "; ".join(review)}

    rel = changes.get((l, src, p))
    if rel is None or rel.empty:
        return {**out, "COD_ManualReview": "; ".join(review + [f"{p} not in change table {src}->latest admin{l}"])}
    rel = rel.sort_values("a_in_b", ascending=False, na_position="last")
    if "merge" in set(rel["relationship_class"]):
        # business rule 3: a merge is accepted automatically only when the name AND the map point agree;
        # the map point is not checked yet, so every merge goes to review for now
        review.append("merge: rule 3 needs name + map point check (not implemented yet)")
    new = rel[rel["new_code"].notna()]
    if new.empty:
        return {**out, "COD_Relationship": "removed",
                "COD_ManualReview": "; ".join(review + ["no unit of the latest COD overlaps it enough (removed)"])}
    return {**out,
            "COD_NewPCode": "|".join(new["new_code"]),
            "COD_NewName": "|".join(new["new_name"].fillna("")),
            "COD_Relationship": "|".join(sorted(set(rel["relationship_class"]))),
            "COD_AreaShare": "|".join("" if pd.isna(x) else f"{x:.3f}" for x in new["a_in_b"]),
            "COD_ManualReview": "; ".join(review)}


def map_country(og_all: pd.DataFrame, vtab: pd.DataFrame, versions: pd.DataFrame, iso3: str,
                refresh: bool = False, change_master: Path = CHANGE_MASTER,
                pcodes: pd.DataFrame | None = None) -> pd.DataFrame:
    """The OneGMS rows of iso3 (country from CHFProjectCode) with the COD_* columns appended.
    vtab = version table (onegms_location_master_year_cod_versions), versions = COD version table (HDX)."""
    orig_cols = list(og_all.columns)
    og = og_all[og_all["CHFProjectCode"].map(vt.iso3_from_code) == iso3].copy()
    if og.empty:
        return og.reindex(columns=orig_cols + NEW_COLUMNS)

    vt_iso = vtab[vtab["ISO3"] == iso3]
    cands_by_tmpl = {(r["Fund ID"], r["LocationMappedCode"]): r["Candidate historical COD version(s)"]
                     for _, r in vt_iso.iterrows()}

    latest = versions.loc[(versions["iso3"] == iso3) & (versions["status"] == "LATEST"), "version"]
    if latest.empty:
        for c in NEW_COLUMNS:
            og[c] = ""
        og["COD_ManualReview"] = f"no COD for {iso3} in the HDX COD version table"
        return og[orig_cols + NEW_COLUMNS]

    cod = Cod(pcodes if pcodes is not None else load_cod_pcodes(iso3, refresh), latest.iloc[0])
    ch = load_changes(iso3, change_master)
    changes = {k: g for k, g in ch.groupby(["adm_level", "old_version", "old_code"])}
    pairs_present = set(zip(ch["adm_level"], ch["old_version"]))
    identical = load_identical(iso3, change_master)

    results = {}
    for (fid, lmc), tg in og.groupby(["PooledFundId", "LocationMappedCode"], sort=False):
        date_cands = [v for v in cands_by_tmpl.get((fid, lmc), "").split(", ") if v]
        tv = template_version(tg, cod, date_cands)
        for idx, row in tg.iterrows():
            results[idx] = map_row(row, cod, changes, pairs_present, tv, date_cands, identical)

    add = pd.DataFrame.from_dict(results, orient="index").reindex(index=og.index, columns=NEW_COLUMNS)
    return pd.concat([og[orig_cols], add], axis=1)


# ------------------------------------------------------------------
# Pipeline path: map the distinct locations, then look every OneGMS row up
# ------------------------------------------------------------------

def final_versions(vtab: pd.DataFrame, iso3: str) -> dict[tuple[str, str], str]:
    """(Fund ID, LocationMappedCode) -> final_cod_version from location_master_year_cod_versions. The table has one row
    per AllocationYear; if the years of a template disagree, the versions are returned "|"-joined (map_distinct then
    sends the template to review)."""
    v = vtab[vtab["ISO3"] == iso3]
    out = {}
    for k, g in v.groupby(["Fund ID", "LocationMappedCode"]):
        vals = sorted(set(g["final_cod_version"].fillna("").astype(str).str.strip()) - {""})
        out[k] = "|".join(vals)
    return out


def _fmt(field: str, x) -> str:
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return ""
    return f"{x:.3f}" if field in NUMERIC_FIELDS else str(x)


def name_note(missing: str, name: str, ver: str, code: str) -> str:
    """Review text of a location found by its name (ingest.REASONS: NAME_MATCH)."""
    return f"matched by name: {missing}, '{name}' is {code} in COD {ver}"


def lookup_change(changes: dict, level: int, src: str, codes: list[str]) -> tuple[str, pd.DataFrame | None]:
    """The first code of `codes` that is an old_code of the change table src -> latest at this level, and its rows
    (sorted by a_in_b, largest first). ("", None) when none of the codes is there."""
    for c in codes:
        rows = changes.get((level, src, c))
        if rows is not None and not rows.empty:
            return c, rows.sort_values("a_in_b", ascending=False, na_position="last")
    return "", None


def map_distinct(dist: pd.DataFrame, vtab: pd.DataFrame, versions: pd.DataFrame, iso3: str,
                 refresh: bool = False, change_master: Path = CHANGE_MASTER,
                 pcodes: pd.DataFrame | None = None) -> pd.DataFrame:
    """The distinct locations of iso3 (extract_onegms_distinct_locations) with MAP_COLUMNS appended.

    COD_SourceVersion = final_cod_version of the template (version table). The change table is searched for
    old_version = COD_SourceVersion, new_version = latest, adm_level = adminLevel and
        old_code = OneGMS_PCode_Upgraded, and if that has no row, old_code = LocationPCode.
    The code found is COD_OldPCode; old_name, new_code, new_name, relationship_class, match_method, a_in_b, b_in_a,
    similarity are copied from its rows ("|"-joined when there are several, largest a_in_b first).
    Neither code found -> the location NAME is looked up in COD_SourceVersion at the same level (exact name, case /
    accents / punctuation ignored, no fuzzy matching; several units with the name: the one under the OneGMS parent).
    The one P-code found is looked up in the change table as above and COD_ManualReview starts with "matched by
    name: ..." (e.g. Sudan SU1701 Adila, v02: SU1701 not in v02, Adila is SD05139 in v02 -> latest SD05139).
    Nothing found -> COD_OldPCode and these fields stay empty; COD_ManualReview says why.
    Source version = latest, or the run log says source and latest are identical (no change rows exist):
    identity mapping (new_code = the code, relationship_class same_as_latest, a_in_b = b_in_a = 1,
    match_method identical_version, similarity = 1), if the code exists in the latest COD, else if the name does
    (same name rule, "matched by name: ...")."""
    orig_cols = list(dist.columns)
    d = dist[dist["ISO3"] == iso3].copy()
    if d.empty:
        return d.reindex(columns=orig_cols + MAP_COLUMNS)

    latest = versions.loc[(versions["iso3"] == iso3) & (versions["status"] == "LATEST"), "version"]
    if latest.empty:
        for c in MAP_COLUMNS:
            d[c] = ""
        d["COD_ManualReview"] = f"no COD for {iso3} in the HDX COD version table"
        return d[orig_cols + MAP_COLUMNS]

    cod = Cod(pcodes if pcodes is not None else load_cod_pcodes(iso3, refresh), latest.iloc[0])
    ch = load_changes(iso3, change_master)
    changes = {(int(k[0]), k[1], k[2]): g for k, g in ch.groupby(["adm_level", "old_version", "old_code"])}
    pairs_present = {(int(l), v) for l, v in zip(ch["adm_level"], ch["old_version"])}
    identical = load_identical(iso3, change_master)
    final = final_versions(vtab, iso3)

    results = {}
    for idx, r in d.iterrows():
        src = final.get((r["PooledFundId"], r["LocationMappedCode"]), "")
        lvl = str(r["adminLevel"]).strip()
        out = {"COD_SourceVersion": src, "COD_LatestVersion": cod.latest}
        codes = list(dict.fromkeys(c for c in (str(r["OneGMS_PCode_Upgraded"]).strip(),
                                                str(r["LocationPCode"]).strip()) if c))
        if not lvl or not codes:
            results[idx] = {**out, "COD_ManualReview": "no P-code in the row"}
            continue
        if not src:
            results[idx] = {**out, "COD_ManualReview": "no final_cod_version for this fund / LocationMappedCode"}
            continue
        if "|" in src:
            results[idx] = {**out, "COD_ManualReview": f"final_cod_version differs between allocation years: {src}"}
            continue
        l = int(lvl)
        parent = str(r.get("OneGMS_ParentPCode_Upgraded", "") or "").strip()
        if l not in cod.levels_latest:
            results[idx] = {**out, "COD_ManualReview": f"admin{l} does not exist in latest COD {cod.latest}"}
            continue

        if src == cod.latest or (l, src) in identical or (0, src) in identical:
            # no change rows exist: source and latest are the same data
            code = next((c for c in codes if (cod.latest, l, c) in cod.idx), "")
            review = ""
            if not code:
                missing = f"{'/'.join(codes)} not in latest COD {cod.latest} admin{l} (source {src} = latest)"
                code, why = cod.find_by_name(cod.latest, l, r["LocationName"], parent)
                if not code:
                    results[idx] = {**out, "COD_ManualReview": f"{missing}, {why}"}
                    continue
                review = name_note(missing, r["LocationName"], cod.latest, code)
            results[idx] = {**out, "COD_OldPCode": code, "old_name": cod.name_of(cod.latest, l, code),
                            "new_code": code, "new_name": cod.name_of(cod.latest, l, code),
                            "relationship_class": "same_as_latest", "match_method": "identical_version",
                            "a_in_b": "1.000", "b_in_a": "1.000", "similarity": "1.000", "COD_ManualReview": review}
            continue
        if (l, src) not in pairs_present:
            results[idx] = {**out, "COD_ManualReview":
                            f"no comparison {src}->latest admin{l} in the change table (see cod_change_runlog.csv)"}
            continue

        code, rows = lookup_change(changes, l, src, codes)
        review = []
        if rows is None:
            missing = f"{'/'.join(codes)} not in change table {src}->latest admin{l}"
            code, why = cod.find_by_name(src, l, r["LocationName"], parent)
            if code:
                code, rows = lookup_change(changes, l, src, [code])
                why = "" if rows is not None else f"'{r['LocationName']}' is {code} in COD {src}, " \
                                                  f"which is not in the change table either"
            if rows is None:
                results[idx] = {**out, "COD_ManualReview": f"{missing}, {why}" if why else missing}
                continue
            review.append(name_note(missing, r["LocationName"], src, code))
        res = {**out, "COD_OldPCode": code}
        for f in CHANGE_FIELDS:
            res[f] = "|".join(_fmt(f, x) for x in rows[f])
        rels = set(rows["relationship_class"].dropna())
        if rows["new_code"].isna().all():
            review.append("removed: no unit of the latest COD overlaps it enough")
        for rel in ("merge", "split", "complex"):
            if rel in rels:
                review.append(f"{rel}: check")
        old_name = str(rows["old_name"].dropna().iloc[0]) if rows["old_name"].notna().any() else ""
        n1, n2 = norm(r["LocationName"]), norm(old_name)
        if n1 and n2 and n1 != n2 and difflib.SequenceMatcher(None, n1, n2).ratio() < SIMILAR:
            review.append(f"name differs: OneGMS '{r['LocationName']}' vs COD {src} '{old_name}'")
        res["COD_ManualReview"] = "; ".join(review)
        results[idx] = res

    add = pd.DataFrame.from_dict(results, orient="index").reindex(index=d.index, columns=MAP_COLUMNS).fillna("")
    return pd.concat([d[orig_cols], add], axis=1)


def lookup_to_rows(levels: pd.DataFrame, dist_mapped: pd.DataFrame) -> pd.DataFrame:
    """Every row of onegms_locations_levels whose country is in dist_mapped, with the COD_* columns of its distinct
    location at the row's FINEST level (key = distinct.KEY; the distinct table holds every level). A row without any
    P-code (empty OneGMS_AdminLevel) is not looked up: COD_ManualReview = "no P-code in the row".
    Row order and original columns are kept."""
    k = distinct.keyed(levels)
    keep = k["ISO3"].isin(set(dist_mapped["ISO3"]))
    k, rows = k[keep], levels[keep]
    m = k[distinct.KEY].merge(dist_mapped[distinct.KEY + MAP_COLUMNS], on=distinct.KEY, how="left",
                              validate="many_to_one", indicator=True)
    m.index = rows.index
    no_pcode = k["adminLevel"] == ""
    lost = int(((m["_merge"] != "both") & ~no_pcode).sum())
    if lost:
        raise RuntimeError(f"{lost} OneGMS rows have no distinct location to look up (key {distinct.KEY})")
    m.loc[no_pcode, MAP_COLUMNS] = ""
    m.loc[no_pcode, "COD_ManualReview"] = "no P-code in the row"
    return pd.concat([rows, m[MAP_COLUMNS]], axis=1)


def print_summary(out: pd.DataFrame) -> None:
    print(out.groupby(["LocationMappedCode", "COD_SourceVersion"], dropna=False).size().to_string())
    rel = "relationship_class" if "relationship_class" in out.columns else "COD_Relationship"
    print(out[rel].value_counts(dropna=False).to_string())
    review = out["COD_ManualReview"].fillna("")
    print(f"\nmanual review: {(review != '').sum()} of {len(out)} rows")
    print(review[review != ""].str.replace(r"[A-Z]{2}\d+ '[^']*'", "<code>", regex=True)
          .value_counts().head(10).to_string())


# ------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--iso3", required=True, help="country to map, e.g. MLI")
    ap.add_argument("--onegms-csv", help="default: newest output/onegms_locations_*.csv")
    ap.add_argument("--version-table", help="default: newest output/onegms_location_master_year_cod_versions_ALL_*.csv")
    ap.add_argument("--refresh-cod", action="store_true", help="re-download COD P-codes from source.coop")
    args = ap.parse_args()
    iso3 = args.iso3.upper()

    og_path = Path(args.onegms_csv) if args.onegms_csv else newest("onegms_locations_*.csv")
    vt_path = Path(args.version_table) if args.version_table else newest("onegms_location_master_year_cod_versions_ALL_*.csv")
    og_path = og_path if og_path.is_absolute() else BASE_DIR / og_path
    vt_path = vt_path if vt_path.is_absolute() else BASE_DIR / vt_path
    print(f"OneGMS:        {og_path}\nVersion table: {vt_path}\nChange table:  {CHANGE_MASTER}")

    og_all = pd.read_csv(og_path, dtype=str, keep_default_na=False, na_filter=False, encoding="utf-8-sig")
    vtab = pd.read_csv(vt_path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    versions = pd.read_csv(vt.latest_cod_versions_path(), dtype=str, keep_default_na=False, encoding="utf-8-sig")

    if "OneGMS_AdminLevel" not in og_all.columns:
        og_all = vt.add_level_columns(og_all)
    dist = map_distinct(distinct.distinct_locations(og_all), vtab, versions, iso3, args.refresh_cod)
    if dist.empty:
        raise SystemExit(f"No OneGMS rows for {iso3} (from CHFProjectCode) in {og_path.name}")
    dist, facts = rs.resolve(dist, iso3, str(dist["COD_LatestVersion"].iloc[0]))
    if facts:
        print(f"splits: {facts['methods']}")
    out = lookup_to_rows(og_all, dist)
    ts = f"{datetime.now():%Y%m%d_%H%M%S}"
    dist_path = OUT_DIR / f"onegms_distinct_locations_mapped_{iso3}_{ts}.csv"
    out_path = OUT_DIR / f"onegms_cod_mapped_{iso3}_{ts}.csv"
    dist.to_csv(dist_path, index=False, encoding="utf-8-sig")
    out.to_csv(out_path, index=False, encoding="utf-8-sig")
    print(f"\n{len(dist)} distinct locations -> {dist_path}\n{len(out)} rows -> {out_path}")
    print_summary(out)


if __name__ == "__main__":
    main()
