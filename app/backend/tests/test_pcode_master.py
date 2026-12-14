"""pcodeppl_cod_pcode_master: SCD2 versions, what a sync downloads, fund / country name lookup (downloads faked)."""
from __future__ import annotations

from cod_app.extensions import db
from cod_app.modules.cod import pcode_master as pm
from cod_app.modules.cod.models import CodPcodeMaster as M
from cod_app.modules.cod.models import CountryCrosswalk
from cod_app.modules.locations.models import OnegmsLocation

from .test_ingest import app  # noqa: F401  (fixture: SQLite built by the migrations)


def unit(pcode, version, valid_on, srcid=None, level=2, valid_to=None, name="Kabul"):
    return {"level": level, "pcode": pcode, "name": name, "parent_pcode": None, "srcid": srcid, "version": version,
            "valid_on": valid_on, "valid_to": valid_to}


HISTORY = [unit("AF0101", "v03", "2025-06-01"), unit("AF0101", "v04", "2026-06-23")]
LATEST = [unit("AFG.001.001", "1", "2026-06-23", srcid="AF0101")]


class Downloads:
    """What was asked from HDX and source.coop. The HDX file has a marker like the real one."""

    def __init__(self, monkeypatch, latest, history, marker="m1"):
        self.latest, self.history, self.marker = latest, history, marker
        self.latest_calls, self.history_calls = [], 0
        monkeypatch.setattr(pm, "_cod_countries", lambda: {"AFG": "Afghanistan"})
        monkeypatch.setattr(pm, "fetch_latest", self.fetch_latest)
        monkeypatch.setattr(pm, "fetch_history", self.fetch_history)

    def fetch_latest(self, _iso3, skip_if=None):
        self.latest_calls.append(skip_if)
        return (None if skip_if == self.marker else [dict(r) for r in self.latest]), self.marker

    def fetch_history(self, _iso3):
        self.history_calls += 1
        return [dict(r) for r in self.history]


def fake_downloads(monkeypatch, latest, history, marker="m1"):
    return Downloads(monkeypatch, latest, history, marker)


def rows(current=True):
    q = db.session.query(M)
    if current:
        q = q.filter(M.valid_to_run_id.is_(None))
    return [(r.version, r.pcode, r.valid_on, r.valid_to, r.is_latest_version)
            for r in q.order_by(M.pcode_format.desc(), M.version, M.valid_on, M.id)]


def test_old_and_new_format_side_by_side(app, monkeypatch):  # noqa: F811
    fake_downloads(monkeypatch, LATEST, HISTORY)
    assert pm.sync_pcode_master(["afg"], sync_id="s1")["failed"] == {}
    expected = [("v03", "AF0101", "2025-06-01", "2026-06-23", False),
                ("v04", "AF0101", "2026-06-23", None, False),
                ("1", "AFG.001.001", "2026-06-23", None, True)]
    assert rows() == expected
    old_code = db.session.query(M).filter((M.pcode == "AF0101") | (M.srcid == "AF0101")).count()
    assert old_code == 3

    again = pm.sync_pcode_master(["AFG"], sync_id="s2", force=True)   # same data again: nothing is written
    assert (again["added"], again["changed"], again["removed"]) == (0, 0, 0)
    assert rows() == expected and rows(current=False) == expected


def test_new_snapshot_keeps_the_previous_one(app, monkeypatch):  # noqa: F811
    fake_downloads(monkeypatch, LATEST, [])
    pm.sync_pcode_master(["AFG"], sync_id="s1")
    # HDX publishes new boundaries under the same version number, with a later date
    fake_downloads(monkeypatch, [unit("AFG.001.001", "1", "2027-01-15", srcid="AF0101")], [], marker="m2")
    pm.sync_pcode_master(["AFG"], sync_id="s2")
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

    def broken(_iso3, skip_if=None):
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


def test_correction_within_a_version_is_versioned(app, monkeypatch):  # noqa: F811
    fake_downloads(monkeypatch, [unit("AFG.001.001", "1", "2026-06-23"), unit("AFG.001.002", "1", "2026-06-23")], [])
    pm.sync_pcode_master(["AFG"], sync_id="s1")
    # HDX corrects one name under the same version, drops one unit and adds another
    fake_downloads(monkeypatch, [unit("AFG.001.001", "1", "2026-06-23", name="Kabul City"),
                                 unit("AFG.001.003", "1", "2026-06-23")], [], marker="m2")
    result = pm.sync_pcode_master(["AFG"], sync_id="s2")
    assert (result["added"], result["changed"], result["removed"]) == (1, 1, 1)

    history = [(r.pcode, r.name, r.change_type, r.valid_from_run_id, r.valid_to_run_id)
               for r in db.session.query(M).order_by(M.pcode, M.id)]
    assert history == [("AFG.001.001", "Kabul", "added", "s1", "s2"),
                       ("AFG.001.001", "Kabul City", "changed", "s2", None),
                       ("AFG.001.002", "Kabul", "added", "s1", "s2"),
                       ("AFG.001.003", "Kabul", "added", "s2", None)]
    # not versioned, but kept right on the current rows
    assert {(r.is_latest_version, r.source_modified) for r in db.session.query(M).filter(M.valid_to_run_id.is_(None))} \
        == {(True, "m2")}


def test_history_is_loaded_once(app, monkeypatch):  # noqa: F811
    d = fake_downloads(monkeypatch, LATEST, HISTORY)
    pm.sync_pcode_master(["AFG"], history=False, sync_id="s1")          # --latest-only first
    assert d.history_calls == 0 and len(rows()) == 1
    result = pm.sync_pcode_master(["AFG"], sync_id="s2")                # no history yet: loaded now
    assert d.history_calls == 1 and len(rows()) == 3 and result["history_skipped"] == 0
    result = pm.sync_pcode_master(["AFG"], sync_id="s3")                # has history: not asked again
    assert d.history_calls == 1 and result["history_skipped"] == 1
    pm.sync_pcode_master(["AFG"], refresh_history=True, sync_id="s4")
    assert d.history_calls == 2
    assert rows(current=False) == rows() and len(rows()) == 3           # nothing changed: no new versions


def test_unchanged_hdx_file_is_not_downloaded(app, monkeypatch):  # noqa: F811
    d = fake_downloads(monkeypatch, LATEST, [])
    pm.sync_pcode_master(["AFG"], history=False, sync_id="s1")
    assert d.latest_calls == [None]
    result = pm.sync_pcode_master(["AFG"], history=False, sync_id="s2")
    assert d.latest_calls == [None, "m1"] and result["hdx_unchanged"] == 1
    assert (result["added"], result["changed"], result["removed"]) == (0, 0, 0) and len(rows()) == 1
    pm.sync_pcode_master(["AFG"], history=False, force=True, sync_id="s3")
    assert d.latest_calls[-1] is None
    d.marker = "m2"                                                     # HDX published a new file
    assert pm.sync_pcode_master(["AFG"], history=False, sync_id="s4")["hdx_unchanged"] == 0
    assert db.session.query(M).one().source_modified == "m2"


def test_baseline_without_marker_is_downloaded_once(app, monkeypatch):  # noqa: F811
    d = fake_downloads(monkeypatch, LATEST, [])
    pm.sync_pcode_master(["AFG"], history=False, sync_id="s1")
    db.session.query(M).update({"source_modified": None})              # rows from before the marker existed
    db.session.commit()
    result = pm.sync_pcode_master(["AFG"], history=False, sync_id="s2")
    assert d.latest_calls[-1] is None and result["hdx_unchanged"] == 0
    assert (result["added"], result["changed"], result["removed"]) == (0, 0, 0)
    assert db.session.query(M).one().source_modified == "m1"
