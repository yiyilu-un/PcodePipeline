"""initial schema

Revision ID: 0001
Revises: 
Create Date: 2026-12-11 18:13:46.665458
"""
from alembic import op
import sqlalchemy as sa


revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():

    op.create_table('pcodeppl_cod_change_builds',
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
    op.create_table('pcodeppl_cod_pcode_master',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('iso3', sa.Unicode(length=3), nullable=False),
    sa.Column('country_name', sa.Unicode(length=200), nullable=True),
    sa.Column('pf_fund_id', sa.Integer(), nullable=True),
    sa.Column('level', sa.Integer(), nullable=False),
    sa.Column('pcode', sa.Unicode(length=100), nullable=False),
    sa.Column('name', sa.Unicode(length=400), nullable=True),
    sa.Column('parent_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('srcid', sa.Unicode(length=100), nullable=True),
    sa.Column('pcode_format', sa.Unicode(length=10), nullable=False),
    sa.Column('version', sa.Unicode(length=10), nullable=False),
    sa.Column('valid_on', sa.Unicode(length=10), nullable=True),
    sa.Column('valid_to', sa.Unicode(length=10), nullable=True),
    sa.Column('is_latest_version', sa.Boolean(), nullable=False),
    sa.Column('source', sa.Unicode(length=20), nullable=False),
    sa.Column('latitude', sa.Float(), nullable=True),
    sa.Column('longitude', sa.Float(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('created_by', sa.Unicode(length=256), nullable=True),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('updated_by', sa.Unicode(length=256), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('iso3', 'pcode_format', 'version', 'valid_on', 'level', 'pcode', name='UQ_pcodeppl_cod_pcode_master_unit')
    )
    op.create_index('IX_pcodeppl_cod_pcode_master_latest', 'pcodeppl_cod_pcode_master', ['iso3', 'is_latest_version'], unique=False)
    op.create_index('IX_pcodeppl_cod_pcode_master_pcode', 'pcodeppl_cod_pcode_master', ['pcode'], unique=False)
    op.create_index('IX_pcodeppl_cod_pcode_master_srcid', 'pcodeppl_cod_pcode_master', ['srcid'], unique=False)
    op.create_table('pcodeppl_cod_pcodes',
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
    op.create_index('IX_pcodeppl_cod_pcodes_lookup', 'pcodeppl_cod_pcodes', ['iso3', 'version', 'level', 'pcode'], unique=False)
    op.create_index('IX_pcodeppl_cod_pcodes_pcode', 'pcodeppl_cod_pcodes', ['pcode'], unique=False)
    op.create_table('pcodeppl_cod_versions',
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
    sa.UniqueConstraint('iso3', 'version', name='UQ_pcodeppl_cod_versions_iso3_version')
    )
    op.create_table('pcodeppl_country_crosswalk',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('onegms_pf_id', sa.Integer(), nullable=False),
    sa.Column('onegms_pf_name', sa.Unicode(length=200), nullable=True),
    sa.Column('onegms_a_agent', sa.Unicode(length=50), nullable=True),
    sa.Column('onegms_ma_agent', sa.Unicode(length=50), nullable=True),
    sa.Column('onegms_pf_abbrv', sa.Unicode(length=20), nullable=True),
    sa.Column('onegms_pf_lat', sa.Float(), nullable=True),
    sa.Column('onegms_pf_long', sa.Float(), nullable=True),
    sa.Column('onegms_pf_country_code', sa.Unicode(length=10), nullable=True),
    sa.Column('onegms_is_public', sa.Boolean(), nullable=True),
    sa.Column('onegms_fund_status', sa.Unicode(length=20), nullable=True),
    sa.Column('onegms_pool_fund_code_abbrv', sa.Unicode(length=20), nullable=True),
    sa.Column('onegms_parent_pf_id', sa.Integer(), nullable=True),
    sa.Column('cod_country_iso3', sa.Unicode(length=3), nullable=True),
    sa.Column('cod_country_name', sa.Unicode(length=200), nullable=True),
    sa.Column('cod_country_iso2', sa.Unicode(length=2), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('created_by', sa.Unicode(length=256), nullable=True),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('updated_by', sa.Unicode(length=256), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('onegms_pf_id', name='UQ_pcodeppl_country_crosswalk_pf_id')
    )
    op.create_index('IX_pcodeppl_country_crosswalk_cod_iso3', 'pcodeppl_country_crosswalk', ['cod_country_iso3'], unique=False)
    op.create_index('IX_pcodeppl_country_crosswalk_pf_country_code', 'pcodeppl_country_crosswalk', ['onegms_pf_country_code'], unique=False)
    op.create_table('pcodeppl_hpc',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('row_key', sa.Unicode(length=200), nullable=False),
    sa.Column('plan_year', sa.Integer(), nullable=True),
    sa.Column('plan_id', sa.Integer(), nullable=True),
    sa.Column('country', sa.Unicode(length=100), nullable=True),
    sa.Column('custom_ref', sa.Unicode(length=50), nullable=True),
    sa.Column('cluster', sa.Unicode(length=100), nullable=True),
    sa.Column('hpc_location_name', sa.Unicode(length=400), nullable=True),
    sa.Column('hpc_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('hpc_admin0_pcode', sa.Unicode(length=20), nullable=True),
    sa.Column('hpc_admin1_pcode', sa.Unicode(length=100), nullable=True),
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
    sa.Column('onegms_normalized_pcode', sa.Unicode(length=400), nullable=True),
    sa.Column('onegms_location_name', sa.Unicode(length=1000), nullable=True),
    sa.Column('onegms_allocation_year', sa.Integer(), nullable=True),
    sa.Column('row_hash', sa.Unicode(length=64), nullable=False),
    sa.Column('change_type', sa.Unicode(length=10), nullable=False),
    sa.Column('valid_from_run_id', sa.Unicode(length=32), nullable=False),
    sa.Column('valid_to_run_id', sa.Unicode(length=32), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('IX_pcodeppl_hpc_from', 'pcodeppl_hpc', ['valid_from_run_id'], unique=False)
    op.create_index('IX_pcodeppl_hpc_key', 'pcodeppl_hpc', ['row_key', 'valid_to_run_id'], unique=False)
    op.create_index('IX_pcodeppl_hpc_pcode', 'pcodeppl_hpc', ['hpc_pcode', 'adm_level', 'valid_to_run_id'], unique=False)
    op.create_index('IX_pcodeppl_hpc_to', 'pcodeppl_hpc', ['valid_to_run_id'], unique=False)
    op.create_table('pcodeppl_onegms_location_master',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('location_id', sa.Integer(), nullable=False),
    sa.Column('key_hash', sa.Unicode(length=64), nullable=False),
    sa.Column('pooled_fund_id', sa.Integer(), nullable=True),
    sa.Column('pooled_fund_name', sa.Unicode(length=200), nullable=True),
    sa.Column('iso3', sa.Unicode(length=3), nullable=True),
    sa.Column('location_mapped_code', sa.Unicode(length=50), nullable=True),
    sa.Column('admin_level', sa.Integer(), nullable=True),
    sa.Column('onegms_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('onegms_location_name', sa.Unicode(length=400), nullable=True),
    sa.Column('longitude', sa.Unicode(length=40), nullable=True),
    sa.Column('latitude', sa.Unicode(length=40), nullable=True),
    sa.Column('onegms_parent_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('onegms_parent_location_name', sa.Unicode(length=400), nullable=True),
    sa.Column('allocation_year', sa.Unicode(length=200), nullable=True),
    sa.Column('onegms_normalized_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('onegms_normalized_parent_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('cod_old_version', sa.Unicode(length=50), nullable=True),
    sa.Column('cod_old_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('cod_old_location_name', sa.Unicode(length=400), nullable=True),
    sa.Column('cod_new_version', sa.Unicode(length=20), nullable=True),
    sa.Column('cod_new_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('cod_new_location_name', sa.Unicode(length=400), nullable=True),
    sa.Column('relationship_class', sa.Unicode(length=100), nullable=True),
    sa.Column('match_method', sa.Unicode(length=100), nullable=True),
    sa.Column('cod_split_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('cod_split_location_name', sa.Unicode(length=400), nullable=True),
    sa.Column('cod_split_method', sa.Unicode(length=100), nullable=True),
    sa.Column('n_candidates', sa.Integer(), nullable=False),
    sa.Column('cod_candidates_json', sa.UnicodeText(), nullable=True),
    sa.Column('needs_review', sa.Boolean(), nullable=False),
    sa.Column('review_reasons', sa.Unicode(length=400), nullable=True),
    sa.Column('review_text', sa.UnicodeText(), nullable=True),
    sa.Column('line_count', sa.Integer(), nullable=False),
    sa.Column('budget_amount', sa.Numeric(precision=18, scale=2), nullable=False),
    sa.Column('row_hash', sa.Unicode(length=64), nullable=False),
    sa.Column('change_type', sa.Unicode(length=10), nullable=False),
    sa.Column('valid_from_run_id', sa.Unicode(length=32), nullable=False),
    sa.Column('valid_to_run_id', sa.Unicode(length=32), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('IX_pcodeppl_onegms_location_master_cod_pcode', 'pcodeppl_onegms_location_master', ['cod_new_pcode', 'valid_to_run_id'], unique=False)
    op.create_index('IX_pcodeppl_onegms_location_master_from', 'pcodeppl_onegms_location_master', ['valid_from_run_id'], unique=False)
    op.create_index('IX_pcodeppl_onegms_location_master_fund', 'pcodeppl_onegms_location_master', ['pooled_fund_id', 'valid_to_run_id'], unique=False)
    op.create_index('IX_pcodeppl_onegms_location_master_iso3', 'pcodeppl_onegms_location_master', ['iso3', 'valid_to_run_id'], unique=False)
    op.create_index('IX_pcodeppl_onegms_location_master_key', 'pcodeppl_onegms_location_master', ['key_hash', 'valid_to_run_id'], unique=False)
    op.create_index('IX_pcodeppl_onegms_location_master_location', 'pcodeppl_onegms_location_master', ['location_id', 'valid_to_run_id'], unique=False)
    op.create_index('IX_pcodeppl_onegms_location_master_to', 'pcodeppl_onegms_location_master', ['valid_to_run_id'], unique=False)
    op.create_table('pcodeppl_onegms_locations',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('line_key', sa.Unicode(length=64), nullable=False),
    sa.Column('iso3', sa.Unicode(length=3), nullable=True),
    sa.Column('location_id', sa.Integer(), nullable=True),
    sa.Column('onegms_admin_level', sa.Integer(), nullable=True),
    sa.Column('onegms_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('onegms_normalized_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('onegms_location_name', sa.Unicode(length=400), nullable=True),
    sa.Column('pooled_fund_id', sa.Integer(), nullable=True),
    sa.Column('pooled_fund_name', sa.Unicode(length=200), nullable=True),
    sa.Column('chf_id', sa.Integer(), nullable=True),
    sa.Column('chf_project_code', sa.Unicode(length=100), nullable=True),
    sa.Column('organization_name', sa.Unicode(length=400), nullable=True),
    sa.Column('organization_acronym', sa.Unicode(length=100), nullable=True),
    sa.Column('organization_type', sa.Unicode(length=100), nullable=True),
    sa.Column('allocation_type_name', sa.Unicode(length=400), nullable=True),
    sa.Column('allocation_year', sa.Integer(), nullable=True),
    sa.Column('project_status', sa.Unicode(length=100), nullable=True),
    sa.Column('project_budget', sa.Numeric(precision=18, scale=2), nullable=True),
    sa.Column('cluster_id', sa.Integer(), nullable=True),
    sa.Column('cluster_name', sa.Unicode(length=200), nullable=True),
    sa.Column('location_beneficiary_id', sa.Integer(), nullable=True),
    sa.Column('location_path', sa.Unicode(length=1000), nullable=True),
    sa.Column('location_mapped_code', sa.Unicode(length=50), nullable=True),
    sa.Column('location1_name', sa.Unicode(length=400), nullable=True),
    sa.Column('location1_longitude', sa.Unicode(length=40), nullable=True),
    sa.Column('location1_latitude', sa.Unicode(length=40), nullable=True),
    sa.Column('location2_name', sa.Unicode(length=400), nullable=True),
    sa.Column('location2_longitude', sa.Unicode(length=40), nullable=True),
    sa.Column('location2_latitude', sa.Unicode(length=40), nullable=True),
    sa.Column('location3_name', sa.Unicode(length=400), nullable=True),
    sa.Column('location3_longitude', sa.Unicode(length=40), nullable=True),
    sa.Column('location3_latitude', sa.Unicode(length=40), nullable=True),
    sa.Column('location4_name', sa.Unicode(length=400), nullable=True),
    sa.Column('location4_longitude', sa.Unicode(length=40), nullable=True),
    sa.Column('location4_latitude', sa.Unicode(length=40), nullable=True),
    sa.Column('location5_name', sa.Unicode(length=400), nullable=True),
    sa.Column('location5_longitude', sa.Unicode(length=40), nullable=True),
    sa.Column('location5_latitude', sa.Unicode(length=40), nullable=True),
    sa.Column('location6_name', sa.Unicode(length=400), nullable=True),
    sa.Column('location6_longitude', sa.Unicode(length=40), nullable=True),
    sa.Column('location6_latitude', sa.Unicode(length=40), nullable=True),
    sa.Column('budget_percent', sa.Float(), nullable=True),
    sa.Column('budget_amount', sa.Numeric(precision=18, scale=2), nullable=True),
    sa.Column('location1_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('location2_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('location3_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('location4_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('location5_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('location6_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('row_hash', sa.Unicode(length=64), nullable=False),
    sa.Column('change_type', sa.Unicode(length=10), nullable=False),
    sa.Column('valid_from_run_id', sa.Unicode(length=32), nullable=False),
    sa.Column('valid_to_run_id', sa.Unicode(length=32), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('IX_pcodeppl_onegms_locations_from', 'pcodeppl_onegms_locations', ['valid_from_run_id'], unique=False)
    op.create_index('IX_pcodeppl_onegms_locations_fund', 'pcodeppl_onegms_locations', ['pooled_fund_id', 'valid_to_run_id'], unique=False)
    op.create_index('IX_pcodeppl_onegms_locations_key', 'pcodeppl_onegms_locations', ['line_key', 'valid_to_run_id'], unique=False)
    op.create_index('IX_pcodeppl_onegms_locations_location', 'pcodeppl_onegms_locations', ['location_id', 'valid_to_run_id'], unique=False)
    op.create_index('IX_pcodeppl_onegms_locations_to', 'pcodeppl_onegms_locations', ['valid_to_run_id'], unique=False)
    op.create_table('pcodeppl_runs',
    sa.Column('id', sa.Unicode(length=32), nullable=False),
    sa.Column('status', sa.Unicode(length=20), nullable=False),
    sa.Column('started_at', sa.DateTime(), nullable=True),
    sa.Column('finished_at', sa.DateTime(), nullable=True),
    sa.Column('git_commit', sa.Unicode(length=64), nullable=True),
    sa.Column('python_version', sa.Unicode(length=32), nullable=True),
    sa.Column('run_dir', sa.Unicode(length=512), nullable=True),
    sa.Column('params_json', sa.UnicodeText(), nullable=True),
    sa.Column('sources_json', sa.UnicodeText(), nullable=True),
    sa.Column('manifest_json', sa.UnicodeText(), nullable=True),
    sa.Column('previous_run_id', sa.Unicode(length=32), nullable=True),
    sa.Column('is_full', sa.Boolean(), nullable=False),
    sa.Column('n_lines', sa.Integer(), nullable=True),
    sa.Column('n_locations', sa.Integer(), nullable=True),
    sa.Column('n_locations_review', sa.Integer(), nullable=True),
    sa.Column('n_lines_review', sa.Integer(), nullable=True),
    sa.Column('ingested_at', sa.DateTime(), nullable=True),
    sa.Column('change_build_id', sa.Integer(), nullable=True),
    sa.Column('lines_loaded', sa.Boolean(), nullable=False),
    sa.Column('diff_added', sa.Integer(), nullable=True),
    sa.Column('diff_removed', sa.Integer(), nullable=True),
    sa.Column('diff_changed', sa.Integer(), nullable=True),
    sa.Column('diff_mapping_changed', sa.Integer(), nullable=True),
    sa.Column('diff_review_resolved', sa.Integer(), nullable=True),
    sa.Column('diff_review_new', sa.Integer(), nullable=True),
    sa.Column('lines_added', sa.Integer(), nullable=True),
    sa.Column('lines_changed', sa.Integer(), nullable=True),
    sa.Column('lines_removed', sa.Integer(), nullable=True),
    sa.Column('hpc_added', sa.Integer(), nullable=True),
    sa.Column('hpc_changed', sa.Integer(), nullable=True),
    sa.Column('hpc_removed', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('created_by', sa.Unicode(length=256), nullable=True),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('updated_by', sa.Unicode(length=256), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('pcodeppl_cod_changes',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('build_id', sa.Integer(), nullable=False),
    sa.Column('iso3', sa.Unicode(length=3), nullable=False),
    sa.Column('adm_level', sa.Integer(), nullable=True),
    sa.Column('cod_old_version', sa.Unicode(length=10), nullable=True),
    sa.Column('cod_new_version', sa.Unicode(length=10), nullable=True),
    sa.Column('comparison_type', sa.Unicode(length=20), nullable=True),
    sa.Column('cod_old_valid_on', sa.Unicode(length=10), nullable=True),
    sa.Column('cod_new_valid_on', sa.Unicode(length=10), nullable=True),
    sa.Column('cod_old_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('cod_old_location_name', sa.Unicode(length=400), nullable=True),
    sa.Column('cod_new_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('cod_new_location_name', sa.Unicode(length=400), nullable=True),
    sa.Column('relationship_class', sa.Unicode(length=20), nullable=True),
    sa.Column('match_method', sa.Unicode(length=50), nullable=True),
    sa.Column('a_in_b', sa.Float(), nullable=True),
    sa.Column('b_in_a', sa.Float(), nullable=True),
    sa.Column('similarity', sa.Float(), nullable=True),
    sa.ForeignKeyConstraint(['build_id'], ['pcodeppl_cod_change_builds.id'], name='FK_pcodeppl_cod_change_builds', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('IX_pcodeppl_cod_changes_lookup', 'pcodeppl_cod_changes', ['build_id', 'iso3', 'adm_level', 'cod_old_version', 'cod_old_pcode'], unique=False)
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



def downgrade():

    op.drop_index('IX_pcodeppl_run_template_versions_run', table_name='pcodeppl_run_template_versions')
    op.drop_table('pcodeppl_run_template_versions')
    op.drop_index('IX_pcodeppl_cod_changes_lookup', table_name='pcodeppl_cod_changes')
    op.drop_table('pcodeppl_cod_changes')
    op.drop_table('pcodeppl_runs')
    op.drop_index('IX_pcodeppl_onegms_locations_to', table_name='pcodeppl_onegms_locations')
    op.drop_index('IX_pcodeppl_onegms_locations_location', table_name='pcodeppl_onegms_locations')
    op.drop_index('IX_pcodeppl_onegms_locations_key', table_name='pcodeppl_onegms_locations')
    op.drop_index('IX_pcodeppl_onegms_locations_fund', table_name='pcodeppl_onegms_locations')
    op.drop_index('IX_pcodeppl_onegms_locations_from', table_name='pcodeppl_onegms_locations')
    op.drop_table('pcodeppl_onegms_locations')
    op.drop_index('IX_pcodeppl_onegms_location_master_to', table_name='pcodeppl_onegms_location_master')
    op.drop_index('IX_pcodeppl_onegms_location_master_location', table_name='pcodeppl_onegms_location_master')
    op.drop_index('IX_pcodeppl_onegms_location_master_key', table_name='pcodeppl_onegms_location_master')
    op.drop_index('IX_pcodeppl_onegms_location_master_iso3', table_name='pcodeppl_onegms_location_master')
    op.drop_index('IX_pcodeppl_onegms_location_master_fund', table_name='pcodeppl_onegms_location_master')
    op.drop_index('IX_pcodeppl_onegms_location_master_from', table_name='pcodeppl_onegms_location_master')
    op.drop_index('IX_pcodeppl_onegms_location_master_cod_pcode', table_name='pcodeppl_onegms_location_master')
    op.drop_table('pcodeppl_onegms_location_master')
    op.drop_index('IX_pcodeppl_hpc_to', table_name='pcodeppl_hpc')
    op.drop_index('IX_pcodeppl_hpc_pcode', table_name='pcodeppl_hpc')
    op.drop_index('IX_pcodeppl_hpc_key', table_name='pcodeppl_hpc')
    op.drop_index('IX_pcodeppl_hpc_from', table_name='pcodeppl_hpc')
    op.drop_table('pcodeppl_hpc')
    op.drop_index('IX_pcodeppl_country_crosswalk_pf_country_code', table_name='pcodeppl_country_crosswalk')
    op.drop_index('IX_pcodeppl_country_crosswalk_cod_iso3', table_name='pcodeppl_country_crosswalk')
    op.drop_table('pcodeppl_country_crosswalk')
    op.drop_table('pcodeppl_cod_versions')
    op.drop_index('IX_pcodeppl_cod_pcodes_pcode', table_name='pcodeppl_cod_pcodes')
    op.drop_index('IX_pcodeppl_cod_pcodes_lookup', table_name='pcodeppl_cod_pcodes')
    op.drop_table('pcodeppl_cod_pcodes')
    op.drop_index('IX_pcodeppl_cod_pcode_master_srcid', table_name='pcodeppl_cod_pcode_master')
    op.drop_index('IX_pcodeppl_cod_pcode_master_pcode', table_name='pcodeppl_cod_pcode_master')
    op.drop_index('IX_pcodeppl_cod_pcode_master_latest', table_name='pcodeppl_cod_pcode_master')
    op.drop_table('pcodeppl_cod_pcode_master')
    op.drop_table('pcodeppl_cod_change_builds')

