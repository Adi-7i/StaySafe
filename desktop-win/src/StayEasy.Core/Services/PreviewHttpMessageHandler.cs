using System.Net;
using System.Text;
using System.Text.Json;
using StayEasy.Core.Models;

namespace StayEasy.Core.Services;

/// <summary>
/// Routes HttpClient traffic to either the real backend handler or in-memory
/// sample JSON responses when Debug-only UI Preview Mode is enabled.
/// </summary>
public sealed class SwitchableHttpMessageHandler : HttpMessageHandler
{
    private readonly HttpMessageHandler _liveHandler;
    private readonly PreviewHttpMessageHandler _previewHandler;

    public bool IsPreviewMode { get; set; }

    public SwitchableHttpMessageHandler(HttpMessageHandler? liveHandler = null)
    {
        _liveHandler = liveHandler ?? new SocketsHttpHandler();
        _previewHandler = new PreviewHttpMessageHandler();
    }

    protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
    {
        if (IsPreviewMode)
            return _previewHandler.SendPreviewAsync(request);

        var invoker = new HttpMessageInvoker(_liveHandler, disposeHandler: false);
        return invoker.SendAsync(request, cancellationToken);
    }
}

/// <summary>In-memory mock responder matching StayEasy FastAPI JSON contracts.</summary>
public sealed class PreviewHttpMessageHandler
{
    private static readonly string Today = DateTime.Now.ToString("yyyy-MM-dd");
    private static readonly string Yesterday = DateTime.Now.AddDays(-1).ToString("yyyy-MM-dd");
    private static readonly string Tomorrow = DateTime.Now.AddDays(1).ToString("yyyy-MM-dd");
    private static readonly string Plus2 = DateTime.Now.AddDays(2).ToString("yyyy-MM-dd");
    private static readonly string Plus3 = DateTime.Now.AddDays(3).ToString("yyyy-MM-dd");
    private static readonly string NowIso = DateTimeOffset.UtcNow.ToString("O");

    private static readonly string PreviewUserJson = JsonSerializer.Serialize(new
    {
        id = "00000000-0000-0000-0000-000000000001",
        email = "preview@stayeasy.local",
        full_name = "Aarav Mehta (Preview)",
        role = "admin",
        is_active = true,
        last_login_at = NowIso,
        created_at = "2026-01-01T00:00:00Z",
        updated_at = NowIso,
        effective_permissions = Permissions.All
    });

    public Task<HttpResponseMessage> SendPreviewAsync(HttpRequestMessage req)
    {
        var path = req.RequestUri?.AbsolutePath ?? string.Empty;
        var method = req.Method.Method;

        if (path == "/api/v1/health/live")
            return Json(new { status = "ok", service = "StayEasy Preview", version = "0.1.0", environment = "preview" });
        if (path == "/api/v1/health/ready")
            return Json(new { status = "ok", database = "ok", detail = "In-memory UI Preview Mode" });
        if (path == "/api/v1/auth/login" && method == "POST")
            return JsonRaw($$"""{"access_token":"preview-token","token_type":"bearer","expires_at":"{{DateTimeOffset.UtcNow.AddHours(8):O}}","user":{{PreviewUserJson}}}""");
        if (path == "/api/v1/auth/me")
            return JsonRaw(PreviewUserJson);
        if (path == "/api/v1/auth/logout")
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.NoContent));

        if (path == "/api/v1/dashboard/summary")
            return Json(new
            {
                as_of = NowIso,
                hotel_date = Today,
                total_rooms = 6,
                active_rooms = 6,
                inactive_rooms = 0,
                operational_ready = 4,
                operational_cleaning = 1,
                operational_maintenance = 1,
                occupied_tonight = 2,
                reserved_arrivals_today = 1,
                expected_departures_today = 1,
                unallocated_ready_rooms = 2
            });

        var sampleBookings = new object[]
        {
            MakeBooking("11111111-1111-1111-1111-111111111101", $"SE-{Today.Replace("-", "")}-A101", "g-1", "Riya Sharma", "advance", "confirmed", Today, Plus2, "3800.00", "7600.00"),
            MakeBooking("11111111-1111-1111-1111-111111111102", $"SE-{Yesterday.Replace("-", "")}-B201", "g-2", "Karthik Nair", "walk_in", "checked_in", Yesterday, Today, "2500.00", "2500.00"),
            MakeBooking("11111111-1111-1111-1111-111111111103", $"SE-{Yesterday.Replace("-", "")}-C301", "g-3", "Elena Rostova", "advance", "checked_in", Yesterday, Plus3, "6200.00", "24800.00"),
            MakeBooking("11111111-1111-1111-1111-111111111104", $"SE-{Tomorrow.Replace("-", "")}-D201", "g-4", "Vikram Patel", "advance", "pending", Tomorrow, Plus3, "3800.00", "7600.00")
        };

        if (path == "/api/v1/stays/arrivals")
            return Json(new[] { sampleBookings[0] });
        if (path == "/api/v1/stays/departures")
            return Json(new[] { sampleBookings[1] });

        if (path == "/api/v1/availability")
            return Json(new
            {
                check_in_date = Today,
                check_out_date = Tomorrow,
                total_active_rooms = 6,
                available_count = 3,
                rooms = new object[]
                {
                    MakeAvailRoom("101", 1, "STD", "Standard Queen", 2, "2500.00", "ready", false),
                    MakeAvailRoom("102", 1, "STD", "Standard Queen", 2, "2500.00", "cleaning", true),
                    MakeAvailRoom("103", 1, "DLX", "Deluxe King", 3, "3800.00", "ready", false),
                    MakeAvailRoom("201", 2, "DLX", "Deluxe King", 3, "3800.00", "ready", true),
                    MakeAvailRoom("202", 2, "DLX", "Deluxe King", 3, "3800.00", "maintenance", true),
                    MakeAvailRoom("301", 3, "STE", "Executive Suite", 4, "6200.00", "ready", false)
                }
            });

        if (path == "/api/v1/bookings")
            return Json(new { items = sampleBookings, total = sampleBookings.Length, limit = 50, offset = 0 });
        if (path.EndsWith("/confirm"))
            return Json(sampleBookings[0]);
        if (path.EndsWith("/check-in"))
            return Json(sampleBookings[1]);
        if (path.EndsWith("/check-out"))
            return Json(sampleBookings[1]);

        if (path.StartsWith("/api/v1/bookings/") && path.EndsWith("/balance"))
            return Json(new
            {
                booking_id = "11111111-1111-1111-1111-111111111101",
                expected_amount = "7600.00",
                total_paid = "3000.00",
                total_refunded = "0.00",
                net_paid = "3000.00",
                outstanding_balance = "4600.00",
                payments = new object[]
                {
                    new { id = "22222222-2222-2222-2222-222222222201", booking_id = "11111111-1111-1111-1111-111111111101", payment_type = "payment", method = "upi", status = "recorded", amount = "3000.00", reference_code = "UPI-410293847", occurred_at = NowIso }
                }
            });

        if (path == "/api/v1/payments" && method == "POST")
            return Json(new { id = Guid.NewGuid(), booking_id = "11111111-1111-1111-1111-111111111101", payment_type = "payment", method = "upi", status = "recorded", amount = "1500.00", reference_code = "PREVIEW", occurred_at = NowIso }, HttpStatusCode.Created);

        if (path == "/api/v1/guests")
            return Json(new
            {
                items = new object[]
                {
                    new { id = "33333333-3333-3333-3333-333333333301", full_name = "Riya Sharma", phone = "+91 98201 11223", email = "riya@example.com", id_type = "passport", id_reference = "Z4928173", id_masked = false, created_at = NowIso, updated_at = NowIso },
                    new { id = "33333333-3333-3333-3333-333333333302", full_name = "Karthik Nair", phone = "+91 98450 33445", email = "karthik@example.com", id_type = "national_id", id_reference = "XXXX-XXXX-9012", id_masked = true, created_at = NowIso, updated_at = NowIso },
                    new { id = "33333333-3333-3333-3333-333333333303", full_name = "Elena Rostova", phone = "+44 7700 900123", email = "elena@example.com", id_type = "passport", id_reference = "UK882104", id_masked = false, created_at = NowIso, updated_at = NowIso }
                },
                total = 3,
                limit = 50,
                offset = 0
            });

        if (path == "/api/v1/reports/daily")
            return Json(new
            {
                report_date = Today,
                timezone = "Asia/Kolkata",
                check_ins_count = 2,
                check_outs_count = 1,
                total_collected = "17500.00",
                total_refunded = "0.00",
                net_collections = "17500.00",
                collections_by_method = new object[]
                {
                    new { method = "cash", collected = "2500.00", refunded = "0.00", net = "2500.00" },
                    new { method = "upi", collected = "3000.00", refunded = "0.00", net = "3000.00" },
                    new { method = "card", collected = "12000.00", refunded = "0.00", net = "12000.00" }
                }
            });

        if (path == "/api/v1/reports/pending-balances")
            return Json(new { total_outstanding = "25000.00", bookings_count = 3, items = Array.Empty<object>() });

        if (path == "/api/v1/reports/occupancy")
            return Json(new
            {
                from_date = Yesterday,
                to_date = Plus3,
                active_rooms = 6,
                total_room_nights_available = 42,
                total_room_nights_booked = 19,
                occupancy_rate_percent = "45.24",
                bookings_by_status = new Dictionary<string, int> { ["pending"] = 1, ["confirmed"] = 1, ["checked_in"] = 2 }
            });

        if (path == "/api/v1/hotel")
            return Json(new { id = "44444444-4444-4444-4444-444444444401", name = "StayEasy Grand (Demo)", code = "SEGRD", timezone = "Asia/Kolkata", currency_code = "INR", address = "42 MG Road, Bengaluru", contact_phone = "+91 80 4123 4567", contact_email = "desk@stayeasy.local", created_at = NowIso, updated_at = NowIso });
        if (path == "/api/v1/floors")
            return Json(Array.Empty<object>());
        if (path == "/api/v1/room-types")
            return Json(Array.Empty<object>());
        if (path == "/api/v1/rooms")
            return Json(Array.Empty<object>());
        if (path == "/api/v1/staff")
            return JsonRaw($$"""{"items":[{{PreviewUserJson}}],"total":1,"limit":100,"offset":0}""");
        if (path == "/api/v1/audit-logs")
            return Json(new
            {
                items = new object[]
                {
                    new { id = "55555555-5555-5555-5555-555555555501", action = "stay.checked_in", target_type = "booking", target_id = "bk-3", correlation_id = "preview-cid-001", occurred_at = NowIso },
                    new { id = "55555555-5555-5555-5555-555555555502", action = "payment.recorded", target_type = "payment", target_id = "pay-3", correlation_id = "preview-cid-002", occurred_at = NowIso }
                },
                total = 2,
                limit = 50,
                offset = 0
            });

        return Json(new { error = new { code = "not_found", message = $"No preview handler for {method} {path}", correlation_id = "preview-mode" } }, HttpStatusCode.NotFound);
    }

    private static object MakeBooking(string id, string reference, string guestId, string guestName, string source, string status, string checkIn, string checkOut, string rate, string expected) => new
    {
        id,
        booking_reference = reference,
        primary_guest_id = "33333333-3333-3333-3333-333333333301",
        source,
        status,
        check_in_date = checkIn,
        check_out_date = checkOut,
        guest_count = 2,
        agreed_nightly_rate = rate,
        expected_amount = expected,
        created_at = NowIso,
        updated_at = NowIso,
        occupants = new[] { new { id = Guid.NewGuid().ToString(), guest_id = (string?)null, full_name = guestName, is_primary = true } },
        allocations = Array.Empty<object>(),
        stay = (object?)null
    };

    private static object MakeAvailRoom(string number, int floor, string code, string typeName, int cap, string rate, string state, bool free) => new
    {
        room_id = Guid.NewGuid().ToString(),
        room_number = number,
        floor_id = Guid.NewGuid().ToString(),
        floor_number = floor,
        room_type_id = Guid.NewGuid().ToString(),
        room_type_code = code,
        room_type_name = typeName,
        effective_capacity = cap,
        effective_base_rate = rate,
        operational_state = state,
        is_date_available = free
    };

    private static Task<HttpResponseMessage> Json(object payload, HttpStatusCode status = HttpStatusCode.OK) =>
        JsonRaw(JsonSerializer.Serialize(payload), status);

    private static Task<HttpResponseMessage> JsonRaw(string raw, HttpStatusCode status = HttpStatusCode.OK) =>
        Task.FromResult(new HttpResponseMessage(status)
        {
            Content = new StringContent(raw, Encoding.UTF8, "application/json")
        });
}
