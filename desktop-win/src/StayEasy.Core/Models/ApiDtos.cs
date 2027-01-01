using System.Text.Json;
using System.Text.Json.Serialization;
using StayEasy.Core.Serialization;

namespace StayEasy.Core.Models;

public sealed record PageResponse<T>(
    [property: JsonPropertyName("items")] List<T> Items,
    [property: JsonPropertyName("total")] int Total,
    [property: JsonPropertyName("limit")] int Limit,
    [property: JsonPropertyName("offset")] int Offset
);

public sealed record ErrorDetail(
    [property: JsonPropertyName("code")] string Code,
    [property: JsonPropertyName("message")] string Message,
    [property: JsonPropertyName("correlation_id")] string? CorrelationId,
    [property: JsonPropertyName("details")] JsonElement? Details = null
);

public sealed record ErrorEnvelope(
    [property: JsonPropertyName("error")] ErrorDetail Error
);

// Health
public sealed record LivenessResponse(
    [property: JsonPropertyName("status")] string Status,
    [property: JsonPropertyName("service")] string Service,
    [property: JsonPropertyName("version")] string Version,
    [property: JsonPropertyName("environment")] string Environment
);

public sealed record ReadinessResponse(
    [property: JsonPropertyName("status")] string Status,
    [property: JsonPropertyName("database")] string Database,
    [property: JsonPropertyName("detail")] string Detail
);

// Accounts & Auth
public sealed record StaffUserResponse(
    [property: JsonPropertyName("id")] Guid Id,
    [property: JsonPropertyName("email")] string Email,
    [property: JsonPropertyName("full_name")] string FullName,
    [property: JsonPropertyName("role")] StaffRole Role,
    [property: JsonPropertyName("is_active")] bool IsActive,
    [property: JsonPropertyName("last_login_at")] DateTimeOffset? LastLoginAt,
    [property: JsonPropertyName("created_at")] DateTimeOffset CreatedAt,
    [property: JsonPropertyName("updated_at")] DateTimeOffset UpdatedAt,
    [property: JsonPropertyName("effective_permissions")] List<string> EffectivePermissions
);

public sealed record LoginRequest(
    [property: JsonPropertyName("email")] string Email,
    [property: JsonPropertyName("password")] string Password
);

public sealed record LoginResponse(
    [property: JsonPropertyName("access_token")] string AccessToken,
    [property: JsonPropertyName("token_type")] string TokenType,
    [property: JsonPropertyName("expires_at")] DateTimeOffset ExpiresAt,
    [property: JsonPropertyName("user")] StaffUserResponse User
);

public sealed record StaffUserCreate(
    [property: JsonPropertyName("email")] string Email,
    [property: JsonPropertyName("full_name")] string FullName,
    [property: JsonPropertyName("password")] string Password,
    [property: JsonPropertyName("role")] StaffRole Role
);

public sealed record StaffUserUpdate(
    [property: JsonPropertyName("full_name")] string? FullName = null,
    [property: JsonPropertyName("role")] StaffRole? Role = null,
    [property: JsonPropertyName("is_active")] bool? IsActive = null
);

public sealed record PermissionOverrideRequest(
    [property: JsonPropertyName("permission")] string Permission,
    [property: JsonPropertyName("effect")] string Effect
);

// Audit
public sealed record AuditLogResponse(
    [property: JsonPropertyName("id")] Guid Id,
    [property: JsonPropertyName("actor_id")] Guid? ActorId,
    [property: JsonPropertyName("action")] string Action,
    [property: JsonPropertyName("target_type")] string TargetType,
    [property: JsonPropertyName("target_id")] string TargetId,
    [property: JsonPropertyName("old_values")] JsonElement? OldValues,
    [property: JsonPropertyName("new_values")] JsonElement? NewValues,
    [property: JsonPropertyName("correlation_id")] string? CorrelationId,
    [property: JsonPropertyName("occurred_at")] DateTimeOffset OccurredAt
);

// Hotel & Rooms
public sealed record HotelResponse(
    [property: JsonPropertyName("id")] Guid Id,
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("code")] string Code,
    [property: JsonPropertyName("timezone")] string Timezone,
    [property: JsonPropertyName("currency_code")] string CurrencyCode,
    [property: JsonPropertyName("address")] string? Address,
    [property: JsonPropertyName("contact_phone")] string? ContactPhone,
    [property: JsonPropertyName("contact_email")] string? ContactEmail,
    [property: JsonPropertyName("default_check_in_time")] string? DefaultCheckInTime,
    [property: JsonPropertyName("default_check_out_time")] string? DefaultCheckOutTime,
    [property: JsonPropertyName("created_at")] DateTimeOffset CreatedAt,
    [property: JsonPropertyName("updated_at")] DateTimeOffset UpdatedAt
);

public sealed record HotelUpsert(
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("code")] string Code,
    [property: JsonPropertyName("timezone")] string Timezone,
    [property: JsonPropertyName("currency_code")] string CurrencyCode,
    [property: JsonPropertyName("address")] string? Address = null,
    [property: JsonPropertyName("contact_phone")] string? ContactPhone = null,
    [property: JsonPropertyName("contact_email")] string? ContactEmail = null,
    [property: JsonPropertyName("default_check_in_time")] string? DefaultCheckInTime = null,
    [property: JsonPropertyName("default_check_out_time")] string? DefaultCheckOutTime = null
);

public sealed record FloorResponse(
    [property: JsonPropertyName("id")] Guid Id,
    [property: JsonPropertyName("floor_number")] int FloorNumber,
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("is_active")] bool IsActive,
    [property: JsonPropertyName("created_at")] DateTimeOffset CreatedAt,
    [property: JsonPropertyName("updated_at")] DateTimeOffset UpdatedAt
);

public sealed record FloorCreate(
    [property: JsonPropertyName("floor_number")] int FloorNumber,
    [property: JsonPropertyName("name")] string Name
);

public sealed record RoomTypeResponse(
    [property: JsonPropertyName("id")] Guid Id,
    [property: JsonPropertyName("code")] string Code,
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("description")] string? Description,
    [property: JsonPropertyName("max_occupancy")] int MaxOccupancy,
    [property: JsonPropertyName("base_rate"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal BaseRate,
    [property: JsonPropertyName("is_active")] bool IsActive,
    [property: JsonPropertyName("created_at")] DateTimeOffset CreatedAt,
    [property: JsonPropertyName("updated_at")] DateTimeOffset UpdatedAt
);

public sealed record RoomTypeCreate(
    [property: JsonPropertyName("code")] string Code,
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("max_occupancy")] int MaxOccupancy,
    [property: JsonPropertyName("base_rate"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal BaseRate,
    [property: JsonPropertyName("description")] string? Description = null
);

public sealed record RoomResponse(
    [property: JsonPropertyName("id")] Guid Id,
    [property: JsonPropertyName("room_number")] string RoomNumber,
    [property: JsonPropertyName("floor_id")] Guid FloorId,
    [property: JsonPropertyName("floor_number")] int FloorNumber,
    [property: JsonPropertyName("floor_name")] string FloorName,
    [property: JsonPropertyName("room_type_id")] Guid RoomTypeId,
    [property: JsonPropertyName("room_type_code")] string RoomTypeCode,
    [property: JsonPropertyName("room_type_name")] string RoomTypeName,
    [property: JsonPropertyName("effective_capacity")] int EffectiveCapacity,
    [property: JsonPropertyName("effective_base_rate"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal EffectiveBaseRate,
    [property: JsonPropertyName("is_active")] bool IsActive,
    [property: JsonPropertyName("operational_state")] OperationalState OperationalState,
    [property: JsonPropertyName("notes")] string? Notes,
    [property: JsonPropertyName("created_at")] DateTimeOffset CreatedAt,
    [property: JsonPropertyName("updated_at")] DateTimeOffset UpdatedAt
);

public sealed record RoomCreate(
    [property: JsonPropertyName("room_number")] string RoomNumber,
    [property: JsonPropertyName("floor_id")] Guid FloorId,
    [property: JsonPropertyName("room_type_id")] Guid RoomTypeId,
    [property: JsonPropertyName("capacity_override")] int? CapacityOverride = null,
    [property: JsonPropertyName("base_rate_override"), JsonConverter(typeof(NullableDecimalStringJsonConverter))] decimal? BaseRateOverride = null,
    [property: JsonPropertyName("operational_state")] OperationalState OperationalState = OperationalState.Ready,
    [property: JsonPropertyName("notes")] string? Notes = null
);

public sealed record RoomStateUpdate(
    [property: JsonPropertyName("operational_state")] OperationalState OperationalState,
    [property: JsonPropertyName("notes")] string? Notes = null
);

// Guests
public sealed record GuestResponse(
    [property: JsonPropertyName("id")] Guid Id,
    [property: JsonPropertyName("full_name")] string FullName,
    [property: JsonPropertyName("phone")] string? Phone,
    [property: JsonPropertyName("email")] string? Email,
    [property: JsonPropertyName("id_type")] GuestIdType? IdType,
    [property: JsonPropertyName("id_reference")] string? IdReference,
    [property: JsonPropertyName("id_masked")] bool IdMasked,
    [property: JsonPropertyName("address")] string? Address,
    [property: JsonPropertyName("notes")] string? Notes,
    [property: JsonPropertyName("created_at")] DateTimeOffset CreatedAt,
    [property: JsonPropertyName("updated_at")] DateTimeOffset UpdatedAt
);

public sealed record GuestCreate(
    [property: JsonPropertyName("full_name")] string FullName,
    [property: JsonPropertyName("phone")] string? Phone = null,
    [property: JsonPropertyName("email")] string? Email = null,
    [property: JsonPropertyName("id_type")] GuestIdType? IdType = null,
    [property: JsonPropertyName("id_reference")] string? IdReference = null,
    [property: JsonPropertyName("address")] string? Address = null,
    [property: JsonPropertyName("notes")] string? Notes = null
);

// Bookings & Stays
public sealed record OccupantResponse(
    [property: JsonPropertyName("id")] Guid Id,
    [property: JsonPropertyName("guest_id")] Guid? GuestId,
    [property: JsonPropertyName("full_name")] string FullName,
    [property: JsonPropertyName("is_primary")] bool IsPrimary
);

public sealed record AllocationResponse(
    [property: JsonPropertyName("id")] Guid Id,
    [property: JsonPropertyName("room_id")] Guid RoomId,
    [property: JsonPropertyName("start_date")] string StartDate,
    [property: JsonPropertyName("end_date")] string EndDate,
    [property: JsonPropertyName("agreed_nightly_rate"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal AgreedNightlyRate,
    [property: JsonPropertyName("status")] AllocationStatus Status,
    [property: JsonPropertyName("released_at")] DateTimeOffset? ReleasedAt,
    [property: JsonPropertyName("release_reason")] string? ReleaseReason,
    [property: JsonPropertyName("created_at")] DateTimeOffset CreatedAt
);

public sealed record StayResponse(
    [property: JsonPropertyName("id")] Guid Id,
    [property: JsonPropertyName("status")] StayStatus Status,
    [property: JsonPropertyName("actual_check_in_at")] DateTimeOffset ActualCheckInAt,
    [property: JsonPropertyName("actual_check_out_at")] DateTimeOffset? ActualCheckOutAt,
    [property: JsonPropertyName("checked_in_by_id")] Guid? CheckedInById,
    [property: JsonPropertyName("checked_out_by_id")] Guid? CheckedOutById,
    [property: JsonPropertyName("notes")] string? Notes
);

public sealed record BookingResponse(
    [property: JsonPropertyName("id")] Guid Id,
    [property: JsonPropertyName("booking_reference")] string BookingReference,
    [property: JsonPropertyName("primary_guest_id")] Guid PrimaryGuestId,
    [property: JsonPropertyName("source")] BookingSource Source,
    [property: JsonPropertyName("status")] BookingStatus Status,
    [property: JsonPropertyName("check_in_date")] string CheckInDate,
    [property: JsonPropertyName("check_out_date")] string CheckOutDate,
    [property: JsonPropertyName("guest_count")] int GuestCount,
    [property: JsonPropertyName("agreed_nightly_rate"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal AgreedNightlyRate,
    [property: JsonPropertyName("expected_amount"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal ExpectedAmount,
    [property: JsonPropertyName("notes")] string? Notes,
    [property: JsonPropertyName("cancelled_reason")] string? CancelledReason,
    [property: JsonPropertyName("cancelled_at")] DateTimeOffset? CancelledAt,
    [property: JsonPropertyName("created_by_id")] Guid? CreatedById,
    [property: JsonPropertyName("created_at")] DateTimeOffset CreatedAt,
    [property: JsonPropertyName("updated_at")] DateTimeOffset UpdatedAt,
    [property: JsonPropertyName("occupants")] List<OccupantResponse> Occupants,
    [property: JsonPropertyName("allocations")] List<AllocationResponse> Allocations,
    [property: JsonPropertyName("stay")] StayResponse? Stay
)
{
    public string PrimaryGuestName =>
        Occupants.FirstOrDefault(o => o.IsPrimary)?.FullName
        ?? Occupants.FirstOrDefault()?.FullName
        ?? "Guest";

    public string ExpectedAmountFormatted => MoneyFormatter.Format(ExpectedAmount);
}

public sealed record BookingCreate(
    [property: JsonPropertyName("primary_guest_id")] Guid PrimaryGuestId,
    [property: JsonPropertyName("room_id")] Guid RoomId,
    [property: JsonPropertyName("source")] BookingSource Source,
    [property: JsonPropertyName("check_in_date")] string CheckInDate,
    [property: JsonPropertyName("check_out_date")] string CheckOutDate,
    [property: JsonPropertyName("guest_count")] int GuestCount,
    [property: JsonPropertyName("nightly_rate_override"), JsonConverter(typeof(NullableDecimalStringJsonConverter))] decimal? NightlyRateOverride = null,
    [property: JsonPropertyName("notes")] string? Notes = null,
    [property: JsonPropertyName("auto_check_in")] bool AutoCheckIn = false
);

public sealed record BookingCancelRequest([property: JsonPropertyName("reason")] string Reason);
public sealed record CheckInRequest([property: JsonPropertyName("notes")] string? Notes = null);
public sealed record CheckOutRequest(
    [property: JsonPropertyName("notes")] string? Notes = null,
    [property: JsonPropertyName("override_balance_check")] bool OverrideBalanceCheck = false
);
public sealed record StayExtendRequest(
    [property: JsonPropertyName("new_check_out_date")] string NewCheckOutDate,
    [property: JsonPropertyName("nightly_rate_override"), JsonConverter(typeof(NullableDecimalStringJsonConverter))] decimal? NightlyRateOverride = null,
    [property: JsonPropertyName("notes")] string? Notes = null
);
public sealed record RoomChangeRequest(
    [property: JsonPropertyName("new_room_id")] Guid NewRoomId,
    [property: JsonPropertyName("effective_date")] string EffectiveDate,
    [property: JsonPropertyName("reason")] string Reason,
    [property: JsonPropertyName("nightly_rate_override"), JsonConverter(typeof(NullableDecimalStringJsonConverter))] decimal? NightlyRateOverride = null
);

// Availability & Dashboard
public sealed record AvailableRoomItem(
    [property: JsonPropertyName("room_id")] Guid RoomId,
    [property: JsonPropertyName("room_number")] string RoomNumber,
    [property: JsonPropertyName("floor_id")] Guid FloorId,
    [property: JsonPropertyName("floor_number")] int FloorNumber,
    [property: JsonPropertyName("room_type_id")] Guid RoomTypeId,
    [property: JsonPropertyName("room_type_code")] string RoomTypeCode,
    [property: JsonPropertyName("room_type_name")] string RoomTypeName,
    [property: JsonPropertyName("effective_capacity")] int EffectiveCapacity,
    [property: JsonPropertyName("effective_base_rate"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal EffectiveBaseRate,
    [property: JsonPropertyName("operational_state")] OperationalState OperationalState,
    [property: JsonPropertyName("is_date_available")] bool IsDateAvailable
)
{
    public string AvailabilityLabel => IsDateAvailable ? "Available" : "Allocated";
    public string RateFormatted => $"{MoneyFormatter.Format(EffectiveBaseRate)}/nt";
}

public sealed record AvailabilityResponse(
    [property: JsonPropertyName("check_in_date")] string CheckInDate,
    [property: JsonPropertyName("check_out_date")] string CheckOutDate,
    [property: JsonPropertyName("total_active_rooms")] int TotalActiveRooms,
    [property: JsonPropertyName("available_count")] int AvailableCount,
    [property: JsonPropertyName("rooms")] List<AvailableRoomItem> Rooms
);

public sealed record DashboardSummaryResponse(
    [property: JsonPropertyName("as_of")] DateTimeOffset AsOf,
    [property: JsonPropertyName("hotel_date")] string HotelDate,
    [property: JsonPropertyName("total_rooms")] int TotalRooms,
    [property: JsonPropertyName("active_rooms")] int ActiveRooms,
    [property: JsonPropertyName("inactive_rooms")] int InactiveRooms,
    [property: JsonPropertyName("operational_ready")] int OperationalReady,
    [property: JsonPropertyName("operational_cleaning")] int OperationalCleaning,
    [property: JsonPropertyName("operational_maintenance")] int OperationalMaintenance,
    [property: JsonPropertyName("occupied_tonight")] int OccupiedTonight,
    [property: JsonPropertyName("reserved_arrivals_today")] int ReservedArrivalsToday,
    [property: JsonPropertyName("expected_departures_today")] int ExpectedDeparturesToday,
    [property: JsonPropertyName("unallocated_ready_rooms")] int UnallocatedReadyRooms
);

// Payments
public sealed record PaymentResponse(
    [property: JsonPropertyName("id")] Guid Id,
    [property: JsonPropertyName("booking_id")] Guid BookingId,
    [property: JsonPropertyName("payment_type")] PaymentType PaymentType,
    [property: JsonPropertyName("method")] PaymentMethod Method,
    [property: JsonPropertyName("status")] PaymentStatus Status,
    [property: JsonPropertyName("amount"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal Amount,
    [property: JsonPropertyName("reference_code")] string? ReferenceCode,
    [property: JsonPropertyName("related_payment_id")] Guid? RelatedPaymentId,
    [property: JsonPropertyName("reason")] string? Reason,
    [property: JsonPropertyName("notes")] string? Notes,
    [property: JsonPropertyName("idempotency_key")] string? IdempotencyKey,
    [property: JsonPropertyName("recorded_by_id")] Guid? RecordedById,
    [property: JsonPropertyName("approved_by_id")] Guid? ApprovedById,
    [property: JsonPropertyName("occurred_at")] DateTimeOffset OccurredAt
)
{
    public string AmountFormatted => MoneyFormatter.Format(Amount);
}

public sealed record BookingBalanceResponse(
    [property: JsonPropertyName("booking_id")] Guid BookingId,
    [property: JsonPropertyName("expected_amount"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal ExpectedAmount,
    [property: JsonPropertyName("total_paid"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal TotalPaid,
    [property: JsonPropertyName("total_refunded"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal TotalRefunded,
    [property: JsonPropertyName("net_paid"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal NetPaid,
    [property: JsonPropertyName("outstanding_balance"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal OutstandingBalance,
    [property: JsonPropertyName("payments")] List<PaymentResponse> Payments
);

public sealed record PaymentCreate(
    [property: JsonPropertyName("booking_id")] Guid BookingId,
    [property: JsonPropertyName("method")] PaymentMethod Method,
    [property: JsonPropertyName("amount"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal Amount,
    [property: JsonPropertyName("reference_code")] string? ReferenceCode = null,
    [property: JsonPropertyName("notes")] string? Notes = null
);

public sealed record RefundOrReversalCreate(
    [property: JsonPropertyName("reason")] string Reason,
    [property: JsonPropertyName("method")] PaymentMethod? Method = null,
    [property: JsonPropertyName("amount"), JsonConverter(typeof(NullableDecimalStringJsonConverter))] decimal? Amount = null,
    [property: JsonPropertyName("reference_code")] string? ReferenceCode = null,
    [property: JsonPropertyName("notes")] string? Notes = null
);

// Reports
public sealed record CollectionsByMethod(
    [property: JsonPropertyName("method")] PaymentMethod Method,
    [property: JsonPropertyName("collected"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal Collected,
    [property: JsonPropertyName("refunded"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal Refunded,
    [property: JsonPropertyName("net"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal Net
)
{
    public string CollectedFormatted => MoneyFormatter.Format(Collected);
    public string RefundedFormatted => MoneyFormatter.Format(Refunded);
    public string NetFormatted => MoneyFormatter.Format(Net);
}

public sealed record PendingBalanceItem(
    [property: JsonPropertyName("booking_id")] Guid BookingId,
    [property: JsonPropertyName("booking_reference")] string BookingReference,
    [property: JsonPropertyName("status")] BookingStatus Status,
    [property: JsonPropertyName("check_in_date")] string CheckInDate,
    [property: JsonPropertyName("check_out_date")] string CheckOutDate,
    [property: JsonPropertyName("expected_amount"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal ExpectedAmount,
    [property: JsonPropertyName("net_paid"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal NetPaid,
    [property: JsonPropertyName("outstanding_balance"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal OutstandingBalance
)
{
    public string ExpectedFormatted => MoneyFormatter.Format(ExpectedAmount);
    public string NetPaidFormatted => MoneyFormatter.Format(NetPaid);
    public string OutstandingFormatted => MoneyFormatter.Format(OutstandingBalance);
}

public sealed record DailyReportResponse(
    [property: JsonPropertyName("report_date")] string ReportDate,
    [property: JsonPropertyName("timezone")] string Timezone,
    [property: JsonPropertyName("check_ins_count")] int CheckInsCount,
    [property: JsonPropertyName("check_outs_count")] int CheckOutsCount,
    [property: JsonPropertyName("total_collected"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal TotalCollected,
    [property: JsonPropertyName("total_refunded"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal TotalRefunded,
    [property: JsonPropertyName("net_collections"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal NetCollections,
    [property: JsonPropertyName("collections_by_method")] List<CollectionsByMethod> CollectionsByMethod
);

public sealed record PendingBalancesReportResponse(
    [property: JsonPropertyName("total_outstanding"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal TotalOutstanding,
    [property: JsonPropertyName("bookings_count")] int BookingsCount,
    [property: JsonPropertyName("items")] List<PendingBalanceItem> Items
);

public sealed record OccupancySummaryResponse(
    [property: JsonPropertyName("from_date")] string FromDate,
    [property: JsonPropertyName("to_date")] string ToDate,
    [property: JsonPropertyName("active_rooms")] int ActiveRooms,
    [property: JsonPropertyName("total_room_nights_available")] int TotalRoomNightsAvailable,
    [property: JsonPropertyName("total_room_nights_booked")] int TotalRoomNightsBooked,
    [property: JsonPropertyName("occupancy_rate_percent"), JsonConverter(typeof(DecimalStringJsonConverter))] decimal OccupancyRatePercent,
    [property: JsonPropertyName("bookings_by_status")] Dictionary<string, int> BookingsByStatus
);

public sealed record IdempotentResult<T>(T Data, bool Replayed);
