"""Server-side paging for list endpoints: ?page=1&page_size=25&sort=col&dir=asc|desc."""
from __future__ import annotations

from flask import request
from sqlalchemy import func, select

MAX_PAGE_SIZE = 500


def page_args(default_size: int = 25) -> tuple[int, int]:
    page = max(int(request.args.get("page", 1) or 1), 1)
    size = min(max(int(request.args.get("page_size", default_size) or default_size), 1), MAX_PAGE_SIZE)
    return page, size


def paginate(session, stmt, columns: dict, default_sort: str, default_size: int = 25) -> dict:
    """columns: allowed sort keys -> column expressions. stmt: a select() of rows (mappings)."""
    page, size = page_args(default_size)
    sort = request.args.get("sort") or default_sort
    col = columns.get(sort, columns[default_sort])
    col = col.desc() if request.args.get("dir", "asc").lower() == "desc" else col.asc()
    total = session.execute(select(func.count()).select_from(stmt.order_by(None).subquery())).scalar_one()
    rows = session.execute(stmt.order_by(col).offset((page - 1) * size).limit(size)).mappings().all()
    return {"items": [dict(r) for r in rows], "total": total, "page": page, "page_size": size}
