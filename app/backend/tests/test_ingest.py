"""Ingest two small fake runs into SQLite (schema built by the migrations) and read them back via the API."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest
from flask_migrate import upgrade

from cod_app import create_app
from cod_app.extensions import db
from cod_app.modules.locations.models import LocationMaster
from cod_app.modules.runs.ingest import ingest_run, reason_codes

DIST_COLS = ["PooledFundId", "PooledFundName", "ISO3", "LocationMappedCode", "LocationName", "LocationLongitude",
             "LocationLatitude", "LocationPCode", "adminLevel", "OneGMS_PCode_Upgraded", "COD_SourceVersion",
             "COD_LatestVersion", "COD_OldPCode", "old_name", "new_code", "new_name", "relationship_class",
             "match_method", "a_in_b", "b_in_a", "similarity", "COD_SplitPCode", "COD_SplitName", "COD_SplitMethod",
             "COD_ManualReview", "ParentPCode", "ParentName", "OneGMS_ParentPCode_Upgraded"]
MAPPED_COLS = ["OneGMS_AdminLevel", "OneGMS_PCode", "OneGMS_PCode_Upgraded", "OneGMS_locationName", "PooledFundId",
               "PooledFundName", "CHFProjectCode", "LocationMappedCode", "Location1Longitude", "Location1Latitude",
               "Location2Longitude", "Location2Latitude", "BudgetAmount", "COD_ManualReview",
               "LocationBeneficiaryId", "ClusterId", "ClusterName", "AllocationYear", "Location1Name", "Location1PCode"]


def _write(path: Path, cols, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in cols})


def make_run(root: Path, run_id: str, split_resolved: bool, drop_line: bool = False, budget: str = "200",
             latest: str = "v04", parent_name: str = "Hirat") -> Path:
    d = root / run_id
    (d).mkdir(parents=True)
    (d / "manifest.json").write_text(json.dumps({
        "run_id": run_id, "status": "ok", "started": "2026-12-01T10:00:00", "finished": "2026-12-01T10:03:00",
        "parameters": {"fund": "", "iso3": []}, "git_commit": "abc", "python": "3.13",
        "sources": {}, "steps": [{"step": "1 extract", "status": "ok", "rows": 3, "seconds": 1.0}]}))
    base = {"PooledFundId": "23", "PooledFundName": "Afghanistan", "ISO3": "AFG", "LocationMappedCode": "2017",
            "COD_SourceVersion": "v01", "COD_LatestVersion": latest}
    split = {"COD_SplitPCode": "AF0102", "COD_SplitName": "B", "COD_SplitMethod": "point_in_new_unit",
             "COD_ManualReview": ""} if split_resolved else {
        "COD_ManualReview": "split: point_at_old_centroid (x); largest area share: AF0101 (0.6)"}
    dist = [
        {**base, "LocationName": "Hirat", "LocationLongitude": "62.2", "LocationLatitude": "34.3",
         "LocationPCode": "30", "adminLevel": "1", "OneGMS_PCode_Upgraded": "AF30", "COD_OldPCode": "AF30",
         "old_name": "Hirat", "new_code": "AF30", "new_name": "Hirat", "relationship_class": "unchanged",
         "match_method": "spatial", "a_in_b": "1.000", "b_in_a": "1.000", "similarity": "1.000"},
        {**base, "LocationName": "Gulran", "LocationLongitude": "61.7", "LocationLatitude": "34.9",
         "LocationPCode": "3008", "adminLevel": "2", "OneGMS_PCode_Upgraded": "AF3008", "COD_OldPCode": "AF3008",
         "ParentPCode": "30", "ParentName": parent_name, "OneGMS_ParentPCode_Upgraded": "AF30",
         "old_name": "Gulran|Gulran", "new_code": "AF0101|AF0102", "new_name": "A|B",
         "relationship_class": "split|split", "match_method": "spatial|spatial", "a_in_b": "0.600|0.400",
         "b_in_a": "0.9|0.8", "similarity": "0.5|0.3", **split},
    ]
    _write(d / "curated" / "onegms_distinct_locations.csv", DIST_COLS, dist)
    # Gulran lines also carry their admin1 (Hirat): Hirat's allocation years include theirs
    hirat_level = {"Location1Name": "Hirat", "Location1PCode": "30", "Location1Longitude": "62.2",
                   "Location1Latitude": "34.3"}
    lines = [
        {"OneGMS_AdminLevel": "2", "OneGMS_PCode": "3008", "OneGMS_locationName": "Gulran", "PooledFundId": "23",
         "LocationMappedCode": "2017", "Location2Longitude": "61.7000000000", "Location2Latitude": "34.90",
         "BudgetAmount": "1000.50", "COD_ManualReview": dist[1]["COD_ManualReview"],
         "LocationBeneficiaryId": "1", "ClusterId": "3", "AllocationYear": "2026", **hirat_level},
        {"OneGMS_AdminLevel": "2", "OneGMS_PCode": "3008", "OneGMS_locationName": "Gulran", "PooledFundId": "23",
         "LocationMappedCode": "2017", "Location2Longitude": "61.7", "Location2Latitude": "34.9",
         "BudgetAmount": "500", "COD_ManualReview": dist[1]["COD_ManualReview"],
         "LocationBeneficiaryId": "2", "ClusterId": "3", "AllocationYear": "2026", **hirat_level},
        {"OneGMS_AdminLevel": "1", "OneGMS_PCode": "30", "OneGMS_locationName": "Hirat", "PooledFundId": "23",
         "LocationMappedCode": "2017", "Location1Longitude": "62.2", "Location1Latitude": "34.3",
         "BudgetAmount": budget, "LocationBeneficiaryId": "3", "ClusterId": "3", "AllocationYear": "2025"},
    ]
    if drop_line:
        lines = lines[1:]
    for ln in lines:
        ln["CHFProjectCode"] = "CBPF-AFG-23-R-INGO-26924"
        ln["OrganizationName"] = "Mercy Corps"
    _write(d / "staged" / "onegms_locations_levels.csv", [c for c in MAPPED_COLS if c != "COD_ManualReview"]
           + ["OrganizationName"], lines)
    _write(d / "curated" / "onegms_cod_mapped.csv", MAPPED_COLS, lines)
    _write(d / "staged" / "cod_versions.csv", ["iso3", "country_name", "version", "status", "valid_on", "valid_to"],
           [{"iso3": "AFG", "country_name": "Afghanistan", "version": "v01", "status": "HISTORIC",
             "valid_on": "2018-05-22", "valid_to": "2021-11-17"},
            *([{"iso3": "AFG", "country_name": "Afghanistan", "version": "v04", "status": "HISTORIC",
                "valid_on": "2025-06-01", "valid_to": "2026-06-23"}] if latest != "v04" else []),
            {"iso3": "AFG", "country_name": "Afghanistan", "version": latest, "status": "LATEST",
             "valid_on": "2026-06-23"}])
    return d


@pytest.fixture()
def app(tmp_path):
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'test.db'}", "RUNS_DIR": str(tmp_path),
                      "SQLALCHEMY_ENGINE_OPTIONS": {}, "TESTING": True})
    with app.app_context():
        upgrade()
        yield app


def test_reason_codes():
    assert reason_codes("split: point_at_old_centroid (x); largest area share: AF01 (0.6); "
                        "name differs: OneGMS 'a' vs COD v01 'b'") == ["SPLIT_UNRESOLVED", "NAME_DIFF"]
    assert reason_codes("SU02 not in latest COD v03 admin1 (source v03 = latest)") == ["NOT_IN_LATEST"]
    assert reason_codes("split: point_at_old_centroid (the point is the old unit's centre; it falls in AF01 X); "
                        "largest area share: AF01 (0.557)") == ["SPLIT_UNRESOLVED"]
    assert reason_codes("") == []
    assert reason_codes("matched by name: SU1701 not in latest COD v03 admin2 (source v03 = latest), "
                        "'Adila' is SD05139 in COD v03") == ["NAME_MATCH"]
    assert reason_codes("matched by name: SU1701 not in change table v02->latest admin2, 'Adila' is SD05139 in "
                        "COD v02; split: check") == ["NAME_MATCH", "SPLIT_UNRESOLVED"]


def test_ingest_two_runs_and_api(app, tmp_path):
    r1 = make_run(tmp_path, "20261201_100000", split_resolved=False)
    r2 = make_run(tmp_path, "20261202_100000", split_resolved=True, parent_name="Herat")

    s1 = ingest_run(r1)
    assert {k: s1[k] for k in ("run_id", "previous_run_id", "locations", "new_locations", "locations_review",
                               "lines", "candidates")} == {
        "run_id": "20261201_100000", "previous_run_id": None, "locations": 2, "new_locations": 2,
        "locations_review": 1, "lines": 3, "candidates": 3}
    assert s1["master_tables"] == "lines +3 ~0 -0" and s1["new_versions"] == 2 and "pcodes_loaded" not in s1
    with pytest.raises(ValueError):
        ingest_run(r1)
    s2 = ingest_run(r2)
    assert s2["previous_run_id"] == "20261201_100000" and s2["new_locations"] == 0
    assert ingest_run(r2, replace=True)["locations"] == 2

    # Hirat unchanged: one row; Gulran changed in run 2: one closed and one current row, same location_id
    assert db.session.query(LocationMaster).count() == 3
    hirat = db.session.query(LocationMaster).filter_by(onegms_pcode="30").one()
    assert (hirat.valid_from_run_id, hirat.valid_to_run_id) == ("20261201_100000", None)
    gul, gul2 = db.session.query(LocationMaster).filter_by(onegms_normalized_pcode="AF3008").order_by(LocationMaster.id)
    assert (gul.valid_from_run_id, gul.valid_to_run_id) == ("20261201_100000", "20261202_100000")
    assert (gul2.valid_from_run_id, gul2.valid_to_run_id, gul2.change_type) == ("20261202_100000", None, "changed")
    assert gul.location_id == gul2.location_id != hirat.location_id and gul.n_candidates == 2
    assert (gul.line_count, float(gul.budget_amount)) == (2, 1500.5)
    assert gul.relationship_class == "split" and gul.cod_new_pcode is None
    assert gul.review_reasons == "SPLIT_UNRESOLVED"
    assert (gul2.onegms_parent_pcode, gul2.onegms_parent_location_name) == ("30", "Herat")
    assert gul.onegms_normalized_parent_pcode == "AF30"
    assert hirat.onegms_parent_pcode is None and hirat.onegms_parent_location_name is None
    # AllocationYear of the location's lines
    assert (gul2.allocation_year, hirat.allocation_year) == ("2026", "2025|2026")
    ingest_run(r1, replace=True)   # an older run loaded again leaves the newer history alone
    db.session.expire_all()
    assert db.session.query(LocationMaster).count() == 3

    c = app.test_client()
    runs = c.get("/api/runs").get_json()
    assert [r["id"] for r in runs] == ["20261202_100000", "20261201_100000"]
    detail = c.get("/api/runs/20261201_100000").get_json()
    assert detail["reasons"] == [{"code": "SPLIT_UNRESOLVED", "locations": 1}]
    assert detail["funds"][0]["locations_review"] == 1 and detail["funds"][0]["budget_review"] == 1500.5
    assert c.get("/api/runs/nope").status_code == 404

    page = c.get("/api/locations?needs_review=0&sort=onegms_location_name").get_json()
    assert page["run_id"] == "20261202_100000" and page["total"] == 2
    assert {i["cod_new_pcode"] for i in page["items"]} == {"AF30", "AF0102"}
    assert c.get("/api/locations?run=20261201_100000&reason=SPLIT").get_json()["total"] == 1
    assert c.get("/api/locations?q=Gulran").get_json()["total"] == 1
    gul_item = c.get("/api/locations?q=Gulran").get_json()["items"][0]
    assert (gul_item["onegms_parent_pcode"], gul_item["onegms_parent_location_name"], gul_item["onegms_normalized_parent_pcode"]) == ("30", "Herat", "AF30")
    assert c.get("/api/locations?q=Herat").get_json()["total"] == 1
    gul_detail = c.get(f"/api/locations/{gul_item['id']}").get_json()
    assert gul_detail["location"]["onegms_parent_location_name"] == "Herat" and gul_detail["history"][0]["onegms_normalized_parent_pcode"] == "AF30"
    filt = c.get("/api/locations/filters?run=20261201_100000").get_json()
    assert filt["reasons"] == ["SPLIT_UNRESOLVED"] and filt["funds"][0]["iso3"] == "AFG"

    loc_id = gul.location_id
    hist = c.get(f"/api/locations/{loc_id}").get_json()
    assert [h["valid_from_run_id"] for h in hist["history"]] == ["20261202_100000", "20261201_100000"]
    assert hist["history"][0]["changed_fields"]["cod_new_pcode"] == [None, "AF0102"]
    assert hist["history"][1]["changed_fields"] == {}
    assert len(hist["history"][0]["candidates"]) == 2


def test_diff_lines_and_cod(app, tmp_path):
    from cod_app.modules.cod.models import CodPcodeMaster, CodVersion
    from cod_app.modules.locations.models import OnegmsLocation as Line
    c = app.test_client()
    ingest_run(make_run(tmp_path, "20261201_100000", split_resolved=False))
    # run 2: split resolved by map point, one line gone, Hirat's budget changed, new latest COD v05
    s2 = ingest_run(make_run(tmp_path, "20261202_100000", split_resolved=True, drop_line=True, budget="250",
                             latest="v05"))
    assert s2["master_tables"] == "lines +0 ~1 -1"
    assert s2["diff"].startswith("+0 -0 ~2") and "review resolved 1" in s2["diff"]
    assert s2["new_versions"] == 1 and s2["changed_versions"] == 1   # v05 new; v04 LATEST -> HISTORIC

    d = c.get("/api/runs/20261202_100000/diff").get_json()
    assert d["a"]["id"] == "20261201_100000"
    assert d["summary"]["changed"] == 2 and d["summary"]["review_resolved"] == 1
    gul = next(i for i in d["items"] if i["onegms_location_name"] == "Gulran")
    assert gul["fields"]["cod_new_pcode"] == [None, "AF0102"] and "mapping" in gul["categories"]
    assert gul["fields"]["line_count"] == [2, 1]
    assert c.get("/api/runs/20261202_100000/diff?transition=resolved").get_json()["total"] == 1
    assert c.get("/api/runs/20261202_100000/diff?category=usage").get_json()["total"] == 2
    # reversed pair
    live = c.get("/api/runs/20261201_100000/diff?against=20261202_100000").get_json()
    assert live["summary"]["changed"] == 2

    detail = c.get("/api/runs/20261202_100000").get_json()
    assert {u["version"] for u in detail["cod_updates"]} == {"v04", "v05"}
    runs = {r["id"]: r for r in c.get("/api/runs").get_json()}
    assert runs["20261202_100000"]["diff_changed"] == 2 and runs["20261202_100000"]["lines_removed"] == 1

    hirat = next(i["id"] for i in c.get("/api/locations?q=Hirat").get_json()["items"] if i["onegms_location_name"] == "Hirat")
    loc = c.get(f"/api/locations/{hirat}").get_json()
    assert loc["history"][0]["changed_fields"] == {"cod_new_version": ["v04", "v05"], "budget_amount": [200.0, 250.0]}
    assert [ln["budget_amount"] for ln in loc["lines"]] == [250.0]

    # replacing the newest run undoes and redoes its line history
    ingest_run(make_run(tmp_path / "again", "20261202_100000", split_resolved=True, drop_line=True, budget="250",
                        latest="v05"), replace=True)
    assert db.session.query(Line).count() == 4   # 3 from run 1, 1 changed in run 2
    assert db.session.query(Line).filter(Line.valid_to_run_id.is_(None)).count() == 2
    cur = db.session.query(Line).filter(Line.valid_to_run_id.is_(None), Line.location_beneficiary_id == 3).one()
    assert (cur.iso3, cur.organization_name, cur.onegms_admin_level, cur.location1_longitude, float(cur.budget_amount))         == ("AFG", "Mercy Corps", 1, "62.2", 250.0)
    assert cur.location_id == hirat and cur.change_type == "changed"

    cod = c.get("/api/cod/countries").get_json()
    assert cod[0]["iso3"] == "AFG" and cod[0]["latest_version"] == "v05" and cod[0]["versions"] == 3
    assert db.session.query(CodVersion).filter_by(version="v04").one().status == "HISTORIC"
    # the COD pages show the P-codes of pcodeppl_cod_pcode_master: current rows only
    def unit(pcode, closed=None):
        return CodPcodeMaster(iso3="AFG", level=len(pcode) // 2 - 1, pcode=pcode, name="x", pcode_format="LEGACY",
                              version="v05", valid_on="2026-06-23", is_latest_version=False, source="SOURCECOOP",
                              row_key=f"k{pcode}{closed}", row_hash="h", change_type="added",
                              valid_from_run_id="s1", valid_to_run_id=closed)
    db.session.add_all([unit("AF01"), unit("AF0101"), unit("AF0102", closed="s2")])
    db.session.commit()
    assert c.get("/api/cod/pcodes?iso3=AFG&version=v05&q=AF01").get_json()["total"] == 2
    assert c.get("/api/cod/countries").get_json()[0]["pcodes_latest"] == 2
    assert c.get("/api/cod/countries/AFG").get_json()["versions"][-1]["pcodes_by_level"] == {"1": 1, "2": 1}
    assert c.get("/api/cod/countries/AFG").get_json()["versions"][0]["version"] == "v01"


def test_out_of_order_ingest_relinks(app, tmp_path):
    ingest_run(make_run(tmp_path, "20261202_100000", split_resolved=True))
    s = ingest_run(make_run(tmp_path, "20261201_100000", split_resolved=False))
    assert s["relinked_runs"] == "20261202_100000"
    assert "skipped" in s["master_tables"]
    from cod_app.modules.runs.ingest import rebuild_lines
    from cod_app.modules.runs.models import Run
    assert db.session.get(Run, "20261202_100000").previous_run_id == "20261201_100000"
    db.session.expire_all()
    assert dict(rebuild_lines()) == {"20261201_100000": "lines +3 ~0 -0", "20261202_100000": "lines +0 ~0 -0"}
    # the rebuilt history holds both runs: Gulran's split was resolved in the second
    rows = db.session.query(LocationMaster).order_by(LocationMaster.id).all()
    assert [(r.onegms_pcode, r.valid_from_run_id, r.valid_to_run_id) for r in rows] == [
        ("30", "20261201_100000", None), ("3008", "20261201_100000", "20261202_100000"), ("3008", "20261202_100000", None)]
    assert db.session.get(Run, "20261202_100000").diff_review_resolved == 1


def _edit_dist(folder, edit):
    path = folder / "curated" / "onegms_distinct_locations.csv"
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    _write(path, DIST_COLS, edit(rows))


def test_location_master_versions(app, tmp_path):
    M = LocationMaster
    ingest_run(make_run(tmp_path, "20261201_100000", split_resolved=True))
    ids = {r.onegms_pcode: r.location_id for r in db.session.query(M)}

    # same content, coordinates written with more zeros: no new rows
    same = make_run(tmp_path, "20261202_100000", split_resolved=True)
    _edit_dist(same, lambda rows: [{**r, "LocationLongitude": r["LocationLongitude"] + "00"} for r in rows])
    assert ingest_run(same)["location_master"] == "+0 ~0 -0"

    # Gulran gone, then back: the same location_id
    gone = make_run(tmp_path, "20261203_100000", split_resolved=True)
    _edit_dist(gone, lambda rows: rows[:1])
    assert ingest_run(gone)["location_master"] == "+0 ~0 -1"
    c = app.test_client()
    assert c.get("/api/locations").get_json()["total"] == 1
    assert c.get("/api/locations?run=20261202_100000").get_json()["total"] == 2
    shown = c.get(f"/api/locations/{ids['3008']}").get_json()
    assert shown["history"][0]["valid_to_run_id"] == "20261203_100000"
    assert c.get("/api/runs/20261203_100000/diff").get_json()["summary"]["removed"] == 1
    s = ingest_run(make_run(tmp_path, "20261204_100000", split_resolved=True))
    assert s["location_master"] == "+1 ~0 -0" and s["new_locations"] == 0
    assert {r.onegms_pcode: r.location_id for r in db.session.query(M).filter(M.valid_to_run_id.is_(None))} == ids

    # a --iso3 run for another country leaves Afghanistan alone, although it lists its locations unmapped
    other = make_run(tmp_path, "20261205_100000", split_resolved=True)
    _edit_dist(other, lambda rows: [{**r, "new_code": "", "COD_SplitPCode": ""} for r in rows])
    m = json.loads((other / "manifest.json").read_text())
    m["parameters"]["iso3"] = ["SDN"]
    (other / "manifest.json").write_text(json.dumps(m))
    assert ingest_run(other)["location_master"] == "+0 ~0 -0"
    assert c.get("/api/locations").get_json()["total"] == 2
    assert {i["cod_new_pcode"] for i in c.get("/api/locations").get_json()["items"]} == {"AF30", "AF0102"}


def test_manual_cod_sync(app, tmp_path, monkeypatch):
    """The COD page button refreshes the crosswalk only: the legacy versions are frozen (legacy_cod.py)."""
    from cod_app.modules.cod.models import CodVersion

    ingest_run(make_run(tmp_path, "20261201_100000", split_resolved=True))
    before = [(v.version, v.status) for v in db.session.query(CodVersion).order_by(CodVersion.version)]
    import cod_app.modules.cod.country_crosswalk as cw
    monkeypatch.setattr(cw, "refresh_country_crosswalk", lambda: {"crosswalk_rows": 3})

    result = app.test_client().post("/api/cod/sync")
    assert result.status_code == 200 and result.get_json()["crosswalk_rows"] == 3
    assert [(v.version, v.status) for v in db.session.query(CodVersion).order_by(CodVersion.version)] == before


def test_manual_country_pcode_sync(app, monkeypatch):
    """The button on a COD country page: pcode master sync of that country, history and HDX file again."""
    from cod_app.modules.cod import pcode_master as pm
    calls = []
    monkeypatch.setattr(pm, "sync_pcode_master", lambda iso3s, **kw: calls.append((iso3s, kw)) or {
        "sync_id": "s1", "added": 2, "changed": 1, "removed": 0, "failed": {}})
    result = app.test_client().post("/api/cod/countries/afg/pcodes/sync")
    assert result.status_code == 200
    assert {k: result.get_json()[k] for k in ("iso3", "added", "changed", "removed")} == {
        "iso3": "AFG", "added": 2, "changed": 1, "removed": 0}
    assert calls == [(["AFG"], {"refresh_history": True, "force": True})]
    monkeypatch.setattr(pm, "sync_pcode_master", lambda iso3s, **kw: {"failed": {"AFG": "HDX is down"}})
    assert app.test_client().post("/api/cod/countries/AFG/pcodes/sync").status_code == 502
