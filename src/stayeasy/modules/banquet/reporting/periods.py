"""Hotel-local reporting date boundaries and shared paged SQL reads."""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, true
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session
from sqlalchemy.sql.selectable import CTE

from stayeasy.core.exceptions import BadRequestError
from stayeasy.core.time import to_hotel_date
from stayeasy.modules.banquet.reporting.schemas import PeriodQuery, ReportingPeriod
from stayeasy.modules.banquet.scheduling import build_schedule
from stayeasy.modules.dashboard.service import hotel_day_bounds_utc


def resolve_period(query: PeriodQuery, timezone: str, now: datetime) -> ReportingPeriod:
    if query.start_at is not None and query.end_at is not None:
        return ReportingPeriod(
            start_at=query.start_at.astimezone(UTC),
            end_at=query.end_at.astimezone(UTC),
            timezone=timezone,
            as_of=now,
        )
    anchor = query.date or to_hotel_date(now, timezone)
    try:
        if query.period == "month":
            start_date = anchor.replace(day=1)
            end_date = (start_date + timedelta(days=32)).replace(day=1)
        elif query.period == "week":
            start_date = anchor - timedelta(days=anchor.weekday())
            end_date = start_date + timedelta(days=7)
        else:
            start_date, end_date = anchor, anchor + timedelta(days=1)
        start, _ = hotel_day_bounds_utc(start_date, timezone)
        _, end = hotel_day_bounds_utc(end_date - timedelta(days=1), timezone)
        build_schedule(start, end)
    except (OverflowError, ValueError) as exc:
        raise BadRequestError("Reporting dates are outside the supported timestamp range.") from exc
    return ReportingPeriod(start_at=start, end_at=end, timezone=timezone, as_of=now)


def paged_rows(
    db: Session,
    candidates: CTE,
    keys: tuple[str, ...],
    *,
    limit: int,
    offset: int,
    descending: bool = False,
) -> tuple[list[RowMapping], int]:
    rows, metadata = page_snapshot(
        db,
        candidates,
        keys,
        limit=limit,
        offset=offset,
        descending=descending,
    )
    return rows, int(metadata["page_total"])


def page_snapshot(
    db: Session,
    candidates: CTE,
    keys: tuple[str, ...],
    *,
    limit: int,
    offset: int,
    descending: bool = False,
    metadata: tuple[Any, ...] = (),
) -> tuple[list[RowMapping], RowMapping]:
    """Read the page, count and optional aggregates from one statement snapshot."""
    order = [candidates.c[key].desc() if descending else candidates.c[key].asc() for key in keys]
    page = select(candidates).order_by(*order).limit(limit).offset(offset).subquery()
    count = select(func.count().label("page_total"), *metadata).select_from(candidates).subquery()
    page_order = [page.c[key].desc() if descending else page.c[key].asc() for key in keys]
    rows = (
        db.execute(
            select(page, count).select_from(count.outerjoin(page, true())).order_by(*page_order)
        )
        .mappings()
        .all()
    )
    return [row for row in rows if row[keys[0]] is not None], rows[0]
