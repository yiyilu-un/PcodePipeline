"""template versions and hpc master

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-07 10:06:51.103073
"""
from alembic import op
import sqlalchemy as sa


revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():

    op.create_table('pcodeppl_hpc_severities',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('row_key', sa.Unicode(length=200), nullable=False),
    sa.Column('plan_year', sa.Integer(), nullable=True),
    sa.Column('plan_id', sa.Integer(), nullable=True),
    sa.Column('country', sa.Unicode(length=100), nullable=True),
    sa.Column('custom_ref', sa.Unicode(length=50), nullable=True),
    sa.Column('cluster', sa.Unicode(length=100), nullable=True),
    sa.Column('disaggregation_location', sa.Unicode(length=400), nullable=True),
    sa.Column('pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('admin0_pcode', sa.Unicode(length=20), nullable=True),
    sa.Column('admin1_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('people_in_need', sa.Float(), nullable=True),
    sa.Column('people_targeted', sa.Float(), nullable=True),
    sa.Column('people_targeted_prioritized', sa.Float(), nullable=True),
    sa.Column('people_reached', sa.Float(), nullable=True),
    sa.Column('people_reached_prioritized', sa.Float(), nullable=True),
    sa.Column('adm_level', sa.Integer(), nullable=True),
    sa.Column('severity', sa.Integer(), nullable=True),
    sa.Column('ic_severity', sa.Integer(), nullable=True),
    sa.Column('global_cluster_id', sa.Integer(), nullable=True),
    sa.Column('global_cluster_name', sa.Unicode(length=200), nullable=True),
    sa.Column('pf_id', sa.Integer(), nullable=True),
    sa.Column('row_hash', sa.Unicode(length=64), nullable=False),
    sa.Column('change_type', sa.Unicode(length=10), nullable=False),
    sa.Column('valid_from_run_id', sa.Unicode(length=32), nullable=False),
    sa.Column('valid_to_run_id', sa.Unicode(length=32), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('IX_pcodeppl_hpc_severities_from', 'pcodeppl_hpc_severities', ['valid_from_run_id'], unique=False)
    op.create_index('IX_pcodeppl_hpc_severities_key', 'pcodeppl_hpc_severities', ['row_key', 'valid_to_run_id'], unique=False)
    op.create_index('IX_pcodeppl_hpc_severities_pcode', 'pcodeppl_hpc_severities', ['pcode', 'adm_level', 'valid_to_run_id'], unique=False)
    op.create_index('IX_pcodeppl_hpc_severities_to', 'pcodeppl_hpc_severities', ['valid_to_run_id'], unique=False)
    op.create_table('pcodeppl_run_template_versions',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('run_id', sa.Unicode(length=32), nullable=False),
    sa.Column('pooled_fund_id', sa.Integer(), nullable=True),
    sa.Column('pooled_fund_name', sa.Unicode(length=200), nullable=True),
    sa.Column('iso3', sa.Unicode(length=3), nullable=True),
    sa.Column('allocation_year', sa.Integer(), nullable=True),
    sa.Column('location_mapped_code', sa.Unicode(length=50), nullable=True),
    sa.Column('latest_cod_version', sa.Unicode(length=20), nullable=True),
    sa.Column('candidate_versions', sa.Unicode(length=200), nullable=True),
    sa.Column('candidate_validity', sa.Unicode(length=1000), nullable=True),
    sa.Column('mapping_status', sa.Unicode(length=50), nullable=True),
    sa.Column('final_cod_version', sa.Unicode(length=50), nullable=True),
    sa.Column('location_records', sa.Integer(), nullable=True),
    sa.Column('pcode_rows', sa.Integer(), nullable=True),
    sa.Column('country_match_rule', sa.Unicode(length=100), nullable=True),
    sa.Column('note', sa.Unicode(length=2000), nullable=True),
    sa.ForeignKeyConstraint(['run_id'], ['pcodeppl_runs.id'], name='FK_pcodeppl_run_template_versions_run', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('IX_pcodeppl_run_template_versions_run', 'pcodeppl_run_template_versions', ['run_id', 'pooled_fund_id'], unique=False)
    op.add_column('pcodeppl_runs', sa.Column('hpc_added', sa.Integer(), nullable=True))
    op.add_column('pcodeppl_runs', sa.Column('hpc_changed', sa.Integer(), nullable=True))
    op.add_column('pcodeppl_runs', sa.Column('hpc_removed', sa.Integer(), nullable=True))


def downgrade():

    op.drop_column('pcodeppl_runs', 'hpc_removed')
    op.drop_column('pcodeppl_runs', 'hpc_changed')
    op.drop_column('pcodeppl_runs', 'hpc_added')
    op.drop_index('IX_pcodeppl_run_template_versions_run', table_name='pcodeppl_run_template_versions')
    op.drop_table('pcodeppl_run_template_versions')
    op.drop_index('IX_pcodeppl_hpc_severities_to', table_name='pcodeppl_hpc_severities')
    op.drop_index('IX_pcodeppl_hpc_severities_pcode', table_name='pcodeppl_hpc_severities')
    op.drop_index('IX_pcodeppl_hpc_severities_key', table_name='pcodeppl_hpc_severities')
    op.drop_index('IX_pcodeppl_hpc_severities_from', table_name='pcodeppl_hpc_severities')
    op.drop_table('pcodeppl_hpc_severities')
