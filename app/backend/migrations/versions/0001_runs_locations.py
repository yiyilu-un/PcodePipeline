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
        "cod_run",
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
        sa.PrimaryKeyConstraint("id", name="PK_cod_run"),
    )
    op.create_table(
        "cod_run_step",
        sa.Column("id", sa.Integer(), autoincrement=True),
        sa.Column("run_id", sa.Unicode(32), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("step", sa.Unicode(200), nullable=False),
        sa.Column("status", sa.Unicode(20)),
        sa.Column("rows", sa.Integer()),
        sa.Column("seconds", sa.Float()),
        sa.Column("details_json", sa.UnicodeText()),
        sa.PrimaryKeyConstraint("id", name="PK_cod_run_step"),
        sa.ForeignKeyConstraint(["run_id"], ["cod_run.id"], name="FK_cod_run_step_run", ondelete="CASCADE"),
        sa.UniqueConstraint("run_id", "seq", name="UQ_cod_run_step_run_seq"),
    )
    op.create_index("ix_cod_run_step_run_id", "cod_run_step", ["run_id"])

    op.create_table(
        "cod_location",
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
        sa.PrimaryKeyConstraint("id", name="PK_cod_location"),
        sa.UniqueConstraint("key_hash", name="UQ_cod_location_key_hash"),
    )
    op.create_index("ix_cod_location_pooled_fund_id", "cod_location", ["pooled_fund_id"])
    op.create_index("ix_cod_location_iso3", "cod_location", ["iso3"])

    op.create_table(
        "cod_location_result",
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
        sa.PrimaryKeyConstraint("id", name="PK_cod_location_result"),
        sa.ForeignKeyConstraint(["run_id"], ["cod_run.id"], name="FK_cod_location_result_run", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["location_id"], ["cod_location.id"], name="FK_cod_location_result_location"),
        sa.UniqueConstraint("run_id", "location_id", name="UQ_cod_location_result_run_location"),
    )
    op.create_index("IX_cod_location_result_location", "cod_location_result", ["location_id", "run_id"])
    op.create_index("IX_cod_location_result_run_review", "cod_location_result", ["run_id", "needs_review"])

    op.create_table(
        "cod_location_candidate",
        sa.Column("id", sa.Integer(), autoincrement=True),
        sa.Column("result_id", sa.Integer(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("new_code", sa.Unicode(100)),
        sa.Column("new_name", sa.Unicode(400)),
        sa.Column("relationship_class", sa.Unicode(50)),
        sa.Column("a_in_b", sa.Float()),
        sa.Column("b_in_a", sa.Float()),
        sa.Column("similarity", sa.Float()),
        sa.PrimaryKeyConstraint("id", name="PK_cod_location_candidate"),
        sa.ForeignKeyConstraint(["result_id"], ["cod_location_result.id"], name="FK_cod_location_candidate_result",
                                ondelete="CASCADE"),
    )
    op.create_index("ix_cod_location_candidate_result_id", "cod_location_candidate", ["result_id"])


def downgrade():
    op.drop_table("cod_location_candidate")
    op.drop_table("cod_location_result")
    op.drop_table("cod_location")
    op.drop_table("cod_run_step")
    op.drop_table("cod_run")
