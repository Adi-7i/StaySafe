using System.Net;
using System.Text;
using System.Text.Json;
using StayEasy.Core.Models;
using StayEasy.Core.Serialization;
using StayEasy.Core.Services;
using Xunit;

namespace StayEasy.Tests;

public sealed class DecimalMoneyTests
{
    [Fact]
    public void Converter_SerializesDecimalAsExactTwoPlaceString()
    {
        var dto = new PaymentCreate(Guid.NewGuid(), PaymentMethod.Upi, 1500.5m, "UTR123");
        var json = JsonSerializer.Serialize(dto, StayEasyApiClient.JsonOptions);
        Assert.Contains("\"amount\":\"1500.50\"", json);
    }

    [Fact]
    public void Converter_ReadsDecimalFromStringOrNumber()
    {
        var fromString = JsonSerializer.Deserialize<PaymentCreate>(
            """{"booking_id":"11111111-1111-1111-1111-111111111111","method":"cash","amount":"2500.75"}""",
            StayEasyApiClient.JsonOptions
        );
        Assert.Equal(2500.75m, fromString!.Amount);
    }

    [Fact]
    public void Formatter_GroupsInrAndUsdProperly()
    {
        Assert.Equal("₹1,25,000.50", MoneyFormatter.Format(125000.50m, "INR"));
        Assert.Equal("-₹500.25", MoneyFormatter.Format(-500.25m, "INR"));
        Assert.Equal("$125,000.50", MoneyFormatter.Format(125000.50m, "USD"));
    }

    [Fact]
    public void TryParsePositive_RejectsZeroNegativeAndText()
    {
        Assert.True(MoneyFormatter.TryParsePositive("1,500.5", out var ok));
        Assert.Equal(1500.50m, ok);
        Assert.False(MoneyFormatter.TryParsePositive("0", out _));
        Assert.False(MoneyFormatter.TryParsePositive("-10.00", out _));
        Assert.False(MoneyFormatter.TryParsePositive("abc", out _));
    }
}

public sealed class BackendUrlValidatorTests
{
    [Theory]
    [InlineData("http://127.0.0.1:8000/", "http://127.0.0.1:8000")]
    [InlineData("http://localhost:8000", "http://localhost:8000")]
    [InlineData("https://pms.example.com/", "https://pms.example.com")]
    public void Validate_AcceptsSafeUrls(string input, string expected)
    {
        var (ok, value) = BackendUrlValidator.Validate(input);
        Assert.True(ok);
        Assert.Equal(expected, value);
    }

    [Theory]
    [InlineData("")]
    [InlineData("http://pms.example.com")]
    [InlineData("ftp://127.0.0.1:21")]
    public void Validate_RejectsUnsafeOrInvalidUrls(string input)
    {
        var (ok, _) = BackendUrlValidator.Validate(input);
        Assert.False(ok);
    }
}

public sealed class ApiClientTests
{
    private sealed class FakeHandler(Func<HttpRequestMessage, HttpResponseMessage> responder) : HttpMessageHandler
    {
        public HttpRequestMessage? LastRequest { get; private set; }

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            LastRequest = request;
            return Task.FromResult(responder(request));
        }
    }

    private sealed class MemorySettings : ISettingsStore
    {
        private AppSettings _s = new() { ApiBaseUrl = "http://127.0.0.1:8000" };
        public AppSettings Load() => _s;
        public void Save(AppSettings settings) => _s = settings;
    }

    private sealed class MemorySession : ISessionStore
    {
        public string? Token { get; set; }
        public bool HasToken => !string.IsNullOrEmpty(Token);
        public string? GetToken() => Token;
        public void SetToken(string token) => Token = token;
        public void ClearToken() => Token = null;
    }

    [Fact]
    public async Task RecordPayment_SendsBearerIdempotencyAndDetectsReplay()
    {
        var handler = new FakeHandler(_ =>
        {
            var resp = new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent(
                    """{"id":"11111111-1111-1111-1111-111111111111","booking_id":"22222222-2222-2222-2222-222222222222","payment_type":"payment","method":"upi","status":"recorded","amount":"1000.00","occurred_at":"2026-12-30T10:00:00Z"}""",
                    Encoding.UTF8,
                    "application/json"
                )
            };
            resp.Headers.Add("X-Idempotency-Replayed", "true");
            return resp;
        });

        var session = new MemorySession { Token = "tok_123" };
        var client = new StayEasyApiClient(new HttpClient(handler), new MemorySettings(), session);

        var res = await client.RecordPaymentAsync(
            new PaymentCreate(Guid.Parse("22222222-2222-2222-2222-222222222222"), PaymentMethod.Upi, 1000.00m),
            "idem-key-1"
        );

        Assert.True(res.Replayed);
        Assert.Equal("tok_123", handler.LastRequest!.Headers.Authorization!.Parameter);
        Assert.Equal("idem-key-1", handler.LastRequest.Headers.GetValues("Idempotency-Key").Single());
        Assert.True(handler.LastRequest.Headers.Contains("X-Correlation-ID"));
    }

    [Fact]
    public async Task Unauthorized_ClearsSessionAndRaisesSessionExpired()
    {
        var handler = new FakeHandler(_ => new HttpResponseMessage(HttpStatusCode.Unauthorized)
        {
            Content = new StringContent(
                """{"error":{"code":"invalid_session","message":"Session expired.","correlation_id":"cid-99"}}""",
                Encoding.UTF8,
                "application/json"
            )
        });

        var session = new MemorySession { Token = "stale_token" };
        var client = new StayEasyApiClient(new HttpClient(handler), new MemorySettings(), session);
        var expired = false;
        client.SessionExpired += () => expired = true;

        var ex = await Assert.ThrowsAsync<ApiException>(() => client.GetMeAsync());
        Assert.Equal("invalid_session", ex.Detail.Code);
        Assert.Equal("cid-99", ex.Detail.CorrelationId);
        Assert.False(session.HasToken);
        Assert.True(expired);
    }
}
