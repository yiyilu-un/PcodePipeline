"""drop pcodeppl_cod_pcodes: the P-codes of every version are in pcodeppl_cod_pcode_master

The pipeline reads the old versions from pcodeppl_cod_pcode_master and the COD pages show that table. Refused when
pcodeppl_cod_pcodes still has rows, so nothing is lost by accident.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-14 12:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():
    n = op.get_bind().execute(sa.text("SELECT COUNT(*) FROM pcodeppl_cod_pcodes")).scalar()
    if n:
        raise RuntimeError(f"pcodeppl_cod_pcodes still has {n} rows; empty it first if it is no longer needed")
    op.drop_index('IX_pcodeppl_cod_pcodes_pcode', table_name='pcodeppl_cod_pcodes')
    op.drop_index('IX_pcodeppl_cod_pcodes_lookup', table_name='pcodeppl_cod_pcodes')
    op.drop_table('pcodeppl_cod_pcodes')


def downgrade():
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
