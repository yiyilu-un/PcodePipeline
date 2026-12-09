"""country crosswalk: OneGMS pooled funds (all columns) -> COD country (iso3 / name / iso2)

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-09 12:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade():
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
    op.create_index('IX_pcodeppl_country_crosswalk_pf_country_code', 'pcodeppl_country_crosswalk', ['onegms_pf_country_code'], unique=False)
    op.create_index('IX_pcodeppl_country_crosswalk_cod_iso3', 'pcodeppl_country_crosswalk', ['cod_country_iso3'], unique=False)


def downgrade():
    # dropping the table also drops its indexes and constraints, whatever their names in an older 0002
    op.drop_table('pcodeppl_country_crosswalk')
