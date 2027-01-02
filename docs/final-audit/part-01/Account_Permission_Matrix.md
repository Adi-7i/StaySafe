# Account permission matrix

The default roles and explicit permission requirements come from the registered FastAPI route graph. The denial columns record fresh in-process checks. There were 112 missing-session and 57 default-role denial results. Per-user overrides and expired, revoked or disabled sessions are evaluated by PostgreSQL-backed application logic. See the [authentication audit](Authentication_Security_Audit.md) for evidence on those paths.

| Method | Endpoint | Requirement | Default permitted roles | Default roles tested for denial | No session |
| --- | --- | --- | --- | --- | --- |
| GET | /api/v1/audit-logs | Bearer / all permissions (audit.read) | manager, admin | receptionist | 401 |
| POST | /api/v1/auth/change-password | Bearer | receptionist, manager, admin | — | 401 |
| POST | /api/v1/auth/logout | Bearer | receptionist, manager, admin | — | 401 |
| GET | /api/v1/auth/me | Bearer | receptionist, manager, admin | — | 401 |
| GET | /api/v1/availability | Bearer / all permissions (rooms.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/availability/rooms | Bearer / all permissions (rooms.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/availability/summary | Bearer / all permissions (rooms.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/bookings | Bearer / all permissions (bookings.read) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/bookings | Bearer / all permissions (bookings.create) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/bookings/{booking_id} | Bearer / all permissions (bookings.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/bookings/{booking_id}/balance | Bearer / all permissions (payments.read) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/bookings/{booking_id}/cancel | Bearer / all permissions (bookings.cancel) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/bookings/{booking_id}/change-room | Bearer / all permissions (stays.room_change) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/bookings/{booking_id}/check-in | Bearer / all permissions (stays.check_in) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/bookings/{booking_id}/check-out | Bearer / all permissions (stays.check_out) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/bookings/{booking_id}/confirm | Bearer / all permissions (bookings.manage) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/bookings/{booking_id}/extend | Bearer / all permissions (stays.extend) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/dashboard/combined | Bearer / all permissions (dashboard.combined.read) | admin | receptionist, manager | 401 |
| GET | /api/v1/dashboard/availability | Bearer / all permissions (dashboard.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/dashboard/floors | Bearer / all permissions (dashboard.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/dashboard/occupancy | Bearer / all permissions (dashboard.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/dashboard/overview | Bearer / all permissions (dashboard.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/dashboard/summary | Bearer / all permissions (dashboard.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/floors | Bearer / all permissions (rooms.read) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/floors | Bearer / all permissions (rooms.manage) | manager, admin | receptionist | 401 |
| GET | /api/v1/floors/{floor_id} | Bearer / all permissions (rooms.read) | receptionist, manager, admin | — | 401 |
| PATCH | /api/v1/floors/{floor_id} | Bearer / all permissions (rooms.manage) | manager, admin | receptionist | 401 |
| GET | /api/v1/guests | Bearer / all permissions (guests.read) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/guests | Bearer / all permissions (guests.create) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/guests/search | Bearer / all permissions (guests.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/guests/{guest_id} | Bearer / all permissions (guests.read) | receptionist, manager, admin | — | 401 |
| PATCH | /api/v1/guests/{guest_id} | Bearer / all permissions (guests.update) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/guests/{guest_id}/archive | Bearer / all permissions (guests.archive) | manager, admin | receptionist | 401 |
| GET | /api/v1/guests/{guest_id}/bookings | Bearer / all permissions (bookings.read, guests.history.read) | manager, admin | receptionist | 401 |
| GET | /api/v1/guests/{guest_id}/identification | Bearer / all permissions (guests.identity.read) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/guests/{guest_id}/identification | Bearer / all permissions (guests.identity.manage) | receptionist, manager, admin | — | 401 |
| PATCH | /api/v1/guests/{guest_id}/identification/{reference_id} | Bearer / all permissions (guests.identity.manage) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/guests/{guest_id}/reactivate | Bearer / all permissions (guests.reactivate) | manager, admin | receptionist | 401 |
| GET | /api/v1/hotel | Bearer / all permissions (rooms.read) | receptionist, manager, admin | — | 401 |
| PUT | /api/v1/hotel | Bearer / all permissions (hotel.manage) | admin | receptionist, manager | 401 |
| GET | /api/v1/operations/arrivals | Bearer / all permissions (stays.occupancy.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/operations/departures | Bearer / all permissions (stays.occupancy.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/operations/in-house | Bearer / all permissions (stays.occupancy.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/operations/occupancy | Bearer / all permissions (stays.occupancy.read) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/payments | Bearer / all permissions (payments.record) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/payments/{payment_id} | Bearer / all permissions (payments.read) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/payments/{payment_id}/refund | Bearer / all permissions (payments.refund) | manager, admin | receptionist | 401 |
| POST | /api/v1/payments/{payment_id}/reverse | Bearer / all permissions (payments.reverse) | manager, admin | receptionist | 401 |
| GET | /api/v1/permissions | Bearer / any role (admin) / all permissions (roles.read) | admin | receptionist, manager | 401 |
| GET | /api/v1/property | Bearer / all permissions (rooms.read) | receptionist, manager, admin | — | 401 |
| PATCH | /api/v1/property | Bearer / all permissions (hotel.manage) | admin | receptionist, manager | 401 |
| GET | /api/v1/reports/check-ins | Bearer / all permissions (reports.arrivals.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/reports/check-outs | Bearer / all permissions (reports.departures.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/reports/collections | Bearer / all permissions (reports.collections.read) | manager, admin | receptionist | 401 |
| GET | /api/v1/reports/daily | Bearer / all permissions (reports.read, reports.collections.read) | manager, admin | receptionist | 401 |
| GET | /api/v1/reports/occupancy | Bearer / all permissions (reports.occupancy.read) | manager, admin | receptionist | 401 |
| GET | /api/v1/reports/outstanding-balances | Bearer / all permissions (reports.outstanding.read) | manager, admin | receptionist | 401 |
| GET | /api/v1/reports/pending-balances | Bearer / all permissions (reports.read, reports.outstanding.read) | manager, admin | receptionist | 401 |
| GET | /api/v1/reports/reservations | Bearer / all permissions (reports.reservations.read) | manager, admin | receptionist | 401 |
| GET | /api/v1/reservations | Bearer / all permissions (bookings.read) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/reservations | Bearer / all permissions (bookings.create) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/reservations/{booking_id} | Bearer / all permissions (bookings.read) | receptionist, manager, admin | — | 401 |
| PATCH | /api/v1/reservations/{booking_id} | Bearer / all permissions (bookings.manage) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/reservations/{booking_id}/adjustments | Bearer / all permissions (payments.adjust) | manager, admin | receptionist | 401 |
| GET | /api/v1/reservations/{booking_id}/balance | Bearer / all permissions (payments.read) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/reservations/{booking_id}/cancel | Bearer / all permissions (bookings.cancel) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/reservations/{booking_id}/check-in | Bearer / all permissions (stays.check_in) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/reservations/{booking_id}/confirm | Bearer / all permissions (bookings.manage) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/reservations/{booking_id}/discounts | Bearer / all permissions (payments.discount.apply) | manager, admin | receptionist | 401 |
| GET | /api/v1/reservations/{booking_id}/financial-history | Bearer / all permissions (payments.history.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/reservations/{booking_id}/history | Bearer / all permissions (bookings.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/reservations/{booking_id}/payments | Bearer / all permissions (payments.read) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/reservations/{booking_id}/payments | Bearer / all permissions (payments.record) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/reservations/{booking_id}/reconcile | Bearer / all permissions (payments.reconcile) | manager, admin | receptionist | 401 |
| GET | /api/v1/roles | Bearer / any role (admin) / all permissions (roles.read) | admin | receptionist, manager | 401 |
| PUT | /api/v1/roles/{role_code}/permissions | Bearer / any role (admin) / all permissions (roles.manage) | admin | receptionist, manager | 401 |
| GET | /api/v1/room-types | Bearer / all permissions (rooms.read) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/room-types | Bearer / all permissions (rooms.manage) | manager, admin | receptionist | 401 |
| GET | /api/v1/room-types/{room_type_id} | Bearer / all permissions (rooms.read) | receptionist, manager, admin | — | 401 |
| PATCH | /api/v1/room-types/{room_type_id} | Bearer / all permissions (rooms.manage) | manager, admin | receptionist | 401 |
| GET | /api/v1/rooms | Bearer / all permissions (rooms.read) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/rooms | Bearer / all permissions (rooms.manage) | manager, admin | receptionist | 401 |
| GET | /api/v1/rooms/overview/by-floor | Bearer / all permissions (rooms.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/rooms/{room_id} | Bearer / all permissions (rooms.read) | receptionist, manager, admin | — | 401 |
| PATCH | /api/v1/rooms/{room_id} | Bearer / all permissions (rooms.manage) | manager, admin | receptionist | 401 |
| POST | /api/v1/rooms/{room_id}/activate | Bearer / all permissions (rooms.manage) | manager, admin | receptionist | 401 |
| POST | /api/v1/rooms/{room_id}/deactivate | Bearer / all permissions (rooms.manage) | manager, admin | receptionist | 401 |
| GET | /api/v1/rooms/{room_id}/history | Bearer / all permissions (rooms.history_read) | manager, admin | receptionist | 401 |
| PATCH | /api/v1/rooms/{room_id}/operational-condition | Bearer / all permissions (rooms.state_update) | receptionist, manager, admin | — | 401 |
| PATCH | /api/v1/rooms/{room_id}/state | Bearer / all permissions (rooms.state_update) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/search | Bearer | receptionist, manager, admin | — | 401 |
| POST | /api/v1/search/reservations | Bearer / all permissions (search.reservations) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/staff | Bearer / any role (admin) / all permissions (staff.read) | admin | receptionist, manager | 401 |
| POST | /api/v1/staff | Bearer / any role (admin) / all permissions (staff.create) | admin | receptionist, manager | 401 |
| GET | /api/v1/staff/{staff_id} | Bearer / any role (admin) / all permissions (staff.read) | admin | receptionist, manager | 401 |
| PATCH | /api/v1/staff/{staff_id} | Bearer / any role (admin) / all permissions (staff.update) | admin | receptionist, manager | 401 |
| POST | /api/v1/staff/{staff_id}/activate | Bearer / any role (admin) / all permissions (staff.activate) | admin | receptionist, manager | 401 |
| POST | /api/v1/staff/{staff_id}/deactivate | Bearer / any role (admin) / all permissions (staff.deactivate) | admin | receptionist, manager | 401 |
| PUT | /api/v1/staff/{staff_id}/permissions | Bearer / any role (admin) / all permissions (roles.manage) | admin | receptionist, manager | 401 |
| POST | /api/v1/staff/{staff_id}/reset-password | Bearer / any role (admin) / all permissions (staff.reset_password) | admin | receptionist, manager | 401 |
| POST | /api/v1/staff/{staff_id}/revoke-sessions | Bearer / any role (admin) / all permissions (staff.revoke_sessions) | admin | receptionist, manager | 401 |
| PUT | /api/v1/staff/{staff_id}/roles | Bearer / any role (admin) / all permissions (roles.manage) | admin | receptionist, manager | 401 |
| GET | /api/v1/stays | Bearer / all permissions (stays.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/stays/arrivals | Bearer / all permissions (bookings.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/stays/departures | Bearer / all permissions (bookings.read) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/stays/walk-in | Bearer / all permissions (stays.check_in, bookings.create) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/stays/{stay_id} | Bearer / all permissions (stays.read) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/stays/{stay_id}/balance | Bearer / all permissions (payments.read) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/stays/{stay_id}/check-out | Bearer / all permissions (stays.check_out) | receptionist, manager, admin | — | 401 |
| POST | /api/v1/stays/{stay_id}/extend | Bearer / all permissions (stays.extend) | receptionist, manager, admin | — | 401 |
| GET | /api/v1/stays/{stay_id}/history | Bearer / all permissions (stays.history.read) | manager, admin | receptionist | 401 |
| POST | /api/v1/stays/{stay_id}/transfer-room | Bearer / all permissions (stays.room_change) | receptionist, manager, admin | — | 401 |
