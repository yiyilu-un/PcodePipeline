"""The pipeline path: RunRecorder writes a run straight from DataFrames (no CSV files), in one transaction."""
from __future__ import annotations

import csv
import io

import pandas as pd
import pytest
from flask_migrate import upgrade

from cod_app import create_app
from cod_app.extensions import db
from cod_app.modules.hpc.matching import refresh_hpc_match
from cod_app.modules.hpc.models import HpcSeverity
from cod_app.modules.locations.models import LocationMaster, OnegmsLocation
from cod_app.modules.runs.ingest import RunFrames
from cod_app.modules.runs.models import Run, TemplateVersion
from cod_app.modules.runs.publish import RunRecorder

from .test_ingest import make_run


@pytest.fixture()
def app(tmp_path):
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'test.db'}", "RUNS_DIR": str(tmp_path),
                      "SQLALCHEMY_ENGINE_OPTIONS": {}, "TESTING": True})
    with app.app_context():
        upgrade()
    return app


def frames_from(folder) -> RunFrames:
    """The test fixture writes CSV only to build the DataFrames; the recorder never sees a file."""
    r = lambda rel: pd.read_csv(folder / rel, dtype=str, keep_default_na=False, encoding="utf-8-sig")  # noqa: E731
    vtab = pd.DataFrame([{"Fund ID": "23", "Pooled fund": "Afghanistan", "ISO3": "AFG", "AllocationYear": "2023",
                          "LocationMappedCode": "2017", "final_cod_version": "v01", "Mapping status": "UNIQUE_MATCH",
                          "Location records": "3", "note": "ok"}])
    hpc = pd.DataFrame([{"plan_year": "2026", "Pcode": "AF01", "Cluster": "HNRP", "AdmLevel": "1", "IC_Severity": "3",
                         "People_in_need": "1045018"},
                        {"plan_year": "2026", "Pcode": "AF0101", "Cluster": "HNRP", "AdmLevel": "2", "IC_Severity": "4"},
                        {"plan_year": "2025", "Pcode": "AF30", "Cluster": "HNRP", "AdmLevel": "1", "IC_Severity": "2"}])
    return RunFrames(dist=r("curated/onegms_distinct_locations.csv"), levels=r("staged/onegms_locations_levels.csv"),
                     mapped=r("curated/onegms_cod_mapped.csv"), versions=r("staged/cod_versions.csv"),
                     template_versions=vtab, hpc=hpc)


def manifest(run_id: str, status: str = "running", steps=None) -> dict:
    return {"run_id": run_id, "status": status, "started": "2026-12-08T10:00:00", "finished": None,
            "parameters": {"fund": "", "iso3": []}, "git_commit": "abc", "python": "3.13", "sources": {},
            "steps": steps or [{"step": "1 extract", "status": "ok", "rows": 3, "seconds": 1.0}]}


def test_recorder_writes_run_without_files(app, tmp_path):
    rec = RunRecorder(app)
    folder = make_run(tmp_path / "src", "20261208_100000", split_resolved=False)
    m = manifest("20261208_100000")
    rec.save(m, tmp_path)
    with app.app_context():
        assert db.session.get(Run, "20261208_100000").status == "running"

    s = rec.publish(m, tmp_path, frames_from(folder))
    assert s["master_tables"] == "lines +3 ~0 -0; hpc +3 ~0 -0; hpc matched 1" and s["templates"] == 1
    m["steps"].append({"step": "8 publish", "status": "ok", "seconds": 2.0})
    rec.save(m, tmp_path)          # a late step record does not reset the published status
    m["status"] = "ok"
    rec.save(m, tmp_path)          # finish()
    with app.app_context():
        run = db.session.get(Run, "20261208_100000")
        assert (run.status, run.n_locations, run.n_lines, run.hpc_added) == ("ok", 2, 3, 3)
        assert len(app.test_client().get(f"/api/runs/{run.id}").get_json()["steps"]) == 2
        assert db.session.query(OnegmsLocation).count() == 3
        assert db.session.query(TemplateVersion).one().final_cod_version == "v01"
        sev = db.session.query(HpcSeverity).filter_by(hpc_pcode="AF01").one()
        assert (sev.ic_severity, sev.people_in_need, sev.row_key) == (3, 1045018.0, "2026|AF01|HNRP")
        # the match is stored for systems that read the table
        stored = {h.hpc_pcode: (h.onegms_normalized_pcode, h.onegms_location_name, h.onegms_allocation_year)
                  for h in db.session.query(HpcSeverity)}
        assert stored == {"AF30": ("AF30", "Hirat", 2025), "AF01": (None,) * 3, "AF0101": (None,) * 3}

    # OneGMS match is a join at query time on the Final suggested P-code (COD), limited to COD change classes and to
    # plan year = allocation year: AF30 2025 (unchanged, Hirat line allocated in 2025) matches by default,
    # AF0101 only with "split" selected (split unresolved here: no suggestion)
    client = app.test_client()
    hpc = {r["hpc_pcode"]: r for r in client.get("/api/hpc").get_json()["items"]}
    assert (hpc["AF30"]["onegms_mapped"], hpc["AF30"]["onegms_new_code"], hpc["AF30"]["onegms_new_name"]) == (
        1, "AF30", "Hirat")
    assert (hpc["AF0101"]["onegms_mapped"], hpc["AF0101"]["onegms_new_code"]) == (0, None)
    assert (hpc["AF01"]["onegms_mapped"], hpc["AF01"]["onegms_new_code"]) == (0, None)
    assert sorted(r["hpc_pcode"] for r in client.get("/api/hpc?mapped=0").get_json()["items"]) == ["AF01", "AF0101"]
    assert client.get("/api/hpc?mapped=1&classes=none").get_json()["total"] == 0
    assert client.get("/api/hpc?mapped=1&classes=split").get_json()["total"] == 0
    match = client.get("/api/hpc").get_json()["match"]
    assert match["classes"] == ["merge", "modified", "unchanged", "same_as_latest"]
    assert match["all_classes"] == ["split", "unchanged"]
    locs = {r["onegms_location_name"]: r for r in client.get("/api/locations").get_json()["items"]}
    assert (locs["Hirat"]["hpc_rows"], locs["Gulran"]["hpc_rows"]) == (1, 0)
    assert [r["onegms_location_name"] for r in client.get("/api/locations?hpc=1").get_json()["items"]] == ["Hirat"]
    assert [r["onegms_location_name"] for r in client.get("/api/locations?hpc=0").get_json()["items"]] == ["Gulran"]
    assert [r["onegms_location_name"] for r in client.get("/api/locations?sort=hpc_rows&dir=desc").get_json()["items"]] == [
        "Hirat", "Gulran"]
    detail = client.get(f"/api/locations/{locs['Hirat']['id']}").get_json()["hpc"]
    assert detail["code"] == "AF30" and [(r["plan_year"], r["ic_severity"]) for r in detail["rows"]] == [(2025, 2)]
    assert client.get(f"/api/locations/{locs['Gulran']['id']}").get_json()["hpc"]["rows"] == []

    # API for other systems: matched rows by default, each with its OneGMS locations
    api = client.get("/api/hpc/v1/matches").get_json()
    assert (api["run_id"], api["total"]) == ("20261208_100000", 1)
    item = api["items"][0]
    assert (item["pcode"], item["ic_severity"], item["matched"]) == ("AF30", 2, True)
    assert [(x["location_name"], x["cod_change"]) for x in item["matched_locations"]] == [("Hirat", "unchanged")]
    unmatched = client.get("/api/hpc/v1/matches?matched=0").get_json()["items"]
    assert [(r["pcode"], r["matched_locations"]) for r in unmatched] == [("AF01", []), ("AF0101", [])]
    assert client.get("/api/hpc/v1/matches?matched=all&page_size=2").get_json()["total"] == 3
    assert client.get("/api/hpc/v1/matches?year=2026").get_json()["total"] == 0
    assert client.get("/api/hpc/v1/matches?year=abc").status_code == 400
    res = client.get("/api/hpc/v1/matches?$format=csv&matched=all&page_size=1")
    assert res.status_code == 200 and res.mimetype == "text/csv"
    lines = list(csv.DictReader(io.StringIO(res.data.decode("utf-8-sig"))))
    assert [(x["pcode"], x["matched"], x["onegms_suggested_pcode"], x["onegms_suggested_name"]) for x in lines] == [
        ("AF01", "False", "", ""), ("AF0101", "False", "", ""), ("AF30", "True", "AF30", "Hirat")]
    original = item["matched_locations"][0]
    assert (lines[2]["onegms_pcode"], lines[2]["onegms_name"]) == (original["onegms_pcode"] or "", "Hirat")
    assert (lines[0]["onegms_pcode"], lines[0]["onegms_name"]) == ("", "")
    assert client.get("/api/hpc/v1/matches?$format=xml").status_code == 400
    app.config["HPC_API_KEY"] = "secret"
    assert client.get("/api/hpc/v1/matches").status_code == 401
    assert client.get("/api/hpc/v1/matches", headers={"X-API-Key": "secret"}).status_code == 200
    app.config["HPC_API_KEY"] = ""

    templates = app.test_client().get("/api/runs/template-versions").get_json()
    assert templates["total"] == 1 and templates["summary"]["templates"] == 1
    assert templates["items"][0]["final_cod_version"] == "v01"
    assert templates["filters"]["iso3s"] == ["AFG"]

    # second run: one HPC row changed, one gone
    folder2 = make_run(tmp_path / "src2", "20261209_100000", split_resolved=True)
    f2 = frames_from(folder2)
    f2.hpc = f2.hpc.iloc[:1].assign(IC_Severity="5")
    rec.save(manifest("20261209_100000"), tmp_path)
    s2 = rec.publish(manifest("20261209_100000"), tmp_path, f2)
    assert s2["master_tables"].endswith("hpc +0 ~1 -2; hpc matched 0") and s2["previous_run_id"] == "20261208_100000"
    hpc = app.test_client().get("/api/hpc").get_json()
    assert hpc["total"] == 1 and hpc["items"][0]["hpc_pcode"] == "AF01"
    assert hpc["items"][0]["ic_severity"] == 5 and hpc["filters"]["years"] == [2026]

    from cod_app.modules.hpc import sync as hpc_sync
    monkeypatch_hpc = pd.DataFrame([{"plan_year": "2026", "Pcode": "AF01", "Cluster": "HNRP",
                                     "AdmLevel": "1", "IC_Severity": "2", "People_in_need": "1045018"}])
    original_download = hpc_sync._download_hpc
    hpc_sync._download_hpc = lambda: monkeypatch_hpc
    try:
        synced = app.test_client().post("/api/hpc/sync")
    finally:
        hpc_sync._download_hpc = original_download
    assert synced.status_code == 200 and synced.get_json()["changed"] == 1
    refreshed = app.test_client().get("/api/hpc").get_json()
    assert refreshed["items"][0]["ic_severity"] == 2


def test_hpc_row_matches_the_locations_of_every_template_of_the_year(app, tmp_path):
    """Sudan 2026: the same area under template 2020 (old code) and 2026 -> one HPC row, both locations."""
    rec = RunRecorder(app)
    run_id = "20261208_100000"
    folder = make_run(tmp_path / "src", run_id, split_resolved=False)
    rec.save(manifest(run_id), tmp_path)
    rec.publish(manifest(run_id), tmp_path, frames_from(folder))
    m = manifest(run_id, "ok")
    rec.save(m, tmp_path)
    with app.app_context():
        line = db.session.query(OnegmsLocation).filter_by(allocation_year=2025).first()
        old = db.session.query(LocationMaster).filter_by(location_id=line.location_id).one()
        old_pcode = old.onegms_pcode or ""
        db.session.add(LocationMaster(
            location_id=999, key_hash="new", pooled_fund_id=line.pooled_fund_id, onegms_location_name="Hirat",
            onegms_pcode="AF30-NEW", location_mapped_code="2099", cod_new_pcode="AF30", cod_new_location_name="Hirat",
            relationship_class=old.relationship_class, row_hash="x", change_type="added", valid_from_run_id=run_id))
        db.session.add(OnegmsLocation(line_key="new", location_id=999, pooled_fund_id=line.pooled_fund_id,
                                      allocation_year=2025, location_mapped_code="2099", row_hash="x",
                                      change_type="added", valid_from_run_id=run_id))
        db.session.commit()
    item = app.test_client().get("/api/hpc/v1/matches?pcode=AF30").get_json()["items"][0]
    old_template = item["matched_locations"][0]["template"]
    assert [(x["template"], x["onegms_pcode"] or "") for x in item["matched_locations"]] == [
        (old_template, old_pcode), ("2099", "AF30-NEW")]
    res = app.test_client().get("/api/hpc/v1/matches?pcode=AF30&$format=csv")
    line, = csv.DictReader(io.StringIO(res.data.decode("utf-8-sig")))
    assert (line["onegms_template"], line["onegms_pcode"], line["onegms_name"], line["onegms_suggested_pcode"]) == (
        f"{old_template}#2099", f"{old_pcode}#AF30-NEW", "Hirat#Hirat", "AF30")

    # stored in pcodeppl_hpc, also by an HPC sync; stale matches are cleared
    from cod_app.modules.hpc import sync as hpc_sync
    original_download = hpc_sync._download_hpc
    hpc_sync._download_hpc = lambda: frames_from(folder).hpc.fillna("")
    try:
        synced = app.test_client().post("/api/hpc/sync").get_json()
    finally:
        hpc_sync._download_hpc = original_download
    assert (synced["hpc_matched"], synced["hpc_match_updated"]) == (1, 1)
    with app.app_context():
        h = db.session.query(HpcSeverity).filter_by(hpc_pcode="AF30").one()
        assert (h.onegms_normalized_pcode, h.onegms_location_name, h.onegms_allocation_year) == (
            "AF30#AF30-NEW", "Hirat#Hirat", 2025)
        db.session.query(LocationMaster).update({"cod_new_pcode": None})
        assert refresh_hpc_match(run_id) == {"hpc_matched": 0, "hpc_match_updated": 1}
        db.session.refresh(h)
        assert h.onegms_normalized_pcode is None and h.onegms_allocation_year is None
        db.session.rollback()

    # the Locations page shows the HPC rows at both
    assert app.test_client().get("/api/locations?hpc=1").get_json()["total"] == 2


def test_failed_publish_leaves_no_partial_run(app, tmp_path):
    rec = RunRecorder(app)
    folder = make_run(tmp_path / "src", "20261208_100000", split_resolved=False)
    f = frames_from(folder)
    f.dist = pd.concat([f.dist, f.dist.iloc[:1]])   # duplicate location -> load_results raises after writing starts
    m = manifest("20261208_100000")
    rec.save(m, tmp_path)
    with pytest.raises(ValueError):
        rec.publish(m, tmp_path, f)
    m["status"] = "failed"
    rec.save(m, tmp_path)
    with app.app_context():
        assert db.session.get(Run, "20261208_100000").status == "failed"
        assert db.session.query(LocationMaster).count() == 0
        assert db.session.query(OnegmsLocation).count() == 0
