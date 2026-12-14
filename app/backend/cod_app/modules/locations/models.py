"""OneGMS locations and lines.

LocationMaster: one row per version of a distinct OneGMS location, with its mapping to the latest COD (SCD2, orm/scd2.py).
OnegmsLocation: every OneGMS line (project x location x cluster), also SCD2.

Location identity = extract_onegms_distinct_locations.KEY:
    PooledFundId, LocationMappedCode, LocationName, LocationLongitude, LocationLatitude, LocationPCode, adminLevel
hashed into key_hash.
"""
from __future__ import annotations

from sqlalchemy import Boolean, Column, Float, Index, Integer, Numeric, Unicode, UnicodeText

from ...orm.base import db


class LocationMaster(db.Model):
    """Current locations = valid_to_run_id IS NULL. As of run R: valid_from_run_id <= R AND (valid_to_run_id IS NULL
    OR > R). A new row is written only when something about the location changes; location_id stays the same over all
    versions of a location (also when it disappears and comes back)."""
    __tablename__ = "pcodeppl_onegms_location_master"
    __table_args__ = (
        Index("IX_pcodeppl_onegms_location_master_key", "key_hash", "valid_to_run_id"),
        Index("IX_pcodeppl_onegms_location_master_location", "location_id", "valid_to_run_id"),
        Index("IX_pcodeppl_onegms_location_master_cod_pcode", "cod_new_pcode", "valid_to_run_id"),
        Index("IX_pcodeppl_onegms_location_master_fund", "pooled_fund_id", "valid_to_run_id"),
        Index("IX_pcodeppl_onegms_location_master_iso3", "iso3", "valid_to_run_id"),
        Index("IX_pcodeppl_onegms_location_master_from", "valid_from_run_id"),
        Index("IX_pcodeppl_onegms_location_master_to", "valid_to_run_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    location_id = Column(Integer, nullable=False)
    key_hash = Column(Unicode(64), nullable=False)
    # OneGMS
    pooled_fund_id = Column(Integer)
    pooled_fund_name = Column(Unicode(200))
    iso3 = Column(Unicode(3))
    location_mapped_code = Column(Unicode(50))
    admin_level = Column(Integer)
    onegms_pcode = Column(Unicode(100))
    onegms_location_name = Column(Unicode(400))
    longitude = Column(Unicode(40))      # kept as text: part of the identity, exactly as in OneGMS
    latitude = Column(Unicode(40))
    # Location<admin_level-1>PCode / Name of the location's rows (the most frequent when rows disagree)
    onegms_parent_pcode = Column(Unicode(100))
    onegms_parent_location_name = Column(Unicode(400))
    allocation_year = Column(Unicode(200))           # of the location's OneGMS lines, |-joined (2024|2025)
    onegms_normalized_pcode = Column(Unicode(100))
    onegms_normalized_parent_pcode = Column(Unicode(100))   # the OneGMS parent's P-code after the same format rules
    # COD: old = the version the OneGMS template used, new = the latest
    cod_old_version = Column(Unicode(50))
    cod_old_pcode = Column(Unicode(100))
    cod_old_location_name = Column(Unicode(400))
    cod_new_version = Column(Unicode(20))
    cod_new_pcode = Column(Unicode(100))             # the single new P-code the pipeline proposes, else empty
    cod_new_location_name = Column(Unicode(400))
    relationship_class = Column(Unicode(100))        # may be |-joined when several candidates
    match_method = Column(Unicode(100))
    cod_split_pcode = Column(Unicode(100))
    cod_split_location_name = Column(Unicode(400))
    cod_split_method = Column(Unicode(100))
    n_candidates = Column(Integer, nullable=False, default=0)
    # [{cod_new_pcode, cod_new_location_name, relationship_class, a_in_b, b_in_a, similarity}, ...]
    cod_candidates_json = Column(UnicodeText)
    # review
    needs_review = Column(Boolean, nullable=False, default=False)
    review_reasons = Column(Unicode(400))            # comma-separated reason codes (see ingest.REASONS)
    review_text = Column(UnicodeText)                # COD_ManualReview as written by the pipeline
    # usage
    line_count = Column(Integer, nullable=False, default=0)          # OneGMS lines at their finest level
    budget_amount = Column(Numeric(18, 2), nullable=False, default=0)
    # versioning
    row_hash = Column(Unicode(64), nullable=False)
    change_type = Column(Unicode(10), nullable=False)     # added | changed
    valid_from_run_id = Column(Unicode(32), nullable=False)
    valid_to_run_id = Column(Unicode(32))


class OnegmsLocation(db.Model):
    """Master table: every OneGMS line (project x location x cluster) with all columns of
    staged/onegms_locations_levels.csv (see onegms_columns.ONEGMS_COLUMNS), versioned over runs (SCD2):
    a new row only when the line changes. Line key = LocationBeneficiaryId|ClusterId.
    Current = valid_to_run_id IS NULL. As of run R: valid_from_run_id <= R AND (valid_to_run_id IS NULL OR > R)."""
    __tablename__ = "pcodeppl_onegms_locations"
    __table_args__ = (
        Index("IX_pcodeppl_onegms_locations_key", "line_key", "valid_to_run_id"),
        Index("IX_pcodeppl_onegms_locations_location", "location_id", "valid_to_run_id"),
        Index("IX_pcodeppl_onegms_locations_fund", "pooled_fund_id", "valid_to_run_id"),
        Index("IX_pcodeppl_onegms_locations_from", "valid_from_run_id"),
        Index("IX_pcodeppl_onegms_locations_to", "valid_to_run_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    line_key = Column(Unicode(64), nullable=False)        # LocationBeneficiaryId|ClusterId
    # derived
    iso3 = Column(Unicode(3))                             # from CHFProjectCode (2nd token)
    location_id = Column(Integer)                         # LocationMaster.location_id of the line's finest level
    # the CSV columns
    onegms_admin_level = Column(Integer)
    onegms_pcode = Column(Unicode(100))
    onegms_normalized_pcode = Column(Unicode(100))
    onegms_location_name = Column(Unicode(400))
    pooled_fund_id = Column(Integer)
    pooled_fund_name = Column(Unicode(200))
    chf_id = Column(Integer)
    chf_project_code = Column(Unicode(100))
    organization_name = Column(Unicode(400))
    organization_acronym = Column(Unicode(100))
    organization_type = Column(Unicode(100))
    allocation_type_name = Column(Unicode(400))
    allocation_year = Column(Integer)
    project_status = Column(Unicode(100))
    project_budget = Column(Numeric(18, 2))
    cluster_id = Column(Integer)
    cluster_name = Column(Unicode(200))
    location_beneficiary_id = Column(Integer)
    location_path = Column(Unicode(1000))
    location_mapped_code = Column(Unicode(50))
    location1_name = Column(Unicode(400))
    location1_longitude = Column(Unicode(40))
    location1_latitude = Column(Unicode(40))
    location2_name = Column(Unicode(400))
    location2_longitude = Column(Unicode(40))
    location2_latitude = Column(Unicode(40))
    location3_name = Column(Unicode(400))
    location3_longitude = Column(Unicode(40))
    location3_latitude = Column(Unicode(40))
    location4_name = Column(Unicode(400))
    location4_longitude = Column(Unicode(40))
    location4_latitude = Column(Unicode(40))
    location5_name = Column(Unicode(400))
    location5_longitude = Column(Unicode(40))
    location5_latitude = Column(Unicode(40))
    location6_name = Column(Unicode(400))
    location6_longitude = Column(Unicode(40))
    location6_latitude = Column(Unicode(40))
    budget_percent = Column(Float)
    budget_amount = Column(Numeric(18, 2))
    location1_pcode = Column(Unicode(100))
    location2_pcode = Column(Unicode(100))
    location3_pcode = Column(Unicode(100))
    location4_pcode = Column(Unicode(100))
    location5_pcode = Column(Unicode(100))
    location6_pcode = Column(Unicode(100))
    # versioning
    row_hash = Column(Unicode(64), nullable=False)
    change_type = Column(Unicode(10), nullable=False)     # added | changed
    valid_from_run_id = Column(Unicode(32), nullable=False)
    valid_to_run_id = Column(Unicode(32))
