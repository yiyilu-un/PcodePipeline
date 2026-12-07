"""diff lines cod reference

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-07 06:49:04.843112
"""
from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade():
    
    op.create_table('cod_change_build',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('path', sa.Unicode(length=512), nullable=False),
    sa.Column('started_at', sa.DateTime(), nullable=True),
    sa.Column('finished_at', sa.DateTime(), nullable=True),
    sa.Column('tau_match', sa.Float(), nullable=True),
    sa.Column('tau_same', sa.Float(), nullable=True),
    sa.Column('only_compare_with_latest', sa.Integer(), nullable=True),
    sa.Column('topo_tools_version', sa.Unicode(length=20), nullable=True),
    sa.Column('countries', sa.Integer(), nullable=True),
    sa.Column('n_rows', sa.Integer(), nullable=True),
    sa.Column('run_info_json', sa.UnicodeText(), nullable=True),
    sa.Column('first_used_run_id', sa.Unicode(length=32), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('path')
    )
    op.create_table('cod_pcode',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('iso3', sa.Unicode(length=3), nullable=False),
    sa.Column('version', sa.Unicode(length=10), nullable=False),
    sa.Column('level', sa.Integer(), nullable=False),
    sa.Column('pcode', sa.Unicode(length=100), nullable=False),
    sa.Column('name', sa.Unicode(length=1000), nullable=True),
    sa.Column('parent_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('first_seen_run_id', sa.Unicode(length=32), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('IX_cod_pcode_lookup', 'cod_pcode', ['iso3', 'version', 'level', 'pcode'], unique=False)
    op.create_index('IX_cod_pcode_pcode', 'cod_pcode', ['pcode'], unique=False)
    op.create_table('cod_version',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('iso3', sa.Unicode(length=3), nullable=False),
    sa.Column('country_name', sa.Unicode(length=200), nullable=True),
    sa.Column('version', sa.Unicode(length=10), nullable=False),
    sa.Column('status', sa.Unicode(length=20), nullable=True),
    sa.Column('admin_levels', sa.Unicode(length=50), nullable=True),
    sa.Column('admin_level_max', sa.Integer(), nullable=True),
    sa.Column('valid_on', sa.Unicode(length=10), nullable=True),
    sa.Column('valid_to', sa.Unicode(length=10), nullable=True),
    sa.Column('feature_counts', sa.Unicode(length=400), nullable=True),
    sa.Column('issue', sa.Unicode(length=1000), nullable=True),
    sa.Column('first_seen_run_id', sa.Unicode(length=32), nullable=True),
    sa.Column('last_seen_run_id', sa.Unicode(length=32), nullable=True),
    sa.Column('status_changed_run_id', sa.Unicode(length=32), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('iso3', 'version', name='UQ_cod_version_iso3_version')
    )
    op.create_table('cod_change',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('build_id', sa.Integer(), nullable=False),
    sa.Column('iso3', sa.Unicode(length=3), nullable=False),
    sa.Column('adm_level', sa.Integer(), nullable=True),
    sa.Column('old_version', sa.Unicode(length=10), nullable=True),
    sa.Column('new_version', sa.Unicode(length=10), nullable=True),
    sa.Column('comparison_type', sa.Unicode(length=20), nullable=True),
    sa.Column('old_valid_on', sa.Unicode(length=10), nullable=True),
    sa.Column('new_valid_on', sa.Unicode(length=10), nullable=True),
    sa.Column('old_code', sa.Unicode(length=100), nullable=True),
    sa.Column('old_name', sa.Unicode(length=400), nullable=True),
    sa.Column('new_code', sa.Unicode(length=100), nullable=True),
    sa.Column('new_name', sa.Unicode(length=400), nullable=True),
    sa.Column('relationship_class', sa.Unicode(length=20), nullable=True),
    sa.Column('match_method', sa.Unicode(length=50), nullable=True),
    sa.Column('a_in_b', sa.Float(), nullable=True),
    sa.Column('b_in_a', sa.Float(), nullable=True),
    sa.Column('similarity', sa.Float(), nullable=True),
    sa.ForeignKeyConstraint(['build_id'], ['cod_change_build.id'], name='FK_cod_change_build', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('IX_cod_change_lookup', 'cod_change', ['build_id', 'iso3', 'adm_level', 'old_version', 'old_code'], unique=False)
    op.create_table('cod_line',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('line_key', sa.Unicode(length=64), nullable=False),
    sa.Column('location_id', sa.Integer(), nullable=True),
    sa.Column('pooled_fund_id', sa.Integer(), nullable=True),
    sa.Column('chf_id', sa.Unicode(length=20), nullable=True),
    sa.Column('chf_project_code', sa.Unicode(length=100), nullable=True),
    sa.Column('organization', sa.Unicode(length=400), nullable=True),
    sa.Column('allocation_year', sa.Integer(), nullable=True),
    sa.Column('allocation_type', sa.Unicode(length=400), nullable=True),
    sa.Column('project_status', sa.Unicode(length=100), nullable=True),
    sa.Column('cluster_name', sa.Unicode(length=200), nullable=True),
    sa.Column('location_path', sa.Unicode(length=1000), nullable=True),
    sa.Column('budget_percent', sa.Float(), nullable=True),
    sa.Column('budget_amount', sa.Numeric(precision=18, scale=2), nullable=True),
    sa.Column('row_hash', sa.Unicode(length=64), nullable=False),
    sa.Column('change_type', sa.Unicode(length=10), nullable=False),
    sa.Column('valid_from_run_id', sa.Unicode(length=32), nullable=False),
    sa.Column('valid_to_run_id', sa.Unicode(length=32), nullable=True),
    sa.ForeignKeyConstraint(['location_id'], ['cod_location.id'], name='FK_cod_line_location'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('IX_cod_line_from', 'cod_line', ['valid_from_run_id'], unique=False)
    op.create_index('IX_cod_line_key', 'cod_line', ['line_key', 'valid_to_run_id'], unique=False)
    op.create_index('IX_cod_line_location', 'cod_line', ['location_id', 'valid_to_run_id'], unique=False)
    op.create_index('IX_cod_line_to', 'cod_line', ['valid_to_run_id'], unique=False)
    op.create_table('cod_run_diff',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('run_id', sa.Unicode(length=32), nullable=False),
    sa.Column('prev_run_id', sa.Unicode(length=32), nullable=False),
    sa.Column('location_id', sa.Integer(), nullable=False),
    sa.Column('change_type', sa.Unicode(length=10), nullable=False),
    sa.Column('categories', sa.Unicode(length=50), nullable=True),
    sa.Column('changed_fields_json', sa.UnicodeText(), nullable=True),
    sa.ForeignKeyConstraint(['location_id'], ['cod_location.id'], name='FK_cod_run_diff_location'),
    sa.ForeignKeyConstraint(['run_id'], ['cod_run.id'], name='FK_cod_run_diff_run', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_cod_run_diff_location_id'), 'cod_run_diff', ['location_id'], unique=False)
    op.create_index(op.f('ix_cod_run_diff_run_id'), 'cod_run_diff', ['run_id'], unique=False)
    op.add_column('cod_run', sa.Column('change_build_id', sa.Integer(), nullable=True))
    op.add_column('cod_run', sa.Column('lines_loaded', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('cod_run', sa.Column('diff_added', sa.Integer(), nullable=True))
    op.add_column('cod_run', sa.Column('diff_removed', sa.Integer(), nullable=True))
    op.add_column('cod_run', sa.Column('diff_changed', sa.Integer(), nullable=True))
    op.add_column('cod_run', sa.Column('diff_mapping_changed', sa.Integer(), nullable=True))
    op.add_column('cod_run', sa.Column('diff_review_resolved', sa.Integer(), nullable=True))
    op.add_column('cod_run', sa.Column('diff_review_new', sa.Integer(), nullable=True))
    op.add_column('cod_run', sa.Column('lines_added', sa.Integer(), nullable=True))
    op.add_column('cod_run', sa.Column('lines_changed', sa.Integer(), nullable=True))
    op.add_column('cod_run', sa.Column('lines_removed', sa.Integer(), nullable=True))



def downgrade():
    
    op.drop_column('cod_run', 'lines_removed')
    op.drop_column('cod_run', 'lines_changed')
    op.drop_column('cod_run', 'lines_added')
    op.drop_column('cod_run', 'diff_review_new')
    op.drop_column('cod_run', 'diff_review_resolved')
    op.drop_column('cod_run', 'diff_mapping_changed')
    op.drop_column('cod_run', 'diff_changed')
    op.drop_column('cod_run', 'diff_removed')
    op.drop_column('cod_run', 'diff_added')
    op.drop_column('cod_run', 'lines_loaded', mssql_drop_default=True)
    op.drop_column('cod_run', 'change_build_id')
    op.drop_index(op.f('ix_cod_run_diff_run_id'), table_name='cod_run_diff')
    op.drop_index(op.f('ix_cod_run_diff_location_id'), table_name='cod_run_diff')
    op.drop_table('cod_run_diff')
    op.drop_index('IX_cod_line_to', table_name='cod_line')
    op.drop_index('IX_cod_line_location', table_name='cod_line')
    op.drop_index('IX_cod_line_key', table_name='cod_line')
    op.drop_index('IX_cod_line_from', table_name='cod_line')
    op.drop_table('cod_line')
    op.drop_index('IX_cod_change_lookup', table_name='cod_change')
    op.drop_table('cod_change')
    op.drop_table('cod_version')
    op.drop_index('IX_cod_pcode_pcode', table_name='cod_pcode')
    op.drop_index('IX_cod_pcode_lookup', table_name='cod_pcode')
    op.drop_table('cod_pcode')
    op.drop_table('cod_change_build')

