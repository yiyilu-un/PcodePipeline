"""runs, steps, locations, per-run results and candidates

Revision ID: 0001
Revises:
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def _audit():
    return [
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("created_by", sa.Unicode(256)),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.Unicode(256)),
    ]


def upgrade():
    op.create_table(
        "pcodeppl_runs",
        sa.Column("id", sa.Unicode(32), primary_key=True),
        sa.Column("status", sa.Unicode(20), nullable=False),
        sa.Column("started_at", sa.DateTime()),
        sa.Column("finished_at", sa.DateTime()),
        sa.Column("git_commit", sa.Unicode(64)),
        sa.Column("python_version", sa.Unicode(32)),
        sa.Column("run_dir", sa.Unicode(512)),
        sa.Column("params_json", sa.UnicodeText()),
        sa.Column("sources_json", sa.UnicodeText()),
        sa.Column("manifest_json", sa.UnicodeText()),
        sa.Column("previous_run_id", sa.Unicode(32)),
        sa.Column("is_full", sa.Boolean(), nullable=False),
        sa.Column("n_lines", sa.Integer()),
        sa.Column("n_locations", sa.Integer()),
        sa.Column("n_locations_review", sa.Integer()),
        sa.Column("n_lines_review", sa.Integer()),
        sa.Column("ingested_at", sa.DateTime()),
        *_audit(),
        sa.PrimaryKeyConstraint("id", name="PK_pcodeppl_runs"),
    )
    op.create_table(
        "pcodeppl_run_steps",
        sa.Column("id", sa.Integer(), autoincrement=True),
        sa.Column("run_id", sa.Unicode(32), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("step", sa.Unicode(200), nullable=False),
        sa.Column("status", sa.Unicode(20)),
        sa.Column("rows", sa.Integer()),
        sa.Column("seconds", sa.Float()),
        sa.Column("details_json", sa.UnicodeText()),
        sa.PrimaryKeyConstraint("id", name="PK_pcodeppl_run_steps"),
        sa.ForeignKeyConstraint(["run_id"], ["pcodeppl_runs.id"], name="FK_pcodeppl_run_steps_run", ondelete="CASCADE"),
        sa.UniqueConstraint("run_id", "seq", name="UQ_pcodeppl_run_steps_run_seq"),
    )
    op.create_index("ix_pcodeppl_run_steps_run_id", "pcodeppl_run_steps", ["run_id"])

    op.create_table(
        "pcodeppl_onegms_locations_distinct",
        sa.Column("id", sa.Integer(), autoincrement=True),
        sa.Column("key_hash", sa.Unicode(64), nullable=False),
        sa.Column("pooled_fund_id", sa.Integer()),
        sa.Column("pooled_fund_name", sa.Unicode(200)),
        sa.Column("iso3", sa.Unicode(3)),
        sa.Column("location_mapped_code", sa.Unicode(50)),
        sa.Column("location_name", sa.Unicode(400)),
        sa.Column("longitude", sa.Unicode(40)),
        sa.Column("latitude", sa.Unicode(40)),
        sa.Column("location_pcode", sa.Unicode(100)),
        sa.Column("admin_level", sa.Integer()),
        sa.Column("first_seen_run_id", sa.Unicode(32)),
        sa.Column("last_seen_run_id", sa.Unicode(32)),
        sa.PrimaryKeyConstraint("id", name="PK_pcodeppl_onegms_locations_distinct"),
        sa.UniqueConstraint("key_hash", name="UQ_pcodeppl_onegms_locations_distinct_key_hash"),
    )
    op.create_index("ix_pcodeppl_onegms_locations_distinct_pooled_fund_id", "pcodeppl_onegms_locations_distinct", ["pooled_fund_id"])
    op.create_index("ix_pcodeppl_onegms_locations_distinct_iso3", "pcodeppl_onegms_locations_distinct", ["iso3"])

    op.create_table(
        "pcodeppl_run_location_results",
        sa.Column("id", sa.Integer(), autoincrement=True),
        sa.Column("run_id", sa.Unicode(32), nullable=False),
        sa.Column("location_id", sa.Integer(), nullable=False),
        sa.Column("pcode_upgraded", sa.Unicode(100)),
        sa.Column("source_version", sa.Unicode(50)),
        sa.Column("latest_version", sa.Unicode(20)),
        sa.Column("old_pcode", sa.Unicode(100)),
        sa.Column("old_name", sa.Unicode(400)),
        sa.Column("relationship_class", sa.Unicode(100)),
        sa.Column("match_method", sa.Unicode(100)),
        sa.Column("split_pcode", sa.Unicode(100)),
        sa.Column("split_name", sa.Unicode(400)),
        sa.Column("split_method", sa.Unicode(100)),
        sa.Column("suggested_pcode", sa.Unicode(100)),
        sa.Column("suggested_name", sa.Unicode(400)),
        sa.Column("n_candidates", sa.Integer(), nullable=False),
        sa.Column("needs_review", sa.Boolean(), nullable=False),
        sa.Column("review_reasons", sa.Unicode(400)),
        sa.Column("review_text", sa.UnicodeText()),
        sa.Column("line_count", sa.Integer(), nullable=False),
        sa.Column("budget_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("result_hash", sa.Unicode(64), nullable=False),
        sa.PrimaryKeyConstraint("id", name="PK_pcodeppl_run_location_results"),
        sa.ForeignKeyConstraint(["run_id"], ["pcodeppl_runs.id"], name="FK_pcodeppl_run_location_results_run", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["location_id"], ["pcodeppl_onegms_locations_distinct.id"], name="FK_pcodeppl_run_location_results_location"),
        sa.UniqueConstraint("run_id", "location_id", name="UQ_pcodeppl_run_location_results_run_location"),
    )
    op.create_index("IX_pcodeppl_run_location_results_location", "pcodeppl_run_location_results", ["location_id", "run_id"])
    op.create_index("IX_pcodeppl_run_location_results_run_review", "pcodeppl_run_location_results", ["run_id", "needs_review"])

    op.create_table(
        "pcodeppl_run_location_candidates",
        sa.Column("id", sa.Integer(), autoincrement=True),
        sa.Column("result_id", sa.Integer(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("new_code", sa.Unicode(100)),
        sa.Column("new_name", sa.Unicode(400)),
        sa.Column("relationship_class", sa.Unicode(50)),
        sa.Column("a_in_b", sa.Float()),
        sa.Column("b_in_a", sa.Float()),
        sa.Column("similarity", sa.Float()),
        sa.PrimaryKeyConstraint("id", name="PK_pcodeppl_run_location_candidates"),
        sa.ForeignKeyConstraint(["result_id"], ["pcodeppl_run_location_results.id"], name="FK_pcodeppl_run_location_candidates_result",
                                ondelete="CASCADE"),
    )
    op.create_index("ix_pcodeppl_run_location_candidates_result_id", "pcodeppl_run_location_candidates", ["result_id"])


def downgrade():
    op.drop_table("pcodeppl_run_location_candidates")
    op.drop_table("pcodeppl_run_location_results")
    op.drop_table("pcodeppl_onegms_locations_distinct")
    op.drop_table("pcodeppl_run_steps")
    op.drop_table("pcodeppl_runs")
