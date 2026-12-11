"""OneGMS distinct locations: allocation_year (AllocationYear of the location's lines, |-joined)

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-10 18:00:00
"""
from alembic import op
import pandas as pd
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('pcodeppl_onegms_locations_distinct', sa.Column('allocation_year', sa.Unicode(length=200), nullable=True))
    # fill from the stored OneGMS lines (every level of each line), as of the newest run that saw each location
    from cod_app.modules.runs.ingest import line_keys, location_years

    conn = op.get_bind()
    cols = {"pooled_fund_id": "PooledFundId", "location_mapped_code": "LocationMappedCode",
            "allocation_year": "AllocationYear", "onegms_admin_level": "OneGMS_AdminLevel",
            "onegms_location_name": "OneGMS_locationName", "onegms_pcode": "OneGMS_PCode"}
    for i in range(1, 7):
        for f in ("name", "longitude", "latitude", "pcode"):
            cols[f"location{i}_{f}"] = f"Location{i}{f.capitalize() if f != 'pcode' else 'PCode'}"
    stmt = sa.text("UPDATE pcodeppl_onegms_locations_distinct SET allocation_year = :y WHERE id = :i")
    runs = conn.execute(sa.text("SELECT DISTINCT last_seen_run_id FROM pcodeppl_onegms_locations_distinct "
                                "WHERE last_seen_run_id IS NOT NULL")).scalars().all()
    for run_id in runs:
        lines = pd.DataFrame(conn.execute(sa.text(
            f"SELECT {', '.join(cols)} FROM pcodeppl_onegms_locations WHERE valid_from_run_id <= :r "
            "AND (valid_to_run_id IS NULL OR valid_to_run_id > :r)"), {"r": run_id}).all(), columns=list(cols))
        if lines.empty:
            continue
        levels = lines.astype(object).where(lines.notna(), "").astype(str).rename(columns=cols)
        levels = levels.apply(lambda c: c.str.replace(r"\.0$", "", regex=True) if c.name in (
            "PooledFundId", "AllocationYear", "OneGMS_AdminLevel") else c)
        years = dict(location_years(levels, line_keys(levels)).itertuples(index=False, name=None))
        ids = conn.execute(sa.text("SELECT id, key_hash FROM pcodeppl_onegms_locations_distinct "
                                   "WHERE last_seen_run_id = :r"), {"r": run_id}).all()
        rows = [{"i": i, "y": years[h][:200]} for i, h in ids if years.get(h)]
        for k in range(0, len(rows), 1000):
            conn.execute(stmt, rows[k:k + 1000])


def downgrade():
    op.drop_column('pcodeppl_onegms_locations_distinct', 'allocation_year')
