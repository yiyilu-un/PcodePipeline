"""COD P-code master: every version, old and new P-code format

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-10 12:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():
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
    sa.UniqueConstraint('iso3', 'pcode_format', 'version', 'valid_on', 'level', 'pcode',
                        name='UQ_pcodeppl_cod_pcode_master_unit')
    )
    op.create_index('IX_pcodeppl_cod_pcode_master_pcode', 'pcodeppl_cod_pcode_master', ['pcode'], unique=False)
    op.create_index('IX_pcodeppl_cod_pcode_master_srcid', 'pcodeppl_cod_pcode_master', ['srcid'], unique=False)
    op.create_index('IX_pcodeppl_cod_pcode_master_latest', 'pcodeppl_cod_pcode_master', ['iso3', 'is_latest_version'], unique=False)


def downgrade():
    op.drop_table('pcodeppl_cod_pcode_master')
