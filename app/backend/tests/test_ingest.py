"""Ingest two small fake runs into SQLite (schema built by the migrations) and read them back via the API."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest
from flask_migrate import upgrade

from cod_app import create_app
from cod_app.extensions import db
from cod_app.modules.locations.models import Location, LocationCandidate, LocationResult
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
    _write(d / "staged" / "cod_pcodes.csv", ["iso3", "version", "level", "pcode", "names"],
           [{"iso3": "AFG", "version": latest, "level": "1", "pcode": "AF01", "names": "Kabul"},
            {"iso3": "AFG", "version": latest, "level": "2", "pcode": "AF0101", "names": "A"}])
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
    assert s1["master_tables"] == "lines +3 ~0 -0" and s1["pcodes_loaded"] == 2 and s1["new_versions"] == 2
    with pytest.raises(ValueError):
        ingest_run(r1)
    s2 = ingest_run(r2)
    assert s2["previous_run_id"] == "20261201_100000" and s2["new_locations"] == 0
    assert ingest_run(r2, replace=True)["locations"] == 2

    assert db.session.query(Location).count() == 2
    assert db.session.query(LocationResult).count() == 4
    assert db.session.query(LocationCandidate).count() == 6
    gul = db.session.query(LocationResult).filter_by(run_id="20261201_100000", pcode_upgraded="AF3008").one()
    assert (gul.line_count, float(gul.budget_amount)) == (2, 1500.5)
    assert gul.relationship_class == "split" and gul.suggested_pcode is None
    assert gul.review_reasons == "SPLIT_UNRESOLVED"
    # OneGMS parent: stored on the location (newest run wins), upgraded parent on the result
    gul_loc = db.session.get(Location, gul.location_id)
    assert (gul_loc.parent_pcode, gul_loc.parent_name) == ("30", "Herat")
    assert gul.parent_pcode_upgraded == "AF30"
    hirat = db.session.query(Location).filter_by(location_pcode="30").one()
    assert hirat.parent_pcode is None and hirat.parent_name is None
    # AllocationYear of the location's lines
    assert (gul_loc.allocation_year, hirat.allocation_year) == ("2026", "2025|2026")
    ingest_run(r1, replace=True)   # an older run loaded again does not overwrite the newer parent
    db.session.expire_all()
    assert db.session.get(Location, gul.location_id).parent_name == "Herat"

    c = app.test_client()
    runs = c.get("/api/runs").get_json()
    assert [r["id"] for r in runs] == ["20261202_100000", "20261201_100000"]
    detail = c.get("/api/runs/20261201_100000").get_json()
    assert detail["reasons"] == [{"code": "SPLIT_UNRESOLVED", "locations": 1}]
    assert detail["funds"][0]["locations_review"] == 1 and detail["funds"][0]["budget_review"] == 1500.5
    assert c.get("/api/runs/nope").status_code == 404

    page = c.get("/api/locations?needs_review=0&sort=location_name").get_json()
    assert page["run_id"] == "20261202_100000" and page["total"] == 2
    assert {i["suggested_pcode"] for i in page["items"]} == {"AF30", "AF0102"}
    assert c.get("/api/locations?run=20261201_100000&reason=SPLIT").get_json()["total"] == 1
    assert c.get("/api/locations?q=Gulran").get_json()["total"] == 1
    gul_item = c.get("/api/locations?q=Gulran").get_json()["items"][0]
    assert (gul_item["parent_pcode"], gul_item["parent_name"], gul_item["parent_pcode_upgraded"]) == ("30", "Herat", "AF30")
    assert c.get("/api/locations?q=Herat").get_json()["total"] == 1
    gul_detail = c.get(f"/api/locations/{gul_item['id']}").get_json()
    assert gul_detail["location"]["parent_name"] == "Herat" and gul_detail["history"][0]["parent_pcode_upgraded"] == "AF30"
    filt = c.get("/api/locations/filters?run=20261201_100000").get_json()
    assert filt["reasons"] == ["SPLIT_UNRESOLVED"] and filt["funds"][0]["iso3"] == "AFG"

    loc_id = gul.location_id
    hist = c.get(f"/api/locations/{loc_id}").get_json()
    assert [h["run_id"] for h in hist["history"]] == ["20261202_100000", "20261201_100000"]
    assert hist["history"][0]["changed"] is True and hist["history"][1]["changed"] is False
    assert len(hist["history"][0]["candidates"]) == 2


def test_diff_lines_and_cod(app, tmp_path):
    from cod_app.modules.cod.models import CodPcode, CodVersion
    from cod_app.modules.locations.models import OnegmsLocation as Line
    c = app.test_client()
    ingest_run(make_run(tmp_path, "20261201_100000", split_resolved=False))
    # run 2: split resolved by map point, one line gone, Hirat's budget changed, new latest COD v05
    s2 = ingest_run(make_run(tmp_path, "20261202_100000", split_resolved=True, drop_line=True, budget="250",
                             latest="v05"))
    assert s2["master_tables"] == "lines +0 ~1 -1"
    assert s2["diff"].startswith("+0 -0 ~2") and "review resolved 1" in s2["diff"]
    assert s2["new_versions"] == 1 and s2["changed_versions"] == 1   # v05 new; v04 LATEST -> HISTORIC
    assert db.session.query(CodPcode).count() == 4

    d = c.get("/api/runs/20261202_100000/diff").get_json()
    assert d["stored"] is True and d["a"]["id"] == "20261201_100000"
    assert d["summary"]["changed"] == 2 and d["summary"]["review_resolved"] == 1
    gul = next(i for i in d["items"] if i["location_name"] == "Gulran")
    assert gul["fields"]["suggested_pcode"] == [None, "AF0102"] and "mapping" in gul["categories"]
    assert gul["fields"]["line_count"] == [2, 1]
    assert c.get("/api/runs/20261202_100000/diff?transition=resolved").get_json()["total"] == 1
    assert c.get("/api/runs/20261202_100000/diff?category=usage").get_json()["total"] == 2
    # reversed pair is computed live
    live = c.get("/api/runs/20261201_100000/diff?against=20261202_100000").get_json()
    assert live["stored"] is False and live["summary"]["changed"] == 2

    detail = c.get("/api/runs/20261202_100000").get_json()
    assert {u["version"] for u in detail["cod_updates"]} == {"v04", "v05"}
    runs = {r["id"]: r for r in c.get("/api/runs").get_json()}
    assert runs["20261202_100000"]["diff_changed"] == 2 and runs["20261202_100000"]["lines_removed"] == 1

    hirat = next(i["id"] for i in c.get("/api/locations?q=Hirat").get_json()["items"] if i["location_name"] == "Hirat")
    loc = c.get(f"/api/locations/{hirat}").get_json()
    assert loc["history"][0]["changed_fields"] == {"latest_version": ["v04", "v05"], "budget_amount": [200.0, 250.0]}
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
    assert c.get("/api/cod/pcodes?iso3=AFG&version=v05&q=AF01").get_json()["total"] == 2
    assert c.get("/api/cod/countries/AFG").get_json()["versions"][0]["version"] == "v01"


def test_out_of_order_ingest_relinks(app, tmp_path):
    ingest_run(make_run(tmp_path, "20261202_100000", split_resolved=True))
    s = ingest_run(make_run(tmp_path, "20261201_100000", split_resolved=False))
    assert s["relinked_runs"] == "20261202_100000"
    assert "skipped" in s["master_tables"]
    from cod_app.modules.runs.ingest import rebuild_lines
    from cod_app.modules.runs.models import Run
    assert db.session.get(Run, "20261202_100000").previous_run_id == "20261201_100000"
    assert dict(rebuild_lines()) == {"20261201_100000": "lines +3 ~0 -0", "20261202_100000": "lines +0 ~0 -0"}


def test_manual_cod_sync(app, tmp_path, monkeypatch):
    import pandas as pd

    from cod_app.modules.cod import sync as cod_sync
    from cod_app.modules.cod.models import CodPcode, CodVersion

    ingest_run(make_run(tmp_path, "20261201_100000", split_resolved=True))
    versions = pd.DataFrame([
        {"iso3": "AFG", "country_name": "Afghanistan", "version": "v01", "status": "HISTORIC",
         "admin_levels": "1,2", "admin_level_max": "2", "valid_on": "2018-05-22",
         "valid_to": "2025-06-01", "feature_counts": "", "issue": ""},
        {"iso3": "AFG", "country_name": "Afghanistan", "version": "v04", "status": "HISTORIC",
         "admin_levels": "1,2", "admin_level_max": "2", "valid_on": "2025-06-01",
         "valid_to": "2026-06-23", "feature_counts": "", "issue": ""},
        {"iso3": "AFG", "country_name": "Afghanistan", "version": "v05", "status": "LATEST",
         "admin_levels": "1,2", "admin_level_max": "2", "valid_on": "2026-06-23",
         "valid_to": "", "feature_counts": "", "issue": ""},
    ])
    latest = pd.DataFrame([
        {"Location": "AFG", "Version": "v05", "Admin Level": "1", "P-Code": "AF01", "Name": "Kabul",
         "Parent P-Code": ""},
        {"Location": "AFG", "Version": "v05", "Admin Level": "2", "P-Code": "AF0101", "Name": "A",
         "Parent P-Code": "AF01"},
    ])
    monkeypatch.setattr(cod_sync, "_download_hdx", lambda: (versions, latest))

    result = app.test_client().post("/api/cod/sync")
    assert result.status_code == 200
    assert result.get_json()["pcodes_loaded"] == 2
    assert db.session.query(CodVersion).filter_by(version="v05", status="LATEST").count() == 1
    assert db.session.query(CodVersion).filter_by(version="v04", status="HISTORIC").count() == 1
    assert db.session.query(CodPcode).filter_by(version="v05").count() == 2


def test_manual_country_pcode_sync(app, tmp_path, monkeypatch):
    import pandas as pd

    from cod_app.modules.cod import sync as cod_sync
    from cod_app.modules.cod.models import CodPcode

    ingest_run(make_run(tmp_path, "20261201_100000", split_resolved=True))
    before = db.session.query(CodPcode).filter_by(iso3="AFG", version="v04", pcode="AF01").one()
    original_first_seen = before.first_seen_run_id
    sourcecoop = pd.DataFrame([
        {"iso3": "AFG", "version": "v04", "level": 1, "pcode": "AF01", "names": "Kabul updated"},
        {"iso3": "AFG", "version": "v04", "level": 1, "pcode": "AF02", "names": "New unit"},
    ])
    monkeypatch.setattr(cod_sync, "_download_sourcecoop_pcodes", lambda _iso3: sourcecoop)

    result = app.test_client().post("/api/cod/countries/AFG/pcodes/sync")
    assert result.status_code == 200
    body = result.get_json()
    assert body["iso3"] == "AFG" and body["pcodes_loaded"] == 2 and body["versions"] == 1
    rows = db.session.query(CodPcode).filter_by(iso3="AFG", version="v04", level=1).order_by(CodPcode.pcode).all()
    assert [(r.pcode, r.name) for r in rows] == [("AF01", "Kabul updated"), ("AF02", "New unit")]
    assert rows[0].first_seen_run_id == original_first_seen
