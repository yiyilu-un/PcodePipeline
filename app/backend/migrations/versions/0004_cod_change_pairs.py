"""change table kept per version pair: pcodeppl_cod_change_pairs replaces pcodeppl_cod_change_builds

A pair (country, admin level, two COD versions, the sha256 of both files, thresholds, topo-tools version) is computed
once and reused by every later run (cod/change_pairs.py). pcodeppl_cod_changes rows belong to a pair instead of a
build folder, and pcodeppl_runs.change_build_id goes. Refused when the change tables hold rows: load them again
afterwards from their folder (they are not converted).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-14 15:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def _refuse_rows(*tables):
    conn = op.get_bind()
    for t in tables:
        n = conn.execute(sa.text(f"SELECT COUNT(*) FROM {t}")).scalar()
        if n:
            raise RuntimeError(f"{t} has {n} rows: empty it first; the change table is loaded again from its folder")


def _changes_table(parent: str, fk_column: str, fk_name: str):
    op.create_table('pcodeppl_cod_changes',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column(fk_column, sa.Integer(), nullable=False),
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
    sa.ForeignKeyConstraint([fk_column], [f'{parent}.id'], name=fk_name, ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )


def upgrade():
    _refuse_rows('pcodeppl_cod_changes', 'pcodeppl_cod_change_builds')
    op.drop_index('IX_pcodeppl_cod_changes_lookup', table_name='pcodeppl_cod_changes')
    op.drop_table('pcodeppl_cod_changes')
    op.drop_table('pcodeppl_cod_change_builds')
    with op.batch_alter_table('pcodeppl_runs') as batch:
        batch.drop_column('change_build_id')

    op.create_table('pcodeppl_cod_change_pairs',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('iso3', sa.Unicode(length=3), nullable=False),
    sa.Column('adm_level', sa.Integer(), nullable=False),
    sa.Column('old_version', sa.Unicode(length=10), nullable=False),
    sa.Column('new_version', sa.Unicode(length=10), nullable=False),
    sa.Column('comparison_type', sa.Unicode(length=20), nullable=True),
    sa.Column('old_sha256', sa.Unicode(length=64), nullable=True),
    sa.Column('new_sha256', sa.Unicode(length=64), nullable=True),
    sa.Column('old_valid_on', sa.Unicode(length=10), nullable=True),
    sa.Column('new_valid_on', sa.Unicode(length=10), nullable=True),
    sa.Column('tau_match', sa.Float(), nullable=False),
    sa.Column('tau_same', sa.Float(), nullable=False),
    sa.Column('topo_tools_version', sa.Unicode(length=20), nullable=False),
    sa.Column('n_rows', sa.Integer(), nullable=False),
    sa.Column('computed_on', sa.Unicode(length=10), nullable=True),
    sa.Column('first_used_run_id', sa.Unicode(length=32), nullable=True),
    sa.Column('last_used_run_id', sa.Unicode(length=32), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('iso3', 'adm_level', 'old_version', 'new_version', 'old_sha256', 'new_sha256', 'tau_match',
                        'tau_same', 'topo_tools_version', name='UQ_pcodeppl_cod_change_pairs_pair')
    )
    op.create_index('IX_pcodeppl_cod_change_pairs_used', 'pcodeppl_cod_change_pairs', ['iso3', 'last_used_run_id'],
                    unique=False)
    _changes_table('pcodeppl_cod_change_pairs', 'pair_id', 'FK_pcodeppl_cod_changes_pair')
    op.create_index('IX_pcodeppl_cod_changes_lookup', 'pcodeppl_cod_changes', ['pair_id', 'cod_old_pcode'], unique=False)
    op.create_index('IX_pcodeppl_cod_changes_country', 'pcodeppl_cod_changes', ['iso3', 'adm_level', 'cod_old_version'],
                    unique=False)


def downgrade():
    _refuse_rows('pcodeppl_cod_changes', 'pcodeppl_cod_change_pairs')
    op.drop_index('IX_pcodeppl_cod_changes_country', table_name='pcodeppl_cod_changes')
    op.drop_index('IX_pcodeppl_cod_changes_lookup', table_name='pcodeppl_cod_changes')
    op.drop_table('pcodeppl_cod_changes')
    op.drop_index('IX_pcodeppl_cod_change_pairs_used', table_name='pcodeppl_cod_change_pairs')
    op.drop_table('pcodeppl_cod_change_pairs')
    with op.batch_alter_table('pcodeppl_runs') as batch:
        batch.add_column(sa.Column('change_build_id', sa.Integer(), nullable=True))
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
    _changes_table('pcodeppl_cod_change_builds', 'build_id', 'FK_pcodeppl_cod_change_builds')
    op.create_index('IX_pcodeppl_cod_changes_lookup', 'pcodeppl_cod_changes',
                    ['build_id', 'iso3', 'adm_level', 'cod_old_version', 'cod_old_pcode'], unique=False)
