"""Match HPC P-codes to the OneGMS locations of a run at query time (nothing is stored).

An HPC row matches a location result of run R when its Pcode equals the result's Final suggested OneGMS P-code
(suggested_pcode) and the result's COD change (relationship_class) is one of the chosen classes. The name shown is
the result's Final suggested OneGMS name (suggested_name). HPC rows are the current ones (valid_to_run_id IS NULL).
"""
from __future__ import annotations

from sqlalchemy import false, func, or_, select
from sqlalchemy.orm import aliased

from ..locations.models import LocationResult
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
    """relationship_class is one of classes (also 'c|c|...')."""
    if not classes:
        return false()
    return or_(*[or_(column == c, column.startswith(f"{c}|", autoescape=True)) for c in classes])


def results_for_code(run_id: str, code, classes):
    """Location results of run run_id whose Final suggested OneGMS P-code equals code (e.g. HpcSeverity.pcode)."""
    R = aliased(LocationResult)
    return select(R.id).where(R.run_id == run_id, R.suggested_pcode == code, in_classes(R.relationship_class, classes))


def suggested_name_for_code(run_id: str, code, classes):
    """Final suggested OneGMS name for code (scalar subquery)."""
    R = aliased(LocationResult)
    return (select(func.min(func.coalesce(R.suggested_name, "")))
            .where(R.run_id == run_id, R.suggested_pcode == code, in_classes(R.relationship_class, classes))
            .scalar_subquery())


def hpc_rows_for_result(suggested_pcode, relationship_class, classes=DEFAULT_CLASSES, column=None):
    """Current HPC rows matched by one location result; the arguments may be outer columns.
    column: what to select (default HpcSeverity.id), e.g. func.count()."""
    return (select(H.id if column is None else column).select_from(H)
            .where(hpc_current, H.pcode == suggested_pcode, in_classes(relationship_class, classes))
            .correlate_except(H))
