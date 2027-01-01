using System.Net;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using StayEasy.Core.Models;

namespace StayEasy.Core.Services;

public sealed class StayEasyApiClient
{
    private readonly HttpClient _http;
    private readonly ISettingsStore _settingsStore;
    private readonly ISessionStore _sessionStore;

    public static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNameCaseInsensitive = true,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull
    };

    public event Action? SessionExpired;

    public StayEasyApiClient(HttpClient http, ISettingsStore settingsStore, ISessionStore sessionStore)
    {
        _http = http;
        _settingsStore = settingsStore;
        _sessionStore = sessionStore;
        if (_http.Timeout == TimeSpan.FromSeconds(100))
            _http.Timeout = TimeSpan.FromSeconds(15);
    }

    public string BaseUrl => _settingsStore.Load().ApiBaseUrl.TrimEnd('/');

    // Health
    public Task<LivenessResponse> GetLivenessAsync(CancellationToken ct = default) =>
        SendAsync<LivenessResponse>(HttpMethod.Get, "/api/v1/health/live", skipAuth: true, ct: ct);

    public Task<ReadinessResponse> GetReadinessAsync(CancellationToken ct = default) =>
        SendAsync<ReadinessResponse>(HttpMethod.Get, "/api/v1/health/ready", skipAuth: true, ct: ct);

    // Accounts & Auth
    public async Task<LoginResponse> LoginAsync(string email, string password, CancellationToken ct = default)
    {
        var resp = await SendAsync<LoginResponse>(
            HttpMethod.Post,
            "/api/v1/auth/login",
            body: new LoginRequest(email.Trim(), password),
            skipAuth: true,
            ct: ct
        );
        _sessionStore.SetToken(resp.AccessToken);
        return resp;
    }

    public async Task LogoutAsync(CancellationToken ct = default)
    {
        try
        {
            await SendNoContentAsync(HttpMethod.Post, "/api/v1/auth/logout", ct: ct);
        }
        finally
        {
            _sessionStore.ClearToken();
        }
    }

    public Task<StaffUserResponse> GetMeAsync(CancellationToken ct = default) =>
        SendAsync<StaffUserResponse>(HttpMethod.Get, "/api/v1/auth/me", ct: ct);

    public Task<PageResponse<StaffUserResponse>> ListStaffAsync(int limit = 100, int offset = 0, CancellationToken ct = default) =>
        SendAsync<PageResponse<StaffUserResponse>>(HttpMethod.Get, $"/api/v1/staff?limit={limit}&offset={offset}", ct: ct);

    public Task<StaffUserResponse> CreateStaffAsync(StaffUserCreate body, CancellationToken ct = default) =>
        SendAsync<StaffUserResponse>(HttpMethod.Post, "/api/v1/staff", body: body, ct: ct);

    public Task<StaffUserResponse> UpdateStaffAsync(Guid userId, StaffUserUpdate body, CancellationToken ct = default) =>
        SendAsync<StaffUserResponse>(HttpMethod.Patch, $"/api/v1/staff/{userId}", body: body, ct: ct);

    public Task<StaffUserResponse> SetPermissionOverrideAsync(Guid userId, PermissionOverrideRequest body, CancellationToken ct = default) =>
        SendAsync<StaffUserResponse>(HttpMethod.Put, $"/api/v1/staff/{userId}/permissions", body: body, ct: ct);

    // Audit
    public Task<PageResponse<AuditLogResponse>> ListAuditLogsAsync(
        string? action = null,
        string? targetType = null,
        int limit = 50,
        int offset = 0,
        CancellationToken ct = default
    )
    {
        var qs = BuildQuery(
            ("action", action),
            ("target_type", targetType),
            ("limit", limit.ToString()),
            ("offset", offset.ToString())
        );
        return SendAsync<PageResponse<AuditLogResponse>>(HttpMethod.Get, $"/api/v1/audit-logs{qs}", ct: ct);
    }

    // Hotel & Rooms
    public Task<HotelResponse> GetHotelAsync(CancellationToken ct = default) =>
        SendAsync<HotelResponse>(HttpMethod.Get, "/api/v1/hotel", ct: ct);

    public Task<HotelResponse> UpsertHotelAsync(HotelUpsert body, CancellationToken ct = default) =>
        SendAsync<HotelResponse>(HttpMethod.Put, "/api/v1/hotel", body: body, ct: ct);

    public Task<List<FloorResponse>> ListFloorsAsync(bool includeInactive = false, CancellationToken ct = default) =>
        SendAsync<List<FloorResponse>>(HttpMethod.Get, $"/api/v1/floors?include_inactive={includeInactive.ToString().ToLowerInvariant()}", ct: ct);

    public Task<FloorResponse> CreateFloorAsync(FloorCreate body, CancellationToken ct = default) =>
        SendAsync<FloorResponse>(HttpMethod.Post, "/api/v1/floors", body: body, ct: ct);

    public Task<List<RoomTypeResponse>> ListRoomTypesAsync(bool includeInactive = false, CancellationToken ct = default) =>
        SendAsync<List<RoomTypeResponse>>(HttpMethod.Get, $"/api/v1/room-types?include_inactive={includeInactive.ToString().ToLowerInvariant()}", ct: ct);

    public Task<RoomTypeResponse> CreateRoomTypeAsync(RoomTypeCreate body, CancellationToken ct = default) =>
        SendAsync<RoomTypeResponse>(HttpMethod.Post, "/api/v1/room-types", body: body, ct: ct);

    public Task<List<RoomResponse>> ListRoomsAsync(bool? isActive = null, CancellationToken ct = default)
    {
        var qs = BuildQuery(("is_active", isActive?.ToString().ToLowerInvariant()));
        return SendAsync<List<RoomResponse>>(HttpMethod.Get, $"/api/v1/rooms{qs}", ct: ct);
    }

    public Task<RoomResponse> CreateRoomAsync(RoomCreate body, CancellationToken ct = default) =>
        SendAsync<RoomResponse>(HttpMethod.Post, "/api/v1/rooms", body: body, ct: ct);

    public Task<RoomResponse> UpdateRoomStateAsync(Guid roomId, RoomStateUpdate body, CancellationToken ct = default) =>
        SendAsync<RoomResponse>(HttpMethod.Patch, $"/api/v1/rooms/{roomId}/state", body: body, ct: ct);

    // Guests
    public Task<PageResponse<GuestResponse>> ListGuestsAsync(string? query = null, int limit = 50, int offset = 0, CancellationToken ct = default)
    {
        var qs = BuildQuery(("q", query), ("limit", limit.ToString()), ("offset", offset.ToString()));
        return SendAsync<PageResponse<GuestResponse>>(HttpMethod.Get, $"/api/v1/guests{qs}", ct: ct);
    }

    public Task<GuestResponse> CreateGuestAsync(GuestCreate body, CancellationToken ct = default) =>
        SendAsync<GuestResponse>(HttpMethod.Post, "/api/v1/guests", body: body, ct: ct);

    public Task<GuestResponse> UpdateGuestAsync(Guid guestId, GuestCreate body, CancellationToken ct = default) =>
        SendAsync<GuestResponse>(HttpMethod.Patch, $"/api/v1/guests/{guestId}", body: body, ct: ct);

    public Task<PageResponse<BookingResponse>> ListGuestBookingsAsync(Guid guestId, int limit = 50, CancellationToken ct = default) =>
        SendAsync<PageResponse<BookingResponse>>(HttpMethod.Get, $"/api/v1/guests/{guestId}/bookings?limit={limit}", ct: ct);

    // Availability & Dashboard
    public Task<AvailabilityResponse> CheckAvailabilityAsync(
        string checkInDate,
        string checkOutDate,
        Guid? floorId = null,
        Guid? roomTypeId = null,
        int? minCapacity = null,
        bool onlyReady = false,
        CancellationToken ct = default
    )
    {
        var qs = BuildQuery(
            ("check_in_date", checkInDate),
            ("check_out_date", checkOutDate),
            ("floor_id", floorId?.ToString()),
            ("room_type_id", roomTypeId?.ToString()),
            ("min_capacity", minCapacity?.ToString()),
            ("only_ready", onlyReady ? "true" : null)
        );
        return SendAsync<AvailabilityResponse>(HttpMethod.Get, $"/api/v1/availability{qs}", ct: ct);
    }

    public Task<DashboardSummaryResponse> GetDashboardSummaryAsync(string? date = null, CancellationToken ct = default)
    {
        var qs = BuildQuery(("date", date));
        return SendAsync<DashboardSummaryResponse>(HttpMethod.Get, $"/api/v1/dashboard/summary{qs}", ct: ct);
    }

    // Bookings & Stays
    public Task<PageResponse<BookingResponse>> ListBookingsAsync(
        string? status = null,
        string? reference = null,
        int limit = 50,
        int offset = 0,
        CancellationToken ct = default
    )
    {
        var qs = BuildQuery(
            ("status", status),
            ("reference", reference),
            ("limit", limit.ToString()),
            ("offset", offset.ToString())
        );
        return SendAsync<PageResponse<BookingResponse>>(HttpMethod.Get, $"/api/v1/bookings{qs}", ct: ct);
    }

    public Task<BookingResponse> GetBookingAsync(Guid bookingId, CancellationToken ct = default) =>
        SendAsync<BookingResponse>(HttpMethod.Get, $"/api/v1/bookings/{bookingId}", ct: ct);

    public Task<BookingResponse> CreateBookingAsync(BookingCreate body, CancellationToken ct = default) =>
        SendAsync<BookingResponse>(HttpMethod.Post, "/api/v1/bookings", body: body, ct: ct);

    public Task<BookingResponse> ConfirmBookingAsync(Guid bookingId, CancellationToken ct = default) =>
        SendAsync<BookingResponse>(HttpMethod.Post, $"/api/v1/bookings/{bookingId}/confirm", ct: ct);

    public Task<BookingResponse> CancelBookingAsync(Guid bookingId, string reason, CancellationToken ct = default) =>
        SendAsync<BookingResponse>(HttpMethod.Post, $"/api/v1/bookings/{bookingId}/cancel", body: new BookingCancelRequest(reason), ct: ct);

    public Task<BookingResponse> CheckInAsync(Guid bookingId, string? notes = null, CancellationToken ct = default) =>
        SendAsync<BookingResponse>(HttpMethod.Post, $"/api/v1/bookings/{bookingId}/check-in", body: new CheckInRequest(notes), ct: ct);

    public Task<BookingResponse> CheckOutAsync(Guid bookingId, string? notes = null, bool overrideBalance = false, CancellationToken ct = default) =>
        SendAsync<BookingResponse>(HttpMethod.Post, $"/api/v1/bookings/{bookingId}/check-out", body: new CheckOutRequest(notes, overrideBalance), ct: ct);

    public Task<BookingResponse> ExtendStayAsync(Guid bookingId, StayExtendRequest body, CancellationToken ct = default) =>
        SendAsync<BookingResponse>(HttpMethod.Post, $"/api/v1/bookings/{bookingId}/extend", body: body, ct: ct);

    public Task<BookingResponse> ChangeRoomAsync(Guid bookingId, RoomChangeRequest body, CancellationToken ct = default) =>
        SendAsync<BookingResponse>(HttpMethod.Post, $"/api/v1/bookings/{bookingId}/change-room", body: body, ct: ct);

    public Task<List<BookingResponse>> ListArrivalsAsync(string? date = null, CancellationToken ct = default) =>
        SendAsync<List<BookingResponse>>(HttpMethod.Get, $"/api/v1/stays/arrivals{BuildQuery(("date", date))}", ct: ct);

    public Task<List<BookingResponse>> ListDeparturesAsync(string? date = null, CancellationToken ct = default) =>
        SendAsync<List<BookingResponse>>(HttpMethod.Get, $"/api/v1/stays/departures{BuildQuery(("date", date))}", ct: ct);

    // Payments
    public Task<BookingBalanceResponse> GetBookingBalanceAsync(Guid bookingId, CancellationToken ct = default) =>
        SendAsync<BookingBalanceResponse>(HttpMethod.Get, $"/api/v1/bookings/{bookingId}/balance", ct: ct);

    public Task<IdempotentResult<PaymentResponse>> RecordPaymentAsync(PaymentCreate body, string idempotencyKey, CancellationToken ct = default) =>
        SendIdempotentAsync<PaymentResponse>(HttpMethod.Post, "/api/v1/payments", body, idempotencyKey, ct);

    public Task<IdempotentResult<PaymentResponse>> RefundPaymentAsync(Guid paymentId, RefundOrReversalCreate body, string idempotencyKey, CancellationToken ct = default) =>
        SendIdempotentAsync<PaymentResponse>(HttpMethod.Post, $"/api/v1/payments/{paymentId}/refund", body, idempotencyKey, ct);

    public Task<IdempotentResult<PaymentResponse>> ReversePaymentAsync(Guid paymentId, RefundOrReversalCreate body, string idempotencyKey, CancellationToken ct = default) =>
        SendIdempotentAsync<PaymentResponse>(HttpMethod.Post, $"/api/v1/payments/{paymentId}/reverse", body, idempotencyKey, ct);

    // Reports
    public Task<DailyReportResponse> GetDailyReportAsync(string? date = null, CancellationToken ct = default) =>
        SendAsync<DailyReportResponse>(HttpMethod.Get, $"/api/v1/reports/daily{BuildQuery(("date", date))}", ct: ct);

    public Task<PendingBalancesReportResponse> GetPendingBalancesReportAsync(CancellationToken ct = default) =>
        SendAsync<PendingBalancesReportResponse>(HttpMethod.Get, "/api/v1/reports/pending-balances", ct: ct);

    public Task<OccupancySummaryResponse> GetOccupancyReportAsync(string fromDate, string toDate, CancellationToken ct = default) =>
        SendAsync<OccupancySummaryResponse>(HttpMethod.Get, $"/api/v1/reports/occupancy{BuildQuery(("from_date", fromDate), ("to_date", toDate))}", ct: ct);

    // Core HTTP pipeline
    private async Task<T> SendAsync<T>(
        HttpMethod method,
        string pathAndQuery,
        object? body = null,
        string? idempotencyKey = null,
        bool skipAuth = false,
        CancellationToken ct = default
    )
    {
        var (data, _) = await SendCoreAsync<T>(method, pathAndQuery, body, idempotencyKey, skipAuth, ct);
        return data!;
    }

    private async Task<IdempotentResult<T>> SendIdempotentAsync<T>(
        HttpMethod method,
        string pathAndQuery,
        object body,
        string idempotencyKey,
        CancellationToken ct = default
    )
    {
        var (data, replayed) = await SendCoreAsync<T>(method, pathAndQuery, body, idempotencyKey, skipAuth: false, ct);
        return new IdempotentResult<T>(data!, replayed);
    }

    private async Task SendNoContentAsync(HttpMethod method, string pathAndQuery, CancellationToken ct = default)
    {
        await SendCoreAsync<object>(method, pathAndQuery, null, null, skipAuth: false, ct);
    }

    private async Task<(T? Data, bool Replayed)> SendCoreAsync<T>(
        HttpMethod method,
        string pathAndQuery,
        object? body,
        string? idempotencyKey,
        bool skipAuth,
        CancellationToken ct
    )
    {
        var correlationId = Guid.NewGuid().ToString();
        using var req = new HttpRequestMessage(method, $"{BaseUrl}{pathAndQuery}");
        req.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
        req.Headers.TryAddWithoutValidation("X-Correlation-ID", correlationId);

        if (!string.IsNullOrWhiteSpace(idempotencyKey))
            req.Headers.TryAddWithoutValidation("Idempotency-Key", idempotencyKey);

        if (!skipAuth)
        {
            var token = _sessionStore.GetToken();
            if (!string.IsNullOrEmpty(token))
                req.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
        }

        if (body is not null)
        {
            var json = JsonSerializer.Serialize(body, JsonOptions);
            req.Content = new StringContent(json, Encoding.UTF8, "application/json");
        }

        HttpResponseMessage resp;
        try
        {
            resp = await _http.SendAsync(req, ct);
        }
        catch (TaskCanceledException) when (!ct.IsCancellationRequested)
        {
            throw new ApiException(0, new ErrorDetail("request_timeout", "The StayEasy backend did not respond in time.", correlationId));
        }
        catch (HttpRequestException)
        {
            throw new ApiException(0, new ErrorDetail("network_error", "Unable to reach the StayEasy backend. Verify the server URL and that the API is running.", correlationId));
        }

        using (resp)
        {
            var respCid = resp.Headers.TryGetValues("X-Correlation-ID", out var cidVals)
                ? cidVals.FirstOrDefault() ?? correlationId
                : correlationId;
            var replayed = resp.Headers.TryGetValues("X-Idempotency-Replayed", out var repVals)
                && string.Equals(repVals.FirstOrDefault(), "true", StringComparison.OrdinalIgnoreCase);

            if (resp.StatusCode == HttpStatusCode.NoContent)
                return (default, replayed);

            var raw = await resp.Content.ReadAsStringAsync(ct);

            if (resp.IsSuccessStatusCode)
            {
                if (typeof(T) == typeof(object) || string.IsNullOrWhiteSpace(raw))
                    return (default, replayed);
                var data = JsonSerializer.Deserialize<T>(raw, JsonOptions);
                return (data, replayed);
            }

            ErrorDetail errorDetail;
            try
            {
                var envelope = JsonSerializer.Deserialize<ErrorEnvelope>(raw, JsonOptions);
                errorDetail = envelope?.Error ?? new ErrorDetail($"http_{(int)resp.StatusCode}", $"Request failed ({(int)resp.StatusCode}).", respCid);
            }
            catch
            {
                errorDetail = new ErrorDetail($"http_{(int)resp.StatusCode}", $"Request failed ({(int)resp.StatusCode}).", respCid);
            }

            if (resp.StatusCode == HttpStatusCode.Unauthorized && !skipAuth &&
                errorDetail.Code is "invalid_session" or "account_disabled" or "authentication_required")
            {
                _sessionStore.ClearToken();
                SessionExpired?.Invoke();
            }

            throw new ApiException((int)resp.StatusCode, errorDetail);
        }
    }

    private static string BuildQuery(params (string Key, string? Value)[] pairs)
    {
        var items = pairs
            .Where(p => !string.IsNullOrWhiteSpace(p.Value))
            .Select(p => $"{Uri.EscapeDataString(p.Key)}={Uri.EscapeDataString(p.Value!)}")
            .ToList();
        return items.Count == 0 ? string.Empty : $"?{string.Join("&", items)}";
    }
}
