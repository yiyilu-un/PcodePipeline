"""Match HPC P-codes to the OneGMS locations of a run at query time (nothing is stored).

An HPC row matches a location result of run R when
    - its Pcode equals the result's Final suggested P-code (COD) (suggested_pcode),
    - the result's COD change (relationship_class) is one of the chosen classes, and
    - its plan_year is the allocation year of one of the location's OneGMS lines as of run R.
The template does not matter: a fund can use several templates in one year (e.g. Sudan 2026: 2020 and 2026), and then
one HPC row matches a location of each.
The name shown is the result's Final suggested name (COD) (suggested_name). HPC rows are the current ones
(valid_to_run_id IS NULL).
"""
from __future__ import annotations

from sqlalchemy import and_, false, func, or_, select, true
from sqlalchemy.orm import aliased

from ...orm.scd2 import as_of
from ..locations.models import LocationResult, OnegmsLocation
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
    R, O = LocationResult, OnegmsLocation
    return (select(R.suggested_pcode.label("pcode"), O.allocation_year.label("year"),
                   func.min(func.coalesce(R.suggested_name, "")).label("name"))
            .join(O, O.location_id == R.location_id)
            .where(R.run_id == run_id, R.suggested_pcode.is_not(None), in_classes(R.relationship_class, classes),
                   O.allocation_year.is_not(None), as_of(O, run_id))
            .group_by(R.suggested_pcode, O.allocation_year)
            .subquery())


def on_hpc_row(m):
    """Join condition between HpcSeverity and matched_codes()."""
    return and_(m.c.pcode == H.pcode, m.c.year == H.plan_year)


def hpc_rows_for_result(result, run_id: str, classes=DEFAULT_CLASSES, column=None):
    """Current HPC rows matched by one location result; result may be the outer LocationResult entity or a row
    of run run_id.
    column: what to select (default HpcSeverity.id), e.g. func.count()."""
    return (select(H.id if column is None else column).select_from(H)
            .where(hpc_current, H.pcode == result.suggested_pcode, in_classes(result.relationship_class, classes),
                   allocated_in(result.location_id, H.plan_year, run_id))
            .correlate_except(H))
