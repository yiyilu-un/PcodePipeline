"""Match HPC P-codes to the OneGMS locations of a run. The pages and the API match at query time; refresh_hpc_match stores
the match with the default classes in pcodeppl_hpc, for systems that read the table.

An HPC row matches a location of run R (pcodeppl_onegms_location_master as of R) when
    - its Pcode equals the location's Final suggested P-code (COD) (cod_new_pcode),
    - the location's COD change (relationship_class) is one of the chosen classes, and
    - its plan_year is the allocation year of one of the location's OneGMS lines as of run R.
The template does not matter: a fund can use several templates in one year (e.g. Sudan 2026: 2020 and 2026), and then
one HPC row matches a location of each.
The name shown is the location's Final suggested name (COD) (cod_new_location_name). HPC rows are the current ones
(valid_to_run_id IS NULL).
"""
from __future__ import annotations

from sqlalchemy import and_, false, func, or_, select, true, update
from sqlalchemy.orm import aliased

from ...extensions import db
from ...orm.scd2 import as_of
from ..locations.models import LocationMaster, OnegmsLocation
from .models import HpcSeverity

H = HpcSeverity
hpc_current = H.valid_to_run_id.is_(None)
DEFAULT_CLASSES = ("merge", "modified", "unchanged", "same_as_latest")


def parse_classes(value: str | None) -> list[str]:
    """?classes=a,b -> [a, b]; missing -> the defaults; "none" -> nothing selected."""
    if value is None:
        return list(DEFAULT_CLASSES)
    return [c.strip() for c in value.split(",") if c.strip() and c.strip() != "none"]


def class_of(relationship_class: str | None) -> str | None:
    """'split|split' -> 'split' (a result with several candidates repeats its class per candidate)."""
    return (relationship_class or "").split("|")[0] or None


def in_classes(column, classes):
    """relationship_class is one of classes (also 'c|c|...'). column may also be a plain value."""
    if column is None or isinstance(column, str):
        return true() if class_of(column) in classes else false()
    if not classes:
        return false()
    return or_(*[or_(column == c, column.startswith(f"{c}|", autoescape=True)) for c in classes])


def allocated_in(location_id, year, run_id: str):
    """The location has a OneGMS line with this allocation year as of run run_id; location_id and year may be
    columns."""
    O = aliased(OnegmsLocation)
    return select(O.id).where(O.location_id == location_id, O.allocation_year == year, as_of(O, run_id)).exists()


def matched_codes(run_id: str, classes):
    """Subquery, one row per (pcode, year) that run run_id matches, with the Final suggested name (name). Join it to
    HPC with on_hpc_row. Computed once for all HPC rows: a subquery per HPC row makes SQL Server run for minutes."""
    R, O = LocationMaster, OnegmsLocation
    return (select(R.cod_new_pcode.label("pcode"), O.allocation_year.label("year"),
                   func.min(func.coalesce(R.cod_new_location_name, "")).label("name"))
            .join(O, O.location_id == R.location_id)
            .where(as_of(R, run_id), R.cod_new_pcode.is_not(None), in_classes(R.relationship_class, classes),
                   O.allocation_year.is_not(None), as_of(O, run_id))
            .group_by(R.cod_new_pcode, O.allocation_year)
            .subquery())


def on_hpc_row(m):
    """Join condition between HpcSeverity and matched_codes()."""
    return and_(m.c.pcode == H.hpc_pcode, m.c.year == H.plan_year)


def hpc_rows_for_result(result, run_id: str, classes=DEFAULT_CLASSES, column=None):
    """Current HPC rows matched by one location; result may be the outer LocationMaster entity or a row
    of run run_id.
    column: what to select (default HpcSeverity.id), e.g. func.count()."""
    return (select(H.id if column is None else column).select_from(H)
            .where(hpc_current, H.hpc_pcode == result.cod_new_pcode, in_classes(result.relationship_class, classes),
                   allocated_in(result.location_id, H.plan_year, run_id))
            .correlate_except(H))


def refresh_hpc_match(run_id: str) -> dict:
    """Write the OneGMS locations of run run_id (default classes) to the onegms_* columns of the current HPC rows.
    The caller commits."""
    R, O = LocationMaster, OnegmsLocation
    used = (select(O.location_id, O.allocation_year).distinct()
            .where(O.location_id.is_not(None), O.allocation_year.is_not(None), as_of(O, run_id)).subquery())
    found: dict[tuple, dict] = {}   # (P-code, year) -> its distinct (code, name) pairs, in order
    for pcode, year, code, name in db.session.execute(
            select(R.cod_new_pcode, used.c.allocation_year,
                   func.coalesce(R.onegms_normalized_pcode, R.onegms_pcode, ""), func.coalesce(R.onegms_location_name, ""))
            .select_from(R).join(used, used.c.location_id == R.location_id)
            .where(as_of(R, run_id), R.cod_new_pcode.is_not(None),
                   in_classes(R.relationship_class, DEFAULT_CLASSES))
            .order_by(R.location_mapped_code, R.location_id)):
        # keyed case-insensitively, as SQL Server compares P-codes
        found.setdefault((pcode.upper(), year), {})[(code, name)] = None

    changes, matched = [], 0
    for id_, pcode, year, *old in db.session.execute(
            select(H.id, H.hpc_pcode, H.plan_year, H.onegms_normalized_pcode, H.onegms_location_name,
                   H.onegms_allocation_year).where(hpc_current)).all():
        pairs = found.get(((pcode or "").upper(), year))
        new = ["#".join(c for c, _ in pairs), "#".join(n for _, n in pairs), year] if pairs else [None, None, None]
        matched += bool(pairs)
        if new != old:
            changes.append({"id": id_, "onegms_normalized_pcode": new[0], "onegms_location_name": new[1],
                            "onegms_allocation_year": new[2]})
    for i in range(0, len(changes), 1000):
        db.session.execute(update(H), changes[i:i + 1000])
    return {"hpc_matched": matched, "hpc_match_updated": len(changes)}
