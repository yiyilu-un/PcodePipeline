"""Distinct OneGMS locations (stable identity across runs) and their mapping result per run.

Identity = extract_onegms_distinct_locations.KEY:
    PooledFundId, LocationMappedCode, LocationName, LocationLongitude, LocationLatitude, LocationPCode, adminLevel
hashed into key_hash. A location row is created the first time a run contains it and never changes.
"""
from __future__ import annotations

from sqlalchemy import (Boolean, Column, Float, ForeignKey, Index, Integer, Numeric, Unicode, UnicodeText,
                        UniqueConstraint)

from ...orm.base import db


class Location(db.Model):
    __tablename__ = "pcodeppl_onegms_locations_distinct"

    id = Column(Integer, primary_key=True, autoincrement=True)
    key_hash = Column(Unicode(64), nullable=False, unique=True)
    pooled_fund_id = Column(Integer, index=True)
    pooled_fund_name = Column(Unicode(200))
    iso3 = Column(Unicode(3), index=True)
    location_mapped_code = Column(Unicode(50))
    location_name = Column(Unicode(400))
    longitude = Column(Unicode(40))      # kept as text: part of the identity, exactly as in OneGMS
    latitude = Column(Unicode(40))
    location_pcode = Column(Unicode(100))
    admin_level = Column(Integer)
    # OneGMS parent: Location<admin_level-1>PCode / Name of the location's rows, as in OneGMS (the most frequent when
    # rows disagree). Not part of the identity; set from the newest run that saw the location.
    parent_pcode = Column(Unicode(100))
    parent_name = Column(Unicode(400))
    # AllocationYear of the location's OneGMS lines, |-joined when several (e.g. 2024|2025). Not part of the identity;
    # set from the newest run that saw the location.
    allocation_year = Column(Unicode(200))
    first_seen_run_id = Column(Unicode(32))
    last_seen_run_id = Column(Unicode(32))


class LocationResult(db.Model):
    __tablename__ = "pcodeppl_run_location_results"
    __table_args__ = (
        UniqueConstraint("run_id", "location_id", name="UQ_pcodeppl_run_location_results_run_location"),
        Index("IX_pcodeppl_run_location_results_location", "location_id", "run_id"),
        Index("IX_pcodeppl_run_location_results_run_review", "run_id", "needs_review"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Unicode(32), ForeignKey("pcodeppl_runs.id", name="FK_pcodeppl_run_location_results_run", ondelete="CASCADE"),
                    nullable=False)
    location_id = Column(Integer, ForeignKey("pcodeppl_onegms_locations_distinct.id", name="FK_pcodeppl_run_location_results_location"),
                         nullable=False)
    pcode_upgraded = Column(Unicode(100))
    parent_pcode_upgraded = Column(Unicode(100))   # the OneGMS parent's P-code after the same upgrade rules
    source_version = Column(Unicode(50))
    latest_version = Column(Unicode(20))
    old_pcode = Column(Unicode(100))
    old_name = Column(Unicode(400))
    relationship_class = Column(Unicode(100))   # may be |-joined when several candidates
    match_method = Column(Unicode(100))
    split_pcode = Column(Unicode(100))
    split_name = Column(Unicode(400))
    split_method = Column(Unicode(100))
    suggested_pcode = Column(Unicode(100))      # the single new P-code the pipeline proposes, else empty
    suggested_name = Column(Unicode(400))
    n_candidates = Column(Integer, nullable=False, default=0)
    needs_review = Column(Boolean, nullable=False, default=False)
    review_reasons = Column(Unicode(400))       # comma-separated reason codes (see ingest.REASONS)
    review_text = Column(UnicodeText)           # COD_ManualReview as written by the pipeline
    line_count = Column(Integer, nullable=False, default=0)          # OneGMS lines at their finest level
    budget_amount = Column(Numeric(18, 2), nullable=False, default=0)
    result_hash = Column(Unicode(64), nullable=False)                # hash of all mapping fields, for diffs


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
    location_id = Column(Integer, ForeignKey("pcodeppl_onegms_locations_distinct.id",
                                             name="FK_pcodeppl_onegms_locations_location"))  # finest level
    # the CSV columns
    onegms_admin_level = Column(Integer)
    onegms_pcode = Column(Unicode(100))
    onegms_pcode_upgraded = Column(Unicode(100))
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


class LocationCandidate(db.Model):
    """One row per candidate new P-code (the |-joined new_code / a_in_b / ... fields split up)."""
    __tablename__ = "pcodeppl_run_location_candidates"

    id = Column(Integer, primary_key=True, autoincrement=True)
    result_id = Column(Integer, ForeignKey("pcodeppl_run_location_results.id", name="FK_pcodeppl_run_location_candidates_result",
                                           ondelete="CASCADE"), nullable=False, index=True)
    seq = Column(Integer, nullable=False)
    new_code = Column(Unicode(100))
    new_name = Column(Unicode(400))
    relationship_class = Column(Unicode(50))
    a_in_b = Column(Float)
    b_in_a = Column(Float)
    similarity = Column(Float)
