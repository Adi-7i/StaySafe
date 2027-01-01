using StayEasy.Core.Models;

namespace StayEasy.Core.Services;

public sealed class ApiException : Exception
{
    public int StatusCode { get; }
    public ErrorDetail Detail { get; }

    public ApiException(int statusCode, ErrorDetail detail)
        : base(detail.Message)
    {
        StatusCode = statusCode;
        Detail = detail;
    }

    public string FriendlyMessage =>
        string.IsNullOrWhiteSpace(Detail.CorrelationId)
            ? Detail.Message
            : $"{Detail.Message} (Correlation ID: {Detail.CorrelationId})";
}
