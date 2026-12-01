"""
Find splits, merges, renames, recodes and removals between COD-AB versions.
Follows the 8 steps in the 'Finding splits and merges (area overlap)' diagram.

pip install pyogrio geopandas shapely pandas
Run reference.py first to build output/reference_table.gpkg.
Usage:  python split_merge_steps.py ETH 1            # country ISO3, admin level
        python split_merge_steps.py AFG 2 --official afg_old_to_new.csv
"""
import argparse, difflib, re, unicodedata
from pathlib import Path
import pandas as pd, geopandas as gpd, pyogrio, shapely

# ---------------- settings (the rules of thumb) ----------------
MIN_SHARE   = 0.10   # ignore overlaps smaller than 10% (border noise)
ONE_TO_ONE  = 0.85   # one new area holding >=85% of the old one = same place
SAME_CODE   = 0.50   # same code keeps >=50% of the land and name agrees = same place
NAME_AGREE  = 0.85   # name similarity to call two names "the same"
EQUAL_AREA  = 6933   # EPSG:6933, equal-area projection for fair km2

REFERENCE = Path(__file__).resolve().parents[2] / "output" / "reference_table.gpkg"   # built by reference.py


def norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)


def same_name(a, b):
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio() >= NAME_AGREE


# ---------------- STEP 1: prepare the data ----------------
def load_versions(iso3, level):
    """All versions (historic + latest) of one country and admin level, with shapes."""
    allv = pyogrio.read_dataframe(REFERENCE, layer=f"admin{level}", where=f"iso3 = '{iso3}'")
    if allv.empty:
        raise SystemExit(f"no {iso3} admin{level} rows in {REFERENCE}")
    return {v: d.reset_index(drop=True) for v, d in allv.groupby("version")}


# ---------------- STEP 2: official old-to-new table (optional) ----------------
def load_official(path):
    """CSV with columns old_pcode,new_pcode  ->  {old: [new, ...]}"""
    if not path:
        return {}
    t = pd.read_csv(path, dtype=str).dropna()
    return t.groupby("old_pcode")["new_pcode"].agg(lambda s: sorted(set(s))).to_dict()


# ---------------- STEPS 3-5: equal-area, overlap, share ----------------
def overlap_shares(old, new):
    a = old.to_crs(EQUAL_AREA).copy(); b = new.to_crs(EQUAL_AREA).copy()      # step 3
    a["geometry"] = a.geometry.make_valid(); b["geometry"] = b.geometry.make_valid()
    a["old_area"] = a.area
    j = gpd.sjoin(a[["pcode", "old_area", "geometry"]],                          # step 4
                  b[["pcode", "geometry"]].rename(columns={"pcode": "new_pcode"}),
                  predicate="intersects")
    inter = shapely.intersection(a.geometry.values[j.index.values],             # step 5
                                 b.geometry.values[j["index_right"].values])
    j = pd.DataFrame(dict(old_pcode=j["pcode"].values, new_pcode=j["new_pcode"].values,
                          share=shapely.area(inter) / j["old_area"].values))
    j = j.groupby(["old_pcode", "new_pcode"], as_index=False).share.sum()
    return j[j.share >= MIN_SHARE]                                             # drop border noise


# ---------------- STEP 6: classify each old unit ----------------
def classify(old, new, shares, official):
    new_names = dict(zip(new.pcode, new.name)); new_codes = set(new.pcode)
    by_name = new.assign(n=new.name.map(norm)).groupby("n").pcode.agg(list).to_dict()
    sh = {k: g.sort_values("share", ascending=False) for k, g in shares.groupby("old_pcode")}
    raw = {k: dict(zip(g.new_pcode, g.share)) for k, g in sh.items()}      # untouched overlap share
    rows, reached = [], set()
    for r in old.itertuples():
        targets = []
        if r.pcode in official:                                    # official table wins
            news = official[r.pcode]; g = sh.get(r.pcode)
            w = {n: s for n, s in zip(g.new_pcode, g.share)} if g is not None else {}
            tot = sum(w.get(n, 0) for n in news)
            targets = [(n, w.get(n, 0) / tot if tot else 1 / len(news)) for n in news]
        elif r.pcode in sh:
            g = sh[r.pcode]; same = g[g.new_pcode == r.pcode]
            stays = len(same) and same.share.iloc[0] >= SAME_CODE and same_name(r.name, new_names.get(r.pcode))
            if stays and len(g) == 1:                               # keeps its code and nothing went elsewhere
                targets = [(r.pcode, 1.0)]
            elif not stays and g.share.iloc[0] >= ONE_TO_ONE:
                targets = [(g.new_pcode.iloc[0], 1.0)]
            else:
                tot = g.share.sum(); targets = [(n, s / tot) for n, s in zip(g.new_pcode, g.share)]
        elif r.pcode in new_codes:                                  # no shape: same code
            targets = [(r.pcode, 1.0)]
        elif len(by_name.get(norm(r.name), [])) == 1:               # then unique same name
            targets = [(by_name[norm(r.name)][0], 1.0)]

        if not targets:
            rows.append(dict(old_pcode=r.pcode, old_name=r.name, new_pcode=None, new_name=None,
                             share=None, weight=None, relationship="removed"))
            continue
        for n, w in targets:
            if len(targets) > 1:  rel = "split"
            elif n == r.pcode:    rel = "unchanged" if same_name(r.name, new_names.get(n)) else "renamed"
            else:                 rel = "recoded"
            s = raw.get(r.pcode, {}).get(n)
            reached.add(n)
            rows.append(dict(old_pcode=r.pcode, old_name=r.name, new_pcode=n,
                             new_name=new_names.get(n), share=None if s is None else round(s, 4),
                             weight=round(w, 4), relationship=rel))
    for n in new.pcode:                                             # new units no old unit points to
        if n not in reached:
            rows.append(dict(old_pcode=None, old_name=None, new_pcode=n, new_name=new_names.get(n),
                             share=None, weight=None, relationship="new"))
    return pd.DataFrame(rows)


# ---------------- STEP 7: detect merges ----------------
def mark_merges(edges):
    one = edges[edges.relationship.isin(["unchanged", "renamed", "recoded"])]
    merged_into = one.groupby("new_pcode").old_pcode.nunique()
    merged_into = set(merged_into[merged_into > 1].index)
    hit = edges.new_pcode.isin(merged_into) & edges.relationship.isin(["unchanged", "renamed", "recoded"])
    edges.loc[hit, "relationship"] = "merged"
    return edges


# ---------------- STEP 8: finished old-to-new table ----------------
def run(iso3, level, official_csv=None):
    versions = load_versions(iso3, level)
    order = sorted(versions, key=lambda v: int(v.lstrip("v")))
    official = load_official(official_csv)
    out = []
    for A, B in zip(order, order[1:]):                       # compare versions in pairs
        old, new = versions[A], versions[B]
        e = classify(old, new, overlap_shares(old, new), official if B == order[-1] else {})
        e = mark_merges(e)
        e.insert(0, "to_version", B); e.insert(0, "from_version", A)
        out.append(e)
    res = pd.concat(out, ignore_index=True)
    res.insert(0, "level", level); res.insert(0, "iso3", iso3)
    return res


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("iso3"); p.add_argument("level", type=int)
    p.add_argument("--official", help="optional CSV old_pcode,new_pcode")
    a = p.parse_args()
    table = run(a.iso3.upper(), a.level, a.official)
    f = f"old_to_new_{a.iso3.upper()}_adm{a.level}_new.csv"
    table.to_csv(f, index=False)
    print(table.relationship.value_counts().to_string()); print("saved", f)
