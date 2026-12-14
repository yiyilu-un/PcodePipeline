"""Change table kept per version pair: stored once, reused, read back, shown for each country's latest run."""
from __future__ import annotations

import json

import pandas as pd

from cod_app.extensions import db
from cod_app.modules.cod import change_pairs as cp
from cod_app.modules.cod.models import CodChange, CodChangePair as P

from .test_ingest import app  # noqa: F401  (fixture: SQLite built by the migrations)


def row(lvl, old_code, new_code, old="v01", new="latest", sha_a="a1", sha_b="b1", iso="afg", cls="unchanged"):
    return {"iso3": iso, "adm_level": str(lvl), "old_version": old, "new_version": new, "comparison_type": "to_latest",
            "old_valid_on": "2018-05-22", "new_valid_on": "2026-06-23", "old_sha256": sha_a, "new_sha256": sha_b,
            "topo_tools_version": "0.20.0", "run_date": "2026-11-30", "old_code": old_code, "old_name": "n",
            "new_code": new_code, "new_name": "n", "relationship_class": cls, "match_method": "spatial",
            "a_in_b": "0.99", "b_in_a": "0.98", "similarity": "0.97", "threshold_match": "0.8", "threshold_same": "0.98"}


ROWS = pd.DataFrame([row(1, "AF01", "AF01"), row(1, "AF02", "AF02"), row(2, "AF0101", "AF0101", sha_a="a2", sha_b="b2"),
                     row(2, "AF0102", None, sha_a="a2", sha_b="b2", cls="removed")])


def test_pairs_are_stored_once_and_read_back(app):  # noqa: F811
    # a pair the builder computed without a single row is only in its run log
    log = pd.DataFrame([{"iso3": "afg", "adm_level": "3", "old_version": "v01", "new_version": "latest",
                         "comparison_type": "to_latest", "status": "ok", "n_rows": "0",
                         "old_sha256": "a3", "new_sha256": "b3"}])
    first = cp.import_change_table(ROWS, log)
    db.session.commit()
    assert (first["pairs_added"], first["rows_added"], len(first["pair_ids"])) == (3, 4, 3)
    assert {(p.adm_level, p.n_rows, p.iso3) for p in db.session.query(P)} == {(1, 2, "AFG"), (2, 2, "AFG"), (3, 0, "AFG")}

    again = cp.import_change_table(ROWS, log)
    assert (again["pairs_added"], again["rows_added"], again["pair_ids"]) == (0, 0, first["pair_ids"])
    assert db.session.query(CodChange).count() == 4

    # what the builder is told to skip: only pairs with both file hashes, same settings
    keys = cp.stored_pair_keys(0.8, 0.98, "0.20.0")
    assert sorted(k[1] for k in keys) == [1, 2, 3] and keys[0][0] == "afg"
    assert cp.stored_pair_keys(0.8, 0.98, "0.21.0") == [] and cp.stored_pair_keys(0.7, 0.98, "0.20.0") == []

    # the run log of a later build: "stored" pairs are found, not added
    later = pd.DataFrame([{**log.iloc[0].to_dict(), "adm_level": "1", "status": "stored", "old_sha256": "a1",
                           "new_sha256": "b1"}])
    # nothing computed: no rows, the settings come from run_info.json
    reused = cp.import_change_table(pd.DataFrame(), later,
                                    {"tau_match": 0.8, "tau_same": 0.98, "topo_tools_version": "0.20.0"})
    assert (reused["pairs_added"], len(reused["pair_ids"])) == (0, 1)

    back = cp.change_rows(first["pair_ids"])
    assert len(back) == 4 and set(back["iso3"]) == {"afg"}
    assert back.loc[back["old_code"] == "AF0102", "new_code"].isna().all()
    assert back["a_in_b"].iloc[0] == 0.99 and back["adm_level"].iloc[0] in (1, 2)


def test_new_file_is_a_new_pair(app):  # noqa: F811
    cp.import_change_table(ROWS)
    # source.coop republished v01 admin1: another hash, another pair; the old one stays
    r = cp.import_change_table(pd.DataFrame([row(1, "AF01", "AF01", sha_a="a1-new")]))
    assert r["pairs_added"] == 1 and db.session.query(P).count() == 3


def test_pair_without_hashes_is_replaced(app):  # noqa: F811
    old = pd.DataFrame([row(1, "AF01", "AF01", sha_a=None, sha_b=None)])
    cp.import_change_table(old)
    cp.import_change_table(pd.DataFrame([row(1, "AF01", "AF09", sha_a=None, sha_b=None)]))
    assert db.session.query(P).count() == 1
    assert [c.cod_new_pcode for c in db.session.query(CodChange)] == ["AF09"]
    assert cp.stored_pair_keys(0.8, 0.98, "0.20.0") == []   # never skipped by the builder


def test_cod_pages_show_the_pairs_of_the_latest_run(app):  # noqa: F811
    ids = cp.import_change_table(ROWS)["pair_ids"]
    cp.mark_used(ids, "20261201_100000")
    newer = cp.import_change_table(pd.DataFrame([row(1, "AF01", "AF05", sha_a="a1-new")]))["pair_ids"]
    cp.mark_used(newer, "20261202_100000")
    cp.mark_used(ids, "20261130_100000")   # an older run loaded later changes nothing shown
    db.session.commit()
    first = db.session.get(P, ids[0])
    assert (first.first_used_run_id, first.last_used_run_id) == ("20261130_100000", "20261201_100000")

    c = app.test_client()
    page = c.get("/api/cod/changes?iso3=AFG").get_json()
    assert page["total"] == 1 and page["items"][0]["cod_new_pcode"] == "AF05"
    assert len(c.get("/api/cod/change-pairs?iso3=AFG").get_json()) == 3


def test_old_run_folder_stores_its_change_table(app, tmp_path):  # noqa: F811
    from cod_app.modules.runs.ingest import ingest_run

    from .test_ingest import make_run
    folder = make_run(tmp_path, "20261201_100000", split_resolved=True)
    change = folder / "cod_change"
    change.mkdir()
    ROWS.to_csv(change / "cod_change_master.csv", index=False, encoding="utf-8-sig")
    (change / "run_info.json").write_text(json.dumps({"tau_match": 0.8, "tau_same": 0.98}))
    m = json.loads((folder / "manifest.json").read_text())
    m["sources"]["change_table"] = {"path": str(change / "cod_change_master.parquet")}
    (folder / "manifest.json").write_text(json.dumps(m))

    s = ingest_run(folder)
    assert (s["change_pairs"], s["change_pairs_added"], s["change_rows_added"]) == (2, 2, 4)
    assert {p.last_used_run_id for p in db.session.query(P)} == {"20261201_100000"}
    detail = app.test_client().get("/api/runs/20261201_100000").get_json()
    assert (detail["change_table"]["pairs_stored"], detail["change_table"]["rows_stored"]) == (2, 4)
