"""pcodeppl_cod_pcode_master: versioning and the fund / country name lookup, with the downloads faked."""
from __future__ import annotations

from cod_app.extensions import db
from cod_app.modules.cod import pcode_master as pm
from cod_app.modules.cod.models import CodPcodeMaster as M
from cod_app.modules.cod.models import CountryCrosswalk
from cod_app.modules.locations.models import OnegmsLocation

from .test_ingest import app  # noqa: F401  (fixture: SQLite built by the migrations)


def unit(pcode, version, valid_on, srcid=None, level=2, valid_to=None):
    return {"level": level, "pcode": pcode, "name": "Kabul", "parent_pcode": None, "srcid": srcid, "version": version,
            "valid_on": valid_on, "valid_to": valid_to}


HISTORY = [unit("AF0101", "v03", "2025-06-01"), unit("AF0101", "v04", "2026-06-23")]
LATEST = [unit("AFG.001.001", "1", "2026-06-23", srcid="AF0101")]


def fake_downloads(monkeypatch, latest, history):
    monkeypatch.setattr(pm, "_cod_countries", lambda: {"AFG": "Afghanistan"})
    monkeypatch.setattr(pm, "fetch_latest", lambda _iso3: [dict(r) for r in latest])
    monkeypatch.setattr(pm, "fetch_history", lambda _iso3: [dict(r) for r in history])


def rows():
    return [(r.version, r.pcode, r.valid_on, r.valid_to, r.is_latest_version)
            for r in db.session.query(M).order_by(M.pcode_format.desc(), M.version, M.valid_on)]


def test_old_and_new_format_side_by_side(app, monkeypatch):  # noqa: F811
    fake_downloads(monkeypatch, LATEST, HISTORY)
    assert pm.sync_pcode_master(["afg"])["failed"] == {}
    expected = [("v03", "AF0101", "2025-06-01", "2026-06-23", False),
                ("v04", "AF0101", "2026-06-23", None, False),
                ("1", "AFG.001.001", "2026-06-23", None, True)]
    assert rows() == expected
    old_code = db.session.query(M).filter((M.pcode == "AF0101") | (M.srcid == "AF0101")).count()
    assert old_code == 3

    pm.sync_pcode_master(["AFG"])            # same data again: nothing is duplicated
    assert rows() == expected


def test_new_snapshot_keeps_the_previous_one(app, monkeypatch):  # noqa: F811
    fake_downloads(monkeypatch, LATEST, [])
    pm.sync_pcode_master(["AFG"])
    # HDX publishes new boundaries under the same version number, with a later date
    fake_downloads(monkeypatch, [unit("AFG.001.001", "1", "2027-01-15", srcid="AF0101")], [])
    pm.sync_pcode_master(["AFG"])
    assert rows() == [("1", "AFG.001.001", "2026-06-23", "2027-01-15", False),
                      ("1", "AFG.001.001", "2027-01-15", None, True)]


def test_disputed_area_belongs_to_the_same_snapshot(app, monkeypatch):  # noqa: F811
    # in the new HDX files a disputed area has a bare code and no date
    fake_downloads(monkeypatch, [unit("SDN.001", "1", "2020-08-31", level=1), unit("XAB", "1", None, level=1)], [])
    pm.sync_pcode_master(["SDN"])
    assert {(r.pcode, r.pcode_format, r.valid_on) for r in db.session.query(M)} == {
        ("SDN.001", "ISO3", "2020-08-31"), ("XAB", "ISO3", "2020-08-31")}


def test_snapshot_without_date_is_replaced(app, monkeypatch):  # noqa: F811  (PAK has no valid_from)
    fake_downloads(monkeypatch, [unit("PAK.001", "1", None, level=1)], [])
    pm.sync_pcode_master(["PAK"])
    pm.sync_pcode_master(["PAK"])
    assert rows() == [("1", "PAK.001", None, None, True)]


def test_failed_country_leaves_its_rows(app, monkeypatch):  # noqa: F811
    fake_downloads(monkeypatch, LATEST, HISTORY)
    pm.sync_pcode_master(["AFG"])

    def broken(_iso3):
        raise ValueError("HDX is down")
    monkeypatch.setattr(pm, "fetch_latest", broken)
    assert pm.sync_pcode_master(["AFG"])["failed"] == {"AFG": "HDX is down"}
    assert len(rows()) == 3


def test_fund_and_country_name(app, monkeypatch):  # noqa: F811
    def fund(pf_id, iso3, agent):
        return CountryCrosswalk(onegms_pf_id=pf_id, onegms_a_agent=agent, cod_country_iso3=iso3,
                                cod_country_name=f"name of {iso3}")
    db.session.add_all([fund(60, "PAK", "ERF"), fund(97, "PAK", "ERF"), fund(267, "PAK", "CERF"),  # 97 is used
                        fund(101, "AFG", "CERF"), fund(23, "AFG", "MPTF"),                         # non-CERF
                        fund(320, "ABC", "CERF")])                                                 # only CERF
    db.session.add(OnegmsLocation(line_key="1|1", pooled_fund_id=97, valid_from_run_id="r1", row_hash="x", change_type="new"))
    db.session.commit()
    assert pm.pick_fund_ids() == {"PAK": 97, "AFG": 23, "ABC": 320}

    fake_downloads(monkeypatch, LATEST, [])
    pm.sync_pcode_master(["AFG"])
    row = db.session.query(M).one()
    assert (row.pf_fund_id, row.country_name) == (23, "name of AFG")
