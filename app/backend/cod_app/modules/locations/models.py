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
    __tablename__ = "cod_location"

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
    first_seen_run_id = Column(Unicode(32))
    last_seen_run_id = Column(Unicode(32))


class LocationResult(db.Model):
    __tablename__ = "cod_location_result"
    __table_args__ = (
        UniqueConstraint("run_id", "location_id", name="UQ_cod_location_result_run_location"),
        Index("IX_cod_location_result_location", "location_id", "run_id"),
        Index("IX_cod_location_result_run_review", "run_id", "needs_review"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Unicode(32), ForeignKey("cod_run.id", name="FK_cod_location_result_run", ondelete="CASCADE"),
                    nullable=False)
    location_id = Column(Integer, ForeignKey("cod_location.id", name="FK_cod_location_result_location"),
                         nullable=False)
    pcode_upgraded = Column(Unicode(100))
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


class Line(db.Model):
    """OneGMS line (project x location x cluster) history, SCD2 over runs: a new row only when the line changes.
    Current = valid_to_run_id IS NULL. As of run R: valid_from_run_id <= R AND (valid_to_run_id IS NULL OR > R)."""
    __tablename__ = "cod_line"
    __table_args__ = (
        Index("IX_cod_line_key", "line_key", "valid_to_run_id"),
        Index("IX_cod_line_location", "location_id", "valid_to_run_id"),
        Index("IX_cod_line_from", "valid_from_run_id"),
        Index("IX_cod_line_to", "valid_to_run_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    line_key = Column(Unicode(64), nullable=False)        # LocationBeneficiaryId|ClusterId
    location_id = Column(Integer, ForeignKey("cod_location.id", name="FK_cod_line_location"))  # finest level
    pooled_fund_id = Column(Integer)
    chf_id = Column(Unicode(20))
    chf_project_code = Column(Unicode(100))
    organization = Column(Unicode(400))
    allocation_year = Column(Integer)
    allocation_type = Column(Unicode(400))
    project_status = Column(Unicode(100))
    cluster_name = Column(Unicode(200))
    location_path = Column(Unicode(1000))
    budget_percent = Column(Float)
    budget_amount = Column(Numeric(18, 2))
    row_hash = Column(Unicode(64), nullable=False)
    change_type = Column(Unicode(10), nullable=False)     # added | changed
    valid_from_run_id = Column(Unicode(32), nullable=False)
    valid_to_run_id = Column(Unicode(32))


class LocationCandidate(db.Model):
    """One row per candidate new P-code (the |-joined new_code / a_in_b / ... fields split up)."""
    __tablename__ = "cod_location_candidate"

    id = Column(Integer, primary_key=True, autoincrement=True)
    result_id = Column(Integer, ForeignKey("cod_location_result.id", name="FK_cod_location_candidate_result",
                                           ondelete="CASCADE"), nullable=False, index=True)
    seq = Column(Integer, nullable=False)
    new_code = Column(Unicode(100))
    new_name = Column(Unicode(400))
    relationship_class = Column(Unicode(50))
    a_in_b = Column(Float)
    b_in_a = Column(Float)
    similarity = Column(Float)
