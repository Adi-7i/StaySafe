namespace StayEasy.Core.Models;

/// <summary>Exact mirror of backend StayEasy Permission enum values.</summary>
public static class Permissions
{
    public const string AccountsManage = "accounts:manage";
    public const string AccountsView = "accounts:view";
    public const string AuditView = "audit:view";

    public const string HotelManage = "hotel:manage";
    public const string RoomsView = "rooms:view";
    public const string RoomsManage = "rooms:manage";
    public const string RoomsStateUpdate = "rooms:state_update";

    public const string GuestsView = "guests:view";
    public const string GuestsManage = "guests:manage";
    public const string GuestsViewSensitive = "guests:view_sensitive";

    public const string BookingsView = "bookings:view";
    public const string BookingsCreate = "bookings:create";
    public const string BookingsManage = "bookings:manage";
    public const string BookingsCancel = "bookings:cancel";
    public const string BookingsOverrideRate = "bookings:override_rate";

    public const string StaysCheckIn = "stays:check_in";
    public const string StaysCheckOut = "stays:check_out";
    public const string StaysExtend = "stays:extend";
    public const string StaysRoomChange = "stays:room_change";
    public const string StaysForceCheckOut = "stays:force_check_out";

    public const string PaymentsView = "payments:view";
    public const string PaymentsRecord = "payments:record";
    public const string PaymentsRefund = "payments:refund";
    public const string PaymentsReverse = "payments:reverse";

    public const string DashboardView = "dashboard:view";
    public const string ReportsView = "reports:view";

    public static readonly IReadOnlyList<string> All =
    [
        AccountsManage, AccountsView, AuditView,
        HotelManage, RoomsView, RoomsManage, RoomsStateUpdate,
        GuestsView, GuestsManage, GuestsViewSensitive,
        BookingsView, BookingsCreate, BookingsManage, BookingsCancel, BookingsOverrideRate,
        StaysCheckIn, StaysCheckOut, StaysExtend, StaysRoomChange, StaysForceCheckOut,
        PaymentsView, PaymentsRecord, PaymentsRefund, PaymentsReverse,
        DashboardView, ReportsView
    ];
}
