"""A pipeline run (one output/runs/<run_id> folder) and its steps, as ingested."""
from __future__ import annotations

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, Unicode, UnicodeText, UniqueConstraint

from ...orm.base import TimestampMixin, db


class Run(TimestampMixin, db.Model):
    __tablename__ = "pcodeppl_runs"

    id = Column(Unicode(32), primary_key=True)          # the run folder name, YYYYMMDD_HHMMSS
    status = Column(Unicode(20), nullable=False)        # manifest status: ok | failed | running
    started_at = Column(DateTime)
    finished_at = Column(DateTime)
    git_commit = Column(Unicode(64))
    python_version = Column(Unicode(32))
    run_dir = Column(Unicode(512))
    params_json = Column(UnicodeText)
    sources_json = Column(UnicodeText)
    manifest_json = Column(UnicodeText)
    previous_run_id = Column(Unicode(32))               # the run compared against (previous ingested ok run)
    is_full = Column(Boolean, nullable=False, default=True)  # False when run with --fund / --iso3
    n_lines = Column(Integer)
    n_locations = Column(Integer)
    n_locations_review = Column(Integer)
    n_lines_review = Column(Integer)
    ingested_at = Column(DateTime)
    # P2: the change table used, and what changed against previous_run_id
    change_build_id = Column(Integer)
    lines_loaded = Column(Boolean, nullable=False, default=False)   # pcodeppl_onegms_locations history includes this run
    diff_added = Column(Integer)
    diff_removed = Column(Integer)
    diff_changed = Column(Integer)          # any compared field differs
    diff_mapping_changed = Column(Integer)  # the mapping itself (suggested P-code, relationship, ...) differs
    diff_review_resolved = Column(Integer)  # needed review before, clean now
    diff_review_new = Column(Integer)       # clean before, needs review now
    lines_added = Column(Integer)
    lines_changed = Column(Integer)
    lines_removed = Column(Integer)


class RunDiff(db.Model):
    """Location-level difference between a run and its previous_run_id (unchanged locations are not stored)."""
    __tablename__ = "pcodeppl_run_diffs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Unicode(32), ForeignKey("pcodeppl_runs.id", name="FK_pcodeppl_run_diffs_run", ondelete="CASCADE"),
                    nullable=False, index=True)
    prev_run_id = Column(Unicode(32), nullable=False)
    location_id = Column(Integer, ForeignKey("pcodeppl_onegms_locations_distinct.id", name="FK_pcodeppl_run_diffs_location"), nullable=False,
                         index=True)
    change_type = Column(Unicode(10), nullable=False)    # added | removed | changed
    categories = Column(Unicode(50))                     # comma-separated: mapping, review, usage
    changed_fields_json = Column(UnicodeText)            # {"field": [old, new], ...}


class RunStep(db.Model):
    __tablename__ = "pcodeppl_run_steps"
    __table_args__ = (UniqueConstraint("run_id", "seq", name="UQ_pcodeppl_run_steps_run_seq"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Unicode(32), ForeignKey("pcodeppl_runs.id", name="FK_pcodeppl_run_steps_run", ondelete="CASCADE"),
                    nullable=False, index=True)
    seq = Column(Integer, nullable=False)
    step = Column(Unicode(200), nullable=False)
    status = Column(Unicode(20))
    rows = Column(Integer)
    seconds = Column(Float)
    details_json = Column(UnicodeText)   # every other key of the manifest step (counts, outputs, ...)
