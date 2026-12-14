"""COD reference data: versions (HDX metadata), P-codes of every version (pcode master), and the change table
(old -> latest), one computed version pair at a time."""
from __future__ import annotations

from sqlalchemy import (Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, Unicode, UnicodeText,
                        UniqueConstraint)

from ...orm.base import TimestampMixin, db


class CodVersion(db.Model):
    """staged/cod_versions.csv. Updated when a later run sees other values (status, valid_to ...)."""
    __tablename__ = "pcodeppl_cod_versions"
    __table_args__ = (UniqueConstraint("iso3", "version", name="UQ_pcodeppl_cod_versions_iso3_version"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    iso3 = Column(Unicode(3), nullable=False)
    country_name = Column(Unicode(200))
    version = Column(Unicode(10), nullable=False)
    status = Column(Unicode(20))                 # LATEST | HISTORIC
    admin_levels = Column(Unicode(50))
    admin_level_max = Column(Integer)
    valid_on = Column(Unicode(10))
    valid_to = Column(Unicode(10))
    feature_counts = Column(Unicode(400))
    issue = Column(Unicode(1000))
    first_seen_run_id = Column(Unicode(32))
    last_seen_run_id = Column(Unicode(32))
    status_changed_run_id = Column(Unicode(32))  # last run where status / valid_to changed (e.g. LATEST -> HISTORIC)


class CodPcodeMaster(TimestampMixin, db.Model):
    """Every COD unit of every version, old and new P-code format in one table (pcode_master.sync_pcode_master).
    One snapshot = iso3 x pcode_format x version x valid_on; exactly one snapshot per country is the latest.
    pcode is stored as published in that version. In the ISO3 format (AFG.001.001) srcid holds the publisher's
    source id, usually the old P-code (AF0101); old and new rows join on LEGACY.pcode = ISO3.srcid.

    Versioned over syncs like the other master tables (orm/scd2.py): when HDX changes a unit's name, parent or srcid
    under the same COD version, the old row is closed and a new one added. **Current rows: valid_to_run_id IS NULL**
    (valid_from_run_id / valid_to_run_id hold the id of the sync, YYYYMMDD_HHMMSS_sync). valid_to, is_latest_version,
    source, source_modified, country_name and pf_fund_id are updated in place on the current rows, not versioned."""
    __tablename__ = "pcodeppl_cod_pcode_master"
    __table_args__ = (
        UniqueConstraint("row_key", "valid_from_run_id", name="UQ_pcodeppl_cod_pcode_master_version"),
        Index("IX_pcodeppl_cod_pcode_master_key", "row_key", "valid_to_run_id"),
        Index("IX_pcodeppl_cod_pcode_master_country", "iso3", "valid_to_run_id"),
        Index("IX_pcodeppl_cod_pcode_master_pcode", "pcode"),
        Index("IX_pcodeppl_cod_pcode_master_srcid", "srcid"),
        Index("IX_pcodeppl_cod_pcode_master_latest", "iso3", "is_latest_version", "valid_to_run_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    iso3 = Column(Unicode(3), nullable=False)
    country_name = Column(Unicode(200))          # pcodeppl_country_crosswalk.cod_country_name
    pf_fund_id = Column(Integer)                 # the pooled fund OneGMS locations use (pcode_master.pick_fund_ids)
    level = Column(Integer, nullable=False)
    pcode = Column(Unicode(100), nullable=False)
    name = Column(Unicode(400))
    parent_pcode = Column(Unicode(100))
    srcid = Column(Unicode(100))                 # HDX only; NULL in the source.coop history
    pcode_format = Column(Unicode(10), nullable=False)   # LEGACY (AF0101) | ISO3 (AFG.001.001)
    version = Column(Unicode(10), nullable=False)        # as published: v01.. (history), 1.. (new HDX format)
    valid_on = Column(Unicode(10))
    valid_to = Column(Unicode(10))
    is_latest_version = Column(Boolean, nullable=False, default=False)
    source = Column(Unicode(20), nullable=False)         # HDX | SOURCECOOP | HDX_LEGACY (legacy_cod.py)
    source_modified = Column(Unicode(80))                # HDX file: last_modified|md5; a sync skips an unchanged file
    latitude = Column(Float)                             # not loaded yet
    longitude = Column(Float)                            # not loaded yet
    # versioning
    row_key = Column(Unicode(200), nullable=False)       # iso3|pcode_format|version|valid_on|level|pcode
    row_hash = Column(Unicode(64), nullable=False)       # name, parent_pcode, srcid (pcode_master.unit_hash)
    change_type = Column(Unicode(10), nullable=False)    # added | changed
    valid_from_run_id = Column(Unicode(32), nullable=False)
    valid_to_run_id = Column(Unicode(32))


class CodChangePair(db.Model):
    """One comparison of two COD versions of a country and admin level by topo-tools (build_cod_change_master_v2.py),
    kept for good: its result depends only on the two parquet files (their sha256), the thresholds and the topo-tools
    version, so a run reuses it instead of computing it again (cod/change_pairs.py). A new COD version has new files,
    hence new pairs. The rows are in pcodeppl_cod_changes."""
    __tablename__ = "pcodeppl_cod_change_pairs"
    __table_args__ = (
        UniqueConstraint("iso3", "adm_level", "old_version", "new_version", "old_sha256", "new_sha256", "tau_match",
                         "tau_same", "topo_tools_version", name="UQ_pcodeppl_cod_change_pairs_pair"),
        Index("IX_pcodeppl_cod_change_pairs_used", "iso3", "last_used_run_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    iso3 = Column(Unicode(3), nullable=False)
    adm_level = Column(Integer, nullable=False)
    old_version = Column(Unicode(10), nullable=False)
    new_version = Column(Unicode(10), nullable=False)       # vNN or latest (the source.coop folder)
    comparison_type = Column(Unicode(20))                    # to_latest | adjacent | non_adjacent
    old_sha256 = Column(Unicode(64))                         # of the parquet files compared; empty = unknown, the
    new_sha256 = Column(Unicode(64))                         # pair is then computed again by the next run
    old_valid_on = Column(Unicode(10))
    new_valid_on = Column(Unicode(10))
    tau_match = Column(Float, nullable=False)
    tau_same = Column(Float, nullable=False)
    topo_tools_version = Column(Unicode(20), nullable=False)
    n_rows = Column(Integer, nullable=False, default=0)
    computed_on = Column(Unicode(10))                        # date topo-tools ran
    first_used_run_id = Column(Unicode(32))
    last_used_run_id = Column(Unicode(32))                   # the COD pages show each country's pairs of its last run


class CodChange(db.Model):
    """One row of a pair's change table: an old unit and a new unit it relates to."""
    __tablename__ = "pcodeppl_cod_changes"
    __table_args__ = (Index("IX_pcodeppl_cod_changes_lookup", "pair_id", "cod_old_pcode"),
                      Index("IX_pcodeppl_cod_changes_country", "iso3", "adm_level", "cod_old_version"))

    id = Column(Integer, primary_key=True, autoincrement=True)
    pair_id = Column(Integer, ForeignKey("pcodeppl_cod_change_pairs.id", name="FK_pcodeppl_cod_changes_pair",
                                         ondelete="CASCADE"), nullable=False)
    iso3 = Column(Unicode(3), nullable=False)
    adm_level = Column(Integer)
    cod_old_version = Column(Unicode(10))
    cod_new_version = Column(Unicode(10))
    comparison_type = Column(Unicode(20))
    cod_old_valid_on = Column(Unicode(10))
    cod_new_valid_on = Column(Unicode(10))
    cod_old_pcode = Column(Unicode(100))
    cod_old_location_name = Column(Unicode(400))
    cod_new_pcode = Column(Unicode(100))
    cod_new_location_name = Column(Unicode(400))
    relationship_class = Column(Unicode(20))
    match_method = Column(Unicode(50))
    a_in_b = Column(Float)
    b_in_a = Column(Float)
    similarity = Column(Float)


class CountryCrosswalk(TimestampMixin, db.Model):
    """OneGMS pooled fund (all 12 columns of the GlobalGenericDataExtract, prefix onegms_) joined to its COD country
    (country_iso3 / country_name / country_iso2 of the HDX COD metadata, prefix cod_). One row per OneGMS fund.
    Join: onegms_pf_country_code = cod_country_iso2; cod_* are NULL when COD has no boundary for that code.
    Replaced on every COD sync (sync_cod_reference) or with `flask cod refresh-country-crosswalk`."""
    __tablename__ = "pcodeppl_country_crosswalk"
    __table_args__ = (UniqueConstraint("onegms_pf_id", name="UQ_pcodeppl_country_crosswalk_pf_id"),
                      Index("IX_pcodeppl_country_crosswalk_pf_country_code", "onegms_pf_country_code"),
                      Index("IX_pcodeppl_country_crosswalk_cod_iso3", "cod_country_iso3"))

    id = Column(Integer, primary_key=True, autoincrement=True)
    # OneGMS (source column in the comment)
    onegms_pf_id = Column(Integer, nullable=False)               # PFId
    onegms_pf_name = Column(Unicode(200))                        # PFName
    onegms_a_agent = Column(Unicode(50))                         # AAgent
    onegms_ma_agent = Column(Unicode(50))                        # MAAgent
    onegms_pf_abbrv = Column(Unicode(20))                        # PFAbbrv
    onegms_pf_lat = Column(Float)                                # PFLat
    onegms_pf_long = Column(Float)                               # PFLong
    onegms_pf_country_code = Column(Unicode(10))                 # PFCountryCode (ISO2)
    onegms_is_public = Column(Boolean)                           # IsPublic
    onegms_fund_status = Column(Unicode(20))                     # FundStatus
    onegms_pool_fund_code_abbrv = Column(Unicode(20))            # PoolFundCodeAbbrv
    onegms_parent_pf_id = Column(Integer)                        # ParentPFId
    # COD (HDX global_admin_boundaries_metadata_latest.csv)
    cod_country_iso3 = Column(Unicode(3))
    cod_country_name = Column(Unicode(200))
    cod_country_iso2 = Column(Unicode(2))
