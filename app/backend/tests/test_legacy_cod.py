"""The legacy COD reference frozen in the database (legacy_cod.py) from the last old-format HDX files."""
from __future__ import annotations

import gzip

from cod_app.extensions import db
from cod_app.modules.cod import legacy_cod
from cod_app.modules.cod.models import CodPcodeMaster as M
from cod_app.modules.cod.models import CodVersion
from cod_app.modules.cod.pcode_master import history_pcodes

from .test_ingest import app  # noqa: F401  (fixture: SQLite built by the migrations)

GLOBAL = """Location,Admin Level,P-Code,Name,Parent P-Code,Valid from date,Version
AFG,0,AF,Afghanistan,,2026-06-23,v04
AFG,1,AF01,Kabul,AF,2026-06-23,v04
AFG,2,AF0101,Kabul,AF01,2026-06-23,v04
AFG,3,AF010101,Kabul city,AF0101,2026-06-23,v04
"""
HISTORIC = """country_name,country_iso2,country_iso3,version,admin_1_count,admin_2_count,date_valid_on,date_valid_to
Afghanistan,AF,AFG,v03,34,401,2025-06-01,
"""


def files(tmp_path):
    (tmp_path / "global_pcodes.csv.gz").write_bytes(gzip.compress(GLOBAL.encode()))
    (tmp_path / "global_admin_boundaries_metadata_historic.csv").write_text(HISTORIC, encoding="utf-8")
    return tmp_path


def sourcecoop(level, pcode):
    return M(iso3="AFG", level=level, pcode=pcode, name="x", pcode_format="LEGACY", version="v04",
             valid_on="2026-06-23", is_latest_version=False, source="SOURCECOOP", row_key=f"sc|{pcode}",
             row_hash="h", change_type="added", valid_from_run_id="s1")


def test_freeze_legacy_cod(app, tmp_path):  # noqa: F811
    db.session.add_all([sourcecoop(1, "AF01"), sourcecoop(2, "AF0101")])   # source.coop has admin1-2, not admin3
    db.session.commit()
    result = legacy_cod.freeze_legacy_cod(files(tmp_path))
    db.session.commit()
    assert result["levels_not_on_sourcecoop"] == ["AFG v04 admin3"] and result["legacy_pcodes_added"] == 1
    extra = db.session.query(M).filter_by(source="HDX_LEGACY").one()
    assert (extra.pcode, extra.parent_pcode, extra.version, extra.pcode_format) == ("AF010101", "AF0101", "v04", "LEGACY")
    # the pipeline gets source.coop and the extra level together
    assert sorted(history_pcodes(["AFG"])["pcode"]) == ["AF01", "AF0101", "AF010101"]

    table = legacy_cod.version_table()
    assert [(r.version, r.status, r.valid_to) for r in table.itertuples()] == [
        ("v03", "HISTORIC", "2026-06-23"), ("v04", "LATEST", "")]
    # a new-format version that reached the table is not used
    db.session.add(CodVersion(iso3="AFG", version="1", status="LATEST"))
    db.session.commit()
    assert list(legacy_cod.version_table()["version"]) == ["v03", "v04"]

    again = legacy_cod.freeze_legacy_cod(tmp_path)   # the same files again: nothing changes
    assert (again["legacy_pcodes_added"], again["legacy_pcodes_changed"], again["new_versions"]) == (0, 0, 0)


def test_new_format_files_are_refused(app, tmp_path):  # noqa: F811
    import pytest
    new = GLOBAL.replace("AF01,", "AFG.001,").replace(",v04", ",1")
    (tmp_path / "global_pcodes.csv.gz").write_bytes(gzip.compress(new.encode()))
    (tmp_path / "global_admin_boundaries_metadata_historic.csv").write_text(HISTORIC, encoding="utf-8")
    with pytest.raises(SystemExit):
        legacy_cod.freeze_legacy_cod(tmp_path)
