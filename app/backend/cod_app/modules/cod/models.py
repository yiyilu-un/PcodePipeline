"""COD reference data: versions (HDX metadata), P-codes per version, and change-table builds (old -> latest)."""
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


class CodPcode(db.Model):
    """staged/cod_pcodes.csv, one row per iso3 x version x level x P-code. A version's P-codes are loaded once."""
    __tablename__ = "pcodeppl_cod_pcodes"
    __table_args__ = (Index("IX_pcodeppl_cod_pcodes_lookup", "iso3", "version", "level", "pcode"),
                      Index("IX_pcodeppl_cod_pcodes_pcode", "pcode"))

    id = Column(Integer, primary_key=True, autoincrement=True)
    iso3 = Column(Unicode(3), nullable=False)
    version = Column(Unicode(10), nullable=False)
    level = Column(Integer, nullable=False)
    pcode = Column(Unicode(100), nullable=False)
    name = Column(Unicode(1000))
    parent_pcode = Column(Unicode(100))          # from HDX global_pcodes (latest versions only)
    first_seen_run_id = Column(Unicode(32))


class CodPcodeMaster(TimestampMixin, db.Model):
    """Every COD unit of every version, old and new P-code format in one table (pcode_master.sync_pcode_master).
    One snapshot = iso3 x pcode_format x version x valid_on; exactly one snapshot per country is the latest.
    pcode is stored as published in that version. In the ISO3 format (AFG.001.001) srcid holds the publisher's
    source id, usually the old P-code (AF0101); old and new rows join on LEGACY.pcode = ISO3.srcid."""
    __tablename__ = "pcodeppl_cod_pcode_master"
    __table_args__ = (
        UniqueConstraint("iso3", "pcode_format", "version", "valid_on", "level", "pcode",
                         name="UQ_pcodeppl_cod_pcode_master_unit"),
        Index("IX_pcodeppl_cod_pcode_master_pcode", "pcode"),
        Index("IX_pcodeppl_cod_pcode_master_srcid", "srcid"),
        Index("IX_pcodeppl_cod_pcode_master_latest", "iso3", "is_latest_version"),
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
    source = Column(Unicode(20), nullable=False)         # HDX | SOURCECOOP
    latitude = Column(Float)                             # not loaded yet
    longitude = Column(Float)                            # not loaded yet


class CodChangeBuild(db.Model):
    """One change-table folder (output/cod_change_<ts> or <run>/cod_change)."""
    __tablename__ = "pcodeppl_cod_change_builds"

    id = Column(Integer, primary_key=True, autoincrement=True)
    path = Column(Unicode(512), nullable=False, unique=True)   # relative to the project output folder
    started_at = Column(DateTime)
    finished_at = Column(DateTime)
    tau_match = Column(Float)
    tau_same = Column(Float)
    only_compare_with_latest = Column(Integer)
    topo_tools_version = Column(Unicode(20))
    countries = Column(Integer)
    n_rows = Column(Integer)
    run_info_json = Column(UnicodeText)
    first_used_run_id = Column(Unicode(32))


class CodChange(db.Model):
    __tablename__ = "pcodeppl_cod_changes"
    __table_args__ = (Index("IX_pcodeppl_cod_changes_lookup", "build_id", "iso3", "adm_level", "old_version", "old_code"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    build_id = Column(Integer, ForeignKey("pcodeppl_cod_change_builds.id", name="FK_pcodeppl_cod_change_builds", ondelete="CASCADE"),
                      nullable=False)
    iso3 = Column(Unicode(3), nullable=False)
    adm_level = Column(Integer)
    old_version = Column(Unicode(10))
    new_version = Column(Unicode(10))
    comparison_type = Column(Unicode(20))
    old_valid_on = Column(Unicode(10))
    new_valid_on = Column(Unicode(10))
    old_code = Column(Unicode(100))
    old_name = Column(Unicode(400))
    new_code = Column(Unicode(100))
    new_name = Column(Unicode(400))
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
