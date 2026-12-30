"""Aggregated /api/v1 router registering core and Phase 01/02 modules."""

from fastapi import APIRouter, Depends

from stayeasy.api.deps import get_current_actor
from stayeasy.core.schemas import COMMON_ERROR_RESPONSES
from stayeasy.modules.accounts.router import router as accounts_router
from stayeasy.modules.audit.router import router as audit_router
from stayeasy.modules.availability.router import router as availability_router
from stayeasy.modules.banquet.booking_router import router as banquet_booking_router
from stayeasy.modules.banquet.financial_router import router as banquet_financial_router
from stayeasy.modules.banquet.reporting.router import router as banquet_reporting_router
from stayeasy.modules.banquet.router import router as banquet_router
from stayeasy.modules.banquet.scheduling_router import router as scheduling_router
from stayeasy.modules.bookings.router import router as bookings_router
from stayeasy.modules.dashboard.router import router as dashboard_router
from stayeasy.modules.guests.router import router as guests_router
from stayeasy.modules.health.router import router as health_router
from stayeasy.modules.hotel.router import router as hotel_router
from stayeasy.modules.payments.router import router as payments_router
from stayeasy.modules.reports.router import router as reports_router
from stayeasy.modules.stays.router import router as stays_router

# Runs before route-level DbSession so unauthenticated requests return 401
# without checking out a DB connection or failing when DB is unconfigured.
_protected = [Depends(get_current_actor)]

api_v1_router = APIRouter(responses=COMMON_ERROR_RESPONSES)
api_v1_router.include_router(health_router)
api_v1_router.include_router(accounts_router)
api_v1_router.include_router(audit_router, dependencies=_protected)
api_v1_router.include_router(hotel_router, dependencies=_protected)
api_v1_router.include_router(guests_router, dependencies=_protected)
api_v1_router.include_router(bookings_router, dependencies=_protected)
api_v1_router.include_router(stays_router, dependencies=_protected)
api_v1_router.include_router(availability_router, dependencies=_protected)
api_v1_router.include_router(dashboard_router, dependencies=_protected)
api_v1_router.include_router(payments_router, dependencies=_protected)
api_v1_router.include_router(reports_router, dependencies=_protected)
api_v1_router.include_router(banquet_router, dependencies=_protected)
api_v1_router.include_router(scheduling_router, dependencies=_protected)
api_v1_router.include_router(banquet_booking_router, dependencies=_protected)
api_v1_router.include_router(banquet_financial_router, dependencies=_protected)
api_v1_router.include_router(banquet_reporting_router, dependencies=_protected)
