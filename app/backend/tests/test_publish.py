"""The pipeline path: RunRecorder writes a run straight from DataFrames (no CSV files), in one transaction."""
from __future__ import annotations

import pandas as pd
import pytest
from flask_migrate import upgrade

from cod_app import create_app
from cod_app.extensions import db
from cod_app.modules.hpc.models import HpcSeverity
from cod_app.modules.locations.models import LocationResult, OnegmsLocation
from cod_app.modules.runs.ingest import RunFrames
from cod_app.modules.runs.models import Run, RunStep, TemplateVersion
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
                        {"plan_year": "2026", "Pcode": "AF0101", "Cluster": "HNRP", "AdmLevel": "2", "IC_Severity": "4"}])
    return RunFrames(dist=r("curated/onegms_distinct_locations.csv"), levels=r("staged/onegms_locations_levels.csv"),
                     mapped=r("curated/onegms_cod_mapped.csv"), versions=r("staged/cod_versions.csv"),
                     pcodes=r("staged/cod_pcodes.csv"), template_versions=vtab, hpc=hpc)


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
    assert s["master_tables"] == "lines +3 ~0 -0; hpc +2 ~0 -0" and s["templates"] == 1
    m["steps"].append({"step": "8 publish", "status": "ok", "seconds": 2.0})
    rec.save(m, tmp_path)          # a late step record does not reset the published status
    m["status"] = "ok"
    rec.save(m, tmp_path)          # finish()
    with app.app_context():
        run = db.session.get(Run, "20261208_100000")
        assert (run.status, run.n_locations, run.n_lines, run.hpc_added) == ("ok", 2, 3, 2)
        assert db.session.query(RunStep).filter_by(run_id=run.id).count() == 2
        assert db.session.query(OnegmsLocation).count() == 3
        assert db.session.query(TemplateVersion).one().final_cod_version == "v01"
        sev = db.session.query(HpcSeverity).filter_by(pcode="AF01").one()
        assert (sev.ic_severity, sev.people_in_need, sev.row_key) == (3, 1045018.0, "2026|AF01|HNRP")

    # second run: one HPC row changed, one gone
    folder2 = make_run(tmp_path / "src2", "20261209_100000", split_resolved=True)
    f2 = frames_from(folder2)
    f2.hpc = f2.hpc.iloc[:1].assign(IC_Severity="5")
    rec.save(manifest("20261209_100000"), tmp_path)
    s2 = rec.publish(manifest("20261209_100000"), tmp_path, f2)
    assert s2["master_tables"].endswith("hpc +0 ~1 -1") and s2["previous_run_id"] == "20261208_100000"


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
        assert db.session.query(LocationResult).count() == 0
        assert db.session.query(OnegmsLocation).count() == 0
