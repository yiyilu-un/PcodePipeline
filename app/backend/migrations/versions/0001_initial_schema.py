"""initial schema

Revision ID: 0001
Revises: 
Create Date: 2026-12-07 10:24:01.020752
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
    op.create_table('pcodeppl_onegms_locations_distinct',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('key_hash', sa.Unicode(length=64), nullable=False),
    sa.Column('pooled_fund_id', sa.Integer(), nullable=True),
    sa.Column('pooled_fund_name', sa.Unicode(length=200), nullable=True),
    sa.Column('iso3', sa.Unicode(length=3), nullable=True),
    sa.Column('location_mapped_code', sa.Unicode(length=50), nullable=True),
    sa.Column('location_name', sa.Unicode(length=400), nullable=True),
    sa.Column('longitude', sa.Unicode(length=40), nullable=True),
    sa.Column('latitude', sa.Unicode(length=40), nullable=True),
    sa.Column('location_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('admin_level', sa.Integer(), nullable=True),
    sa.Column('parent_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('parent_name', sa.Unicode(length=400), nullable=True),
    sa.Column('first_seen_run_id', sa.Unicode(length=32), nullable=True),
    sa.Column('last_seen_run_id', sa.Unicode(length=32), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('key_hash')
    )
    op.create_index(op.f('ix_pcodeppl_onegms_locations_distinct_iso3'), 'pcodeppl_onegms_locations_distinct', ['iso3'], unique=False)
    op.create_index(op.f('ix_pcodeppl_onegms_locations_distinct_pooled_fund_id'), 'pcodeppl_onegms_locations_distinct', ['pooled_fund_id'], unique=False)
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
    sa.ForeignKeyConstraint(['build_id'], ['pcodeppl_cod_change_builds.id'], name='FK_pcodeppl_cod_change_builds', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('IX_pcodeppl_cod_changes_lookup', 'pcodeppl_cod_changes', ['build_id', 'iso3', 'adm_level', 'old_version', 'old_code'], unique=False)
    op.create_table('pcodeppl_onegms_locations',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('line_key', sa.Unicode(length=64), nullable=False),
    sa.Column('iso3', sa.Unicode(length=3), nullable=True),
    sa.Column('location_id', sa.Integer(), nullable=True),
    sa.Column('onegms_admin_level', sa.Integer(), nullable=True),
    sa.Column('onegms_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('onegms_pcode_upgraded', sa.Unicode(length=100), nullable=True),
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
    sa.ForeignKeyConstraint(['location_id'], ['pcodeppl_onegms_locations_distinct.id'], name='FK_pcodeppl_onegms_locations_location'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('IX_pcodeppl_onegms_locations_from', 'pcodeppl_onegms_locations', ['valid_from_run_id'], unique=False)
    op.create_index('IX_pcodeppl_onegms_locations_fund', 'pcodeppl_onegms_locations', ['pooled_fund_id', 'valid_to_run_id'], unique=False)
    op.create_index('IX_pcodeppl_onegms_locations_key', 'pcodeppl_onegms_locations', ['line_key', 'valid_to_run_id'], unique=False)
    op.create_index('IX_pcodeppl_onegms_locations_location', 'pcodeppl_onegms_locations', ['location_id', 'valid_to_run_id'], unique=False)
    op.create_index('IX_pcodeppl_onegms_locations_to', 'pcodeppl_onegms_locations', ['valid_to_run_id'], unique=False)
    op.create_table('pcodeppl_run_diffs',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('run_id', sa.Unicode(length=32), nullable=False),
    sa.Column('prev_run_id', sa.Unicode(length=32), nullable=False),
    sa.Column('location_id', sa.Integer(), nullable=False),
    sa.Column('change_type', sa.Unicode(length=10), nullable=False),
    sa.Column('categories', sa.Unicode(length=50), nullable=True),
    sa.Column('changed_fields_json', sa.UnicodeText(), nullable=True),
    sa.ForeignKeyConstraint(['location_id'], ['pcodeppl_onegms_locations_distinct.id'], name='FK_pcodeppl_run_diffs_location'),
    sa.ForeignKeyConstraint(['run_id'], ['pcodeppl_runs.id'], name='FK_pcodeppl_run_diffs_run', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_pcodeppl_run_diffs_location_id'), 'pcodeppl_run_diffs', ['location_id'], unique=False)
    op.create_index(op.f('ix_pcodeppl_run_diffs_run_id'), 'pcodeppl_run_diffs', ['run_id'], unique=False)
    op.create_table('pcodeppl_run_location_results',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('run_id', sa.Unicode(length=32), nullable=False),
    sa.Column('location_id', sa.Integer(), nullable=False),
    sa.Column('pcode_upgraded', sa.Unicode(length=100), nullable=True),
    sa.Column('parent_pcode_upgraded', sa.Unicode(length=100), nullable=True),
    sa.Column('source_version', sa.Unicode(length=50), nullable=True),
    sa.Column('latest_version', sa.Unicode(length=20), nullable=True),
    sa.Column('old_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('old_name', sa.Unicode(length=400), nullable=True),
    sa.Column('relationship_class', sa.Unicode(length=100), nullable=True),
    sa.Column('match_method', sa.Unicode(length=100), nullable=True),
    sa.Column('split_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('split_name', sa.Unicode(length=400), nullable=True),
    sa.Column('split_method', sa.Unicode(length=100), nullable=True),
    sa.Column('suggested_pcode', sa.Unicode(length=100), nullable=True),
    sa.Column('suggested_name', sa.Unicode(length=400), nullable=True),
    sa.Column('n_candidates', sa.Integer(), nullable=False),
    sa.Column('needs_review', sa.Boolean(), nullable=False),
    sa.Column('review_reasons', sa.Unicode(length=400), nullable=True),
    sa.Column('review_text', sa.UnicodeText(), nullable=True),
    sa.Column('line_count', sa.Integer(), nullable=False),
    sa.Column('budget_amount', sa.Numeric(precision=18, scale=2), nullable=False),
    sa.Column('result_hash', sa.Unicode(length=64), nullable=False),
    sa.ForeignKeyConstraint(['location_id'], ['pcodeppl_onegms_locations_distinct.id'], name='FK_pcodeppl_run_location_results_location'),
    sa.ForeignKeyConstraint(['run_id'], ['pcodeppl_runs.id'], name='FK_pcodeppl_run_location_results_run', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('run_id', 'location_id', name='UQ_pcodeppl_run_location_results_run_location')
    )
    op.create_index('IX_pcodeppl_run_location_results_location', 'pcodeppl_run_location_results', ['location_id', 'run_id'], unique=False)
    op.create_index('IX_pcodeppl_run_location_results_run_review', 'pcodeppl_run_location_results', ['run_id', 'needs_review'], unique=False)
    op.create_table('pcodeppl_run_steps',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('run_id', sa.Unicode(length=32), nullable=False),
    sa.Column('seq', sa.Integer(), nullable=False),
    sa.Column('step', sa.Unicode(length=200), nullable=False),
    sa.Column('status', sa.Unicode(length=20), nullable=True),
    sa.Column('rows', sa.Integer(), nullable=True),
    sa.Column('seconds', sa.Float(), nullable=True),
    sa.Column('details_json', sa.UnicodeText(), nullable=True),
    sa.ForeignKeyConstraint(['run_id'], ['pcodeppl_runs.id'], name='FK_pcodeppl_run_steps_run', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('run_id', 'seq', name='UQ_pcodeppl_run_steps_run_seq')
    )
    op.create_index(op.f('ix_pcodeppl_run_steps_run_id'), 'pcodeppl_run_steps', ['run_id'], unique=False)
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
    op.create_table('pcodeppl_run_location_candidates',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('result_id', sa.Integer(), nullable=False),
    sa.Column('seq', sa.Integer(), nullable=False),
    sa.Column('new_code', sa.Unicode(length=100), nullable=True),
    sa.Column('new_name', sa.Unicode(length=400), nullable=True),
    sa.Column('relationship_class', sa.Unicode(length=50), nullable=True),
    sa.Column('a_in_b', sa.Float(), nullable=True),
    sa.Column('b_in_a', sa.Float(), nullable=True),
    sa.Column('similarity', sa.Float(), nullable=True),
    sa.ForeignKeyConstraint(['result_id'], ['pcodeppl_run_location_results.id'], name='FK_pcodeppl_run_location_candidates_result', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_pcodeppl_run_location_candidates_result_id'), 'pcodeppl_run_location_candidates', ['result_id'], unique=False)


def downgrade():
    op.drop_index(op.f('ix_pcodeppl_run_location_candidates_result_id'), table_name='pcodeppl_run_location_candidates')
    op.drop_table('pcodeppl_run_location_candidates')
    op.drop_index('IX_pcodeppl_run_template_versions_run', table_name='pcodeppl_run_template_versions')
    op.drop_table('pcodeppl_run_template_versions')
    op.drop_index(op.f('ix_pcodeppl_run_steps_run_id'), table_name='pcodeppl_run_steps')
    op.drop_table('pcodeppl_run_steps')
    op.drop_index('IX_pcodeppl_run_location_results_run_review', table_name='pcodeppl_run_location_results')
    op.drop_index('IX_pcodeppl_run_location_results_location', table_name='pcodeppl_run_location_results')
    op.drop_table('pcodeppl_run_location_results')
    op.drop_index(op.f('ix_pcodeppl_run_diffs_run_id'), table_name='pcodeppl_run_diffs')
    op.drop_index(op.f('ix_pcodeppl_run_diffs_location_id'), table_name='pcodeppl_run_diffs')
    op.drop_table('pcodeppl_run_diffs')
    op.drop_index('IX_pcodeppl_onegms_locations_to', table_name='pcodeppl_onegms_locations')
    op.drop_index('IX_pcodeppl_onegms_locations_location', table_name='pcodeppl_onegms_locations')
    op.drop_index('IX_pcodeppl_onegms_locations_key', table_name='pcodeppl_onegms_locations')
    op.drop_index('IX_pcodeppl_onegms_locations_fund', table_name='pcodeppl_onegms_locations')
    op.drop_index('IX_pcodeppl_onegms_locations_from', table_name='pcodeppl_onegms_locations')
    op.drop_table('pcodeppl_onegms_locations')
    op.drop_index('IX_pcodeppl_cod_changes_lookup', table_name='pcodeppl_cod_changes')
    op.drop_table('pcodeppl_cod_changes')
    op.drop_table('pcodeppl_runs')
    op.drop_index(op.f('ix_pcodeppl_onegms_locations_distinct_pooled_fund_id'), table_name='pcodeppl_onegms_locations_distinct')
    op.drop_index(op.f('ix_pcodeppl_onegms_locations_distinct_iso3'), table_name='pcodeppl_onegms_locations_distinct')
    op.drop_table('pcodeppl_onegms_locations_distinct')
    op.drop_index('IX_pcodeppl_hpc_severities_to', table_name='pcodeppl_hpc_severities')
    op.drop_index('IX_pcodeppl_hpc_severities_pcode', table_name='pcodeppl_hpc_severities')
    op.drop_index('IX_pcodeppl_hpc_severities_key', table_name='pcodeppl_hpc_severities')
    op.drop_index('IX_pcodeppl_hpc_severities_from', table_name='pcodeppl_hpc_severities')
    op.drop_table('pcodeppl_hpc_severities')
    op.drop_table('pcodeppl_cod_versions')
    op.drop_index('IX_pcodeppl_cod_pcodes_pcode', table_name='pcodeppl_cod_pcodes')
    op.drop_index('IX_pcodeppl_cod_pcodes_lookup', table_name='pcodeppl_cod_pcodes')
    op.drop_table('pcodeppl_cod_pcodes')
    op.drop_table('pcodeppl_cod_change_builds')
