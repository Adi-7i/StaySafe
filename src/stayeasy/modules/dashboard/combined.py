"""Combined dashboard with independent operational and financial authorization."""

from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy.orm import Session

from stayeasy.core.config import Settings
from stayeasy.core.money import ZERO_MONEY
from stayeasy.core.time import to_hotel_date, utc_now
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.banquet.reporting import finance, operations
from stayeasy.modules.banquet.reporting.periods import resolve_period
from stayeasy.modules.banquet.reporting.schemas import BanquetOverview, PeriodQuery, ReportingPeriod
from stayeasy.modules.dashboard.schemas import DashboardOverviewResponse
from stayeasy.modules.dashboard.service import get_dashboard_overview
from stayeasy.modules.hotel.service import get_hotel
from stayeasy.modules.payments.reporting import room_balance_rows, room_collection_rows


class CurrencyOverview(BaseModel):
    currency_code: str
    room_net_collections: Decimal | None
    banquet_net_collections: Decimal | None
    combined_net_collections: Decimal | None
    room_known_outstanding: Decimal | None
    banquet_known_outstanding: Decimal | None
    combined_known_outstanding: Decimal | None
    room_customer_credits: Decimal | None
    banquet_customer_credits: Decimal | None
    room_unknown_balances: int | None
    banquet_unknown_balances: int | None


class CombinedOverview(BaseModel):
    period: ReportingPeriod
    rooms: DashboardOverviewResponse | None
    banquet: BanquetOverview | None
    financial_by_currency: list[CurrencyOverview]


def combined_overview(
    db: Session,
    actor: AuthenticatedActor,
    settings: Settings,
    query: PeriodQuery,
) -> CombinedOverview:
    hotel = get_hotel(db)
    now = utc_now()
    period = resolve_period(query, hotel.timezone, now)
    room_allowed = actor.has_permission(Permission.DASHBOARD_READ)
    banquet_allowed = actor.has_permission(Permission.BANQUET_DASHBOARD_READ)
    room_financial = room_allowed and actor.has_permission(Permission.DASHBOARD_FINANCIAL_READ)
    banquet_financial = banquet_allowed and actor.has_permission(
        Permission.BANQUET_DASHBOARD_FINANCIAL_READ
    )
    room = (
        get_dashboard_overview(
            db,
            settings=settings,
            actor=actor,
            target_date=to_hotel_date(period.start_at, hotel.timezone),
            include_financial=False,
        )
        if room_allowed
        else None
    )
    banquet = operations.overview(db, hotel, period) if banquet_allowed else None
    room_cash = (
        room_collection_rows(db, hotel.id, period.start_at, period.end_at) if room_financial else {}
    )
    room_due = room_balance_rows(db, hotel.id) if room_financial else {}
    banquet_cash = (
        {
            row.currency_code: row.net_recorded_collections
            for row in finance.collection_totals(db, hotel, period)
        }
        if banquet_financial
        else {}
    )
    banquet_due = (
        {
            row.currency_code: (row.known_outstanding, row.customer_credits, row.unknown_bookings)
            for row in finance.property_balance_totals(
                db,
                finance.current_balances(finance.property_bookings(hotel.id), hotel.currency_code),
            )
        }
        if banquet_financial
        else {}
    )
    currencies = room_cash.keys() | room_due.keys() | banquet_cash.keys() | banquet_due.keys()
    if room_financial or banquet_financial:
        currencies.add(hotel.currency_code)
    monetary = []
    for currency in sorted(currencies):
        room_amount = room_cash.get(currency, ZERO_MONEY)
        banquet_amount = banquet_cash.get(currency, ZERO_MONEY)
        room_outstanding, room_credits, room_unknown = room_due.get(
            currency, (ZERO_MONEY, ZERO_MONEY, 0)
        )
        banquet_outstanding, banquet_credits, banquet_unknown = banquet_due.get(
            currency,
            (ZERO_MONEY, ZERO_MONEY, 0),
        )
        monetary.append(
            CurrencyOverview(
                currency_code=currency,
                room_net_collections=room_amount if room_financial else None,
                banquet_net_collections=banquet_amount if banquet_financial else None,
                combined_net_collections=room_amount + banquet_amount
                if room_financial and banquet_financial
                else None,
                room_known_outstanding=room_outstanding if room_financial else None,
                banquet_known_outstanding=banquet_outstanding if banquet_financial else None,
                combined_known_outstanding=(
                    room_outstanding + banquet_outstanding
                    if room_financial and banquet_financial
                    else None
                ),
                room_customer_credits=room_credits if room_financial else None,
                banquet_customer_credits=banquet_credits if banquet_financial else None,
                room_unknown_balances=room_unknown if room_financial else None,
                banquet_unknown_balances=banquet_unknown if banquet_financial else None,
            )
        )
    return CombinedOverview(
        period=period, rooms=room, banquet=banquet, financial_by_currency=monetary
    )
