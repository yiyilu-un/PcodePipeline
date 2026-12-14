"""BDT2 page: rows from the beneficiary CSV matched to HPC HNRP severity by exact P-code (download stubbed)."""
import csv
import io

from cod_app.extensions import db
from cod_app.modules.bdt2 import source
from cod_app.modules.hpc.models import HpcSeverity
from cod_app.modules.runs.ingest import ingest_run
from .test_ingest import app, make_run  # noqa: F401  (app is a fixture)

CSV = """PFId,PFName,Pcode,LocPath,AdminName,TotTarg,TotAch,TotProjects
23,Afghanistan,30,Hirat,Hirat,100,50,2
23,Afghanistan,3008,Hirat||Gulran,Gulran,10,0,1
23,Afghanistan,9999,Hirat||Nowhere,=Nowhere,5,0,1
"""


def _hpc(pcode, cluster, ic, year=2025):   # the Hirat line of make_run is allocated in 2025
    return HpcSeverity(row_key=f"{year}|{pcode}|{cluster}", plan_year=year, hpc_pcode=pcode, cluster=cluster, ic_severity=ic,
                       hpc_admin0_pcode="AF", hpc_location_name="Hirat>Hirat", row_hash="x", change_type="new",
                       valid_from_run_id="20261201_100000")


def test_bdt2_matching(app, tmp_path, monkeypatch):  # noqa: F811
    ingest_run(make_run(tmp_path, "20261201_100000", split_resolved=False))
    db.session.add_all([_hpc("AF30", "HNRP", 4), _hpc("AF30", "Health", 2)])
    db.session.commit()
    source._cache.clear()
    monkeypatch.setattr(source, "download", lambda url: CSV)
    c = app.test_client()

    j = c.get("/api/bdt2").get_json()
    rows = {r["pcode"]: r for r in j["items"]}
    assert (rows["30"]["suggested_pcode"], rows["30"]["ic_severity"], rows["30"]["match_result"]) == ("AF30", "4", "matched")
    assert rows["3008"]["match_result"] == "no_suggested" and rows["3008"]["ic_severity"] == ""   # unresolved split
    assert rows["9999"]["match_result"] == "not_in_master"
    assert j["steps"] == {"rows": 3, "with_suggested": 1, "with_ic": 1, "name_check": 0}
    assert c.get("/api/bdt2?result=matched").get_json()["total"] == 1
    assert c.get("/api/bdt2?classes=none").get_json()["steps"]["with_ic"] == 0
    assert c.get("/api/bdt2?group=a%26b").status_code == 400

    export = list(csv.DictReader(io.StringIO(c.get("/api/bdt2/export").data.decode("utf-8-sig"))))
    assert len(export) == 3 and export[0]["HPC HNRP IC severity"] == "4" and export[0]["TotTarg"] == "100"
    assert export[2]["AdminName"] == "'=Nowhere"   # not run as a formula by Excel

    # HPC plan year must be an allocation year of the location's OneGMS lines
    HpcSeverity.query.update({"plan_year": 2026})
    db.session.commit()
    row = {r["pcode"]: r for r in c.get("/api/bdt2").get_json()["items"]}["30"]
    assert (row["match_result"], row["ic_severity"]) == ("year_mismatch", "")
    assert "plan year 2026" in row["reason"] and "allocation year 2025" in row["reason"]
