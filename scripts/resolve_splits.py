"""
Resolve COD splits by map point: which of the new units does the OneGMS location's point fall in?

A split in the change table gives one old P-code several new P-codes (new_code "A|B", a_in_b "0.53|0.47"). The area
share says how the LAND was divided, not where the project is. The business requirements (section 8.1, Ethiopia
SNNP / Kena) place each line by its map point instead. This module does that for the distinct locations.

For every distinct location whose relationship_class contains "split":
    1. the point = LocationLongitude / LocationLatitude (WGS84, the coordinates of that location's level);
    2. a point within CENTROID_KM of the old unit's centroid is treated as "the admin centre", not a project site:
       it cannot tell the new units apart (many OneGMS points are exactly the unit's centroid);
    3. the point must fall inside the OLD unit (COD_SourceVersion, COD_OldPCode); otherwise it is not trusted.
       Often the point AND the name agree on another old unit, i.e. the stored code is wrong (old numbering);
    4. the new unit (latest COD, same level, one of the candidate new codes) that contains the point is the answer.

Added columns (MAP_COLUMNS, before COD_ManualReview)
    COD_SplitPCode   the new P-code the point falls in (empty when not resolved)
    COD_SplitName    its name in the latest COD
    COD_SplitMethod  point_in_new_unit          resolved
                     no_coordinates             no usable point (empty, not a number, 0/0)
                     point_outside_old_unit     the point is not inside the old unit: coordinates not trusted
                     point_at_old_centroid      the point is the old unit's centre (< CENTROID_KM), not a project site
                     point_outside_candidates   inside the old unit, but in none of the candidate new units
                     boundary_missing           a boundary file / P-code is not on source.coop
The change-table columns (new_code, a_in_b, ...) are left unchanged. Resolved: "split: check" is removed from
COD_ManualReview. Not resolved: it becomes "split: <method> (<where the point falls>); largest area share: <code>
(<share>)" - the hint names the new unit the centre falls in, or the old unit the point is really in.

Boundaries come from the source.coop copy of COD-AB (the same data the change table is built from):
    https://data.source.coop/hdx/cod-ab/matched/<iso3>/<version>/<iso3>_admin<N>/<iso3>_admin<N>.parquet
run_pipeline.py passes raw_dir: every file is downloaded into the run's raw/cod_boundaries/, which goes away with the
run (only countries with splits need them). Without raw_dir (this script on its own) the vNN files, which never
change, are kept in output/cod_boundaries_sourcecoop/ and `latest` for one day. The version behind `latest` is read
from the file and checked against COD_LatestVersion.
"""
from __future__ import annotations

import math
import sys
import time
from pathlib import Path

import duckdb
import pandas as pd
import shapely

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_onegms_cod_candidate_mapping as vt  # noqa: E402  (http_get, DATA_URL)

BASE_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = BASE_DIR / "output" / "cod_boundaries_sourcecoop"
CENTROID_KM = 1.0
SPLIT_COLUMNS = ["COD_SplitPCode", "COD_SplitName", "COD_SplitMethod"]
RESOLVED = "point_in_new_unit"


def boundary_file(iso3: str, version: str, level: int, raw_dir: Path | None = None) -> Path:
    """Local copy of one source.coop boundary parquet (downloaded when missing): in raw_dir/cod_boundaries/ when
    given (a pipeline run), else in the cache folder."""
    low = iso3.lower()
    name = f"{low}_admin{level}"
    if raw_dir:
        path = raw_dir / "cod_boundaries" / f"{name}_{version}.parquet"
    elif version == "latest":
        path = CACHE_DIR / "latest" / f"{name}_latest.parquet"
    else:
        path = CACHE_DIR / low / f"{name}_{version}.parquet"
    # `latest` changes when COD publishes a new version: outside a run folder its cache is kept for one day only
    stale = version == "latest" and raw_dir is None and path.exists() and time.time() - path.stat().st_mtime > 86400
    if not path.exists() or stale:
        path.parent.mkdir(parents=True, exist_ok=True)
        data = vt.http_get(f"{vt.DATA_URL}/{low}/{version}/{name}/{name}.parquet")
        tmp = path.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(path)
    return path


class Boundaries:
    """P-code -> (name, geometry) per (version, level) of one country, loaded on first use."""

    def __init__(self, iso3: str, raw_dir: Path | None = None):
        self.iso3, self.raw_dir = iso3, raw_dir
        self.layers: dict[tuple[str, int], dict[str, tuple[str, object]]] = {}
        self.versions: dict[tuple[str, int], str] = {}  # (folder, level) -> version column in the file
        self.files: dict[tuple[str, int], str] = {}

    def get(self, version: str, level: int) -> dict[str, tuple[str, object]] | None:
        key = (version, level)
        if key not in self.layers:
            try:
                path = boundary_file(self.iso3, version, level, self.raw_dir)
            except Exception as e:  # noqa: BLE001  (404 = level/version not on source.coop)
                print(f"    boundary {self.iso3} {version} admin{level} not available: {e}")
                self.layers[key] = None
                return None
            # GeoParquet: without duckdb's spatial extension the geometry column comes back as WKB bytes
            rows = duckdb.sql(f"SELECT adm{level}_pcode, adm{level}_name, version, geometry "
                              f"FROM read_parquet('{path.as_posix()}')").fetchall()
            self.layers[key] = {p: (n or "", shapely.from_wkb(bytes(g))) for p, n, _, g in rows if p and g}
            self.versions[key] = sorted({v for _, _, v, _ in rows if v})[-1] if rows else ""
            self.files[key] = str(path)
        return self.layers[key]


def km_between(a, b) -> float:
    """Great-circle distance in km between two shapely points (lon, lat)."""
    lon1, lat1, lon2, lat2 = map(math.radians, (a.x, a.y, b.x, b.y))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def to_point(lon, lat):
    try:
        x, y = float(str(lon).strip()), float(str(lat).strip())
    except ValueError:
        return None
    if math.isnan(x) or math.isnan(y) or (x == 0 and y == 0) or not (-180 <= x <= 180 and -90 <= y <= 90):
        return None
    return shapely.Point(x, y)


def resolve_one(r: pd.Series, b: Boundaries) -> dict:
    """The SPLIT_COLUMNS for one split distinct location."""
    lvl, src, old = int(r["adminLevel"]), str(r["COD_SourceVersion"]), str(r["COD_OldPCode"])
    cands = [c for c in str(r["new_code"]).split("|") if c]
    pt = to_point(r["LocationLongitude"], r["LocationLatitude"])
    if pt is None:
        return {"COD_SplitMethod": "no_coordinates"}
    new_layer, old_layer = b.get("latest", lvl), b.get(src, lvl)
    if new_layer is None or old_layer is None or old not in old_layer or any(c not in new_layer for c in cands):
        return {"COD_SplitMethod": "boundary_missing"}
    old_geom = old_layer[old][1]
    hit = [c for c in cands if new_layer[c][1].covers(pt)]
    # centre first: the centre of a concave unit (e.g. a coastal city) can lie outside its own outline
    if km_between(pt, old_geom.centroid) < CENTROID_KM:
        return {"COD_SplitMethod": "point_at_old_centroid",
                "_hint": f"the point is the old unit's centre; it falls in {_names(hit, new_layer)}" if hit else ""}
    if not old_geom.covers(pt):
        # often the stored code is wrong, not the point: say which old unit the point (and maybe the name) is in
        where = [p for p, (_, g) in old_layer.items() if g.covers(pt)]
        return {"COD_SplitMethod": "point_outside_old_unit",
                "_hint": f"the point falls in {src} {_names(where, old_layer)}" if where else "the point is outside "
                         f"every {src} admin{lvl} unit"}
    if len(hit) != 1:  # none, or on the shared border of two
        return {"COD_SplitMethod": "point_outside_candidates"}
    return {"COD_SplitPCode": hit[0], "COD_SplitName": new_layer[hit[0]][0], "COD_SplitMethod": RESOLVED}


def _names(codes: list[str], layer: dict) -> str:
    return ", ".join(f"{c} {layer[c][0]}" for c in codes)


def largest_share(r: pd.Series) -> str:
    codes = str(r["new_code"]).split("|")
    shares = str(r["a_in_b"]).split("|")
    return f"{codes[0]} ({shares[0]})" if codes and codes[0] else ""


def resolve(d: pd.DataFrame, iso3: str, latest_version: str, raw_dir: Path | None = None) -> tuple[pd.DataFrame, dict]:
    """d = the mapped distinct locations of one country (map_distinct). Returns d with SPLIT_COLUMNS filled for the
    split rows and COD_ManualReview updated, plus facts for the manifest."""
    d = d.copy()
    for c in SPLIT_COLUMNS:
        if c not in d.columns:
            d[c] = ""
    is_split = d["relationship_class"].fillna("").str.split("|").map(lambda x: "split" in x)
    if not is_split.any():
        return d, {}
    b = Boundaries(iso3, raw_dir)
    for idx in d.index[is_split]:
        r = d.loc[idx]
        res = resolve_one(r, b)
        for c in SPLIT_COLUMNS:
            d.at[idx, c] = res.get(c, "")
        reasons = [x for x in str(r["COD_ManualReview"]).split("; ") if x and x != "split: check"]
        if res["COD_SplitMethod"] != RESOLVED:
            hint = f" ({res['_hint']})" if res.get("_hint") else ""
            reasons.insert(0, f"split: {res['COD_SplitMethod']}{hint}; largest area share: {largest_share(r)}")
        d.at[idx, "COD_ManualReview"] = "; ".join(reasons)
    lv = {f"{v}/admin{l}": ver for (v, l), ver in b.versions.items() if v == "latest"}
    mismatch = {k: v for k, v in lv.items() if v and latest_version and v != latest_version}
    if mismatch:
        print(f"    WARNING {iso3}: source.coop latest is {mismatch}, COD_LatestVersion is {latest_version}")
    return d, {"split_rows": int(is_split.sum()),
               "methods": d.loc[is_split, "COD_SplitMethod"].value_counts().to_dict(),
               "latest_boundary_version": lv, "latest_version_mismatch": mismatch,
               "boundary_files": sorted(set(b.files.values()))}
