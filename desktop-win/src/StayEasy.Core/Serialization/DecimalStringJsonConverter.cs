using System.Globalization;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace StayEasy.Core.Serialization;

/// <summary>
/// Preserves exact decimal precision matching FastAPI's MoneyDecimal validator
/// (serializes as "1234.50" string, never floating-point).
/// </summary>
public sealed class DecimalStringJsonConverter : JsonConverter<decimal>
{
    public override decimal Read(ref Utf8JsonReader reader, Type typeToConvert, JsonSerializerOptions options)
    {
        if (reader.TokenType == JsonTokenType.String)
        {
            var raw = reader.GetString();
            if (decimal.TryParse(raw, NumberStyles.Number, CultureInfo.InvariantCulture, out var parsed))
                return decimal.Round(parsed, 2, MidpointRounding.AwayFromZero);
            throw new JsonException($"Invalid decimal money string: '{raw}'.");
        }
        if (reader.TokenType == JsonTokenType.Number && reader.TryGetDecimal(out var num))
            return decimal.Round(num, 2, MidpointRounding.AwayFromZero);

        throw new JsonException($"Unexpected JSON token {reader.TokenType} for decimal money.");
    }

    public override void Write(Utf8JsonWriter writer, decimal value, JsonSerializerOptions options)
    {
        writer.WriteStringValue(decimal.Round(value, 2, MidpointRounding.AwayFromZero).ToString("0.00", CultureInfo.InvariantCulture));
    }
}

public sealed class NullableDecimalStringJsonConverter : JsonConverter<decimal?>
{
    private static readonly DecimalStringJsonConverter Inner = new();

    public override decimal? Read(ref Utf8JsonReader reader, Type typeToConvert, JsonSerializerOptions options)
    {
        if (reader.TokenType == JsonTokenType.Null)
            return null;
        return Inner.Read(ref reader, typeof(decimal), options);
    }

    public override void Write(Utf8JsonWriter writer, decimal? value, JsonSerializerOptions options)
    {
        if (!value.HasValue)
        {
            writer.WriteNullValue();
            return;
        }
        Inner.Write(writer, value.Value, options);
    }
}

public static class MoneyFormatter
{
    public static string Format(decimal amount, string currency = "INR")
    {
        var rounded = decimal.Round(amount, 2, MidpointRounding.AwayFromZero);
        var isNeg = rounded < 0;
        var abs = Math.Abs(rounded);
        var parts = abs.ToString("0.00", CultureInfo.InvariantCulture).Split('.');
        var whole = parts[0];
        var frac = parts[1];

        var grouped = string.Equals(currency, "INR", StringComparison.OrdinalIgnoreCase)
            ? GroupIndianDigits(whole)
            : GroupWesternDigits(whole);

        var symbol = currency.ToUpperInvariant() switch
        {
            "INR" => "₹",
            "USD" => "$",
            "EUR" => "€",
            "GBP" => "£",
            var code => $"{code} "
        };

        return $"{(isNeg ? "-" : string.Empty)}{symbol}{grouped}.{frac}";
    }

    public static bool TryParsePositive(string? raw, out decimal amount)
    {
        if (!TryParseNonNegative(raw, out amount))
            return false;
        return amount > 0m;
    }

    public static bool TryParseNonNegative(string? raw, out decimal amount)
    {
        amount = 0m;
        if (string.IsNullOrWhiteSpace(raw))
            return false;
        var cleaned = raw.Trim().Replace(",", string.Empty);
        if (!decimal.TryParse(cleaned, NumberStyles.AllowDecimalPoint, CultureInfo.InvariantCulture, out var parsed))
            return false;
        if (parsed < 0m)
            return false;
        amount = decimal.Round(parsed, 2, MidpointRounding.AwayFromZero);
        return true;
    }

    private static string GroupIndianDigits(string digits)
    {
        if (digits.Length <= 3) return digits;
        var lastThree = digits[^3..];
        var prefix = digits[..^3];
        var chunks = new List<string>();
        while (prefix.Length > 2)
        {
            chunks.Add(prefix[^2..]);
            prefix = prefix[..^2];
        }
        if (prefix.Length > 0) chunks.Add(prefix);
        chunks.Reverse();
        return $"{string.Join(",", chunks)},{lastThree}";
    }

    private static string GroupWesternDigits(string digits)
    {
        if (digits.Length <= 3) return digits;
        var chunks = new List<string>();
        var idx = digits.Length;
        while (idx > 3)
        {
            chunks.Add(digits[(idx - 3)..idx]);
            idx -= 3;
        }
        if (idx > 0) chunks.Add(digits[..idx]);
        chunks.Reverse();
        return string.Join(",", chunks);
    }
}
