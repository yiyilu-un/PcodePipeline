"""pcodeppl_cod_pcode_master: versioned over syncs (SCD2) and a marker of the HDX file

The rows already in the table become the baseline: valid_from_run_id is the sync that loaded them (taken from
created_at), their row_hash and row_key are computed here. A new column holds the HDX file's marker; it is empty for
the baseline, so the next sync downloads each country once more and finds nothing changed.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-11 19:00:00
"""
import hashlib

from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None

T = 'pcodeppl_cod_pcode_master'


def _baseline(conn) -> None:
    first = conn.execute(sa.text(f"SELECT MIN(created_at) FROM {T}")).scalar()
    if first is None:
        return
    if isinstance(first, str):
        first = sa.DateTime().python_type.fromisoformat(first)
    sync_id = first.strftime("%Y%m%d_%H%M%S") + "_sync"
    if conn.dialect.name == "mssql":
        # pcode_master.unit_hash / unit_key, in SQL (UTF-16 is what HASHBYTES sees in an nvarchar)
        conn.execute(sa.text(f"""
            UPDATE {T} SET
              row_key = LEFT(CONCAT(iso3, '|', pcode_format, '|', version, '|', COALESCE(valid_on, ''), '|', level,
                                    '|', pcode), 200),
              row_hash = LOWER(CONVERT(varchar(64), HASHBYTES('SHA2_256', CONCAT(COALESCE(name, N''), NCHAR(31),
                                       COALESCE(parent_pcode, N''), NCHAR(31), COALESCE(srcid, N''))), 2)),
              change_type = 'added', valid_from_run_id = :sync"""), {"sync": sync_id})
        return
    rows = conn.execute(sa.text(
        f"SELECT id, iso3, pcode_format, version, valid_on, level, pcode, name, parent_pcode, srcid FROM {T}")).all()
    update = sa.text(f"UPDATE {T} SET row_key = :k, row_hash = :h, change_type = 'added', valid_from_run_id = :s "
                     "WHERE id = :i")
    for i in range(0, len(rows), 1000):
        conn.execute(update, [{
            "i": r.id, "s": sync_id,
            "k": "|".join((r.iso3, r.pcode_format, r.version, r.valid_on or "", str(r.level), r.pcode))[:200],
            "h": hashlib.sha256("\x1f".join(v or "" for v in (r.name, r.parent_pcode, r.srcid)).encode("utf-16-le")
                                ).hexdigest()} for r in rows[i:i + 1000]])


def upgrade():
    op.add_column(T, sa.Column('source_modified', sa.Unicode(length=80), nullable=True))
    op.add_column(T, sa.Column('row_key', sa.Unicode(length=200), nullable=True))
    op.add_column(T, sa.Column('row_hash', sa.Unicode(length=64), nullable=True))
    op.add_column(T, sa.Column('change_type', sa.Unicode(length=10), nullable=True))
    op.add_column(T, sa.Column('valid_from_run_id', sa.Unicode(length=32), nullable=True))
    op.add_column(T, sa.Column('valid_to_run_id', sa.Unicode(length=32), nullable=True))
    _baseline(op.get_bind())

    op.drop_index('IX_pcodeppl_cod_pcode_master_latest', table_name=T)
    with op.batch_alter_table(T) as batch:
        batch.drop_constraint('UQ_pcodeppl_cod_pcode_master_unit', type_='unique')
        batch.alter_column('row_key', existing_type=sa.Unicode(length=200), nullable=False)
        batch.alter_column('row_hash', existing_type=sa.Unicode(length=64), nullable=False)
        batch.alter_column('change_type', existing_type=sa.Unicode(length=10), nullable=False)
        batch.alter_column('valid_from_run_id', existing_type=sa.Unicode(length=32), nullable=False)
        batch.create_unique_constraint('UQ_pcodeppl_cod_pcode_master_version', ['row_key', 'valid_from_run_id'])
    op.create_index('IX_pcodeppl_cod_pcode_master_key', T, ['row_key', 'valid_to_run_id'], unique=False)
    op.create_index('IX_pcodeppl_cod_pcode_master_country', T, ['iso3', 'valid_to_run_id'], unique=False)
    op.create_index('IX_pcodeppl_cod_pcode_master_latest', T, ['iso3', 'is_latest_version', 'valid_to_run_id'],
                    unique=False)


def downgrade():
    op.execute(sa.text(f"DELETE FROM {T} WHERE valid_to_run_id IS NOT NULL"))   # the closed versions
    op.drop_index('IX_pcodeppl_cod_pcode_master_latest', table_name=T)
    op.drop_index('IX_pcodeppl_cod_pcode_master_country', table_name=T)
    op.drop_index('IX_pcodeppl_cod_pcode_master_key', table_name=T)
    with op.batch_alter_table(T) as batch:
        batch.drop_constraint('UQ_pcodeppl_cod_pcode_master_version', type_='unique')
        batch.create_unique_constraint('UQ_pcodeppl_cod_pcode_master_unit',
                                       ['iso3', 'pcode_format', 'version', 'valid_on', 'level', 'pcode'])
        for column in ('valid_to_run_id', 'valid_from_run_id', 'change_type', 'row_hash', 'row_key', 'source_modified'):
            batch.drop_column(column)
    op.create_index('IX_pcodeppl_cod_pcode_master_latest', T, ['iso3', 'is_latest_version'], unique=False)
