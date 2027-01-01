using System.Text.Json;
using StayEasy.Core.Models;

namespace StayEasy.Core.Services;

public static class BackendUrlValidator
{
    public static (bool Ok, string ValueOrError) Validate(string? rawUrl)
    {
        var trimmed = (rawUrl ?? string.Empty).Trim().TrimEnd('/');
        if (string.IsNullOrEmpty(trimmed))
            return (false, "Backend URL cannot be empty.");

        if (!Uri.TryCreate(trimmed, UriKind.Absolute, out var uri))
            return (false, "Enter a valid URL (e.g., http://127.0.0.1:8000 or https://api.example.com).");

        if (uri.Scheme != Uri.UriSchemeHttp && uri.Scheme != Uri.UriSchemeHttps)
            return (false, "Only http:// and https:// URLs are supported.");

        var isLoopback = uri.IsLoopback
            || string.Equals(uri.Host, "localhost", StringComparison.OrdinalIgnoreCase)
            || uri.Host is "127.0.0.1" or "::1";

        if (uri.Scheme == Uri.UriSchemeHttp && !isLoopback)
            return (false, "Remote backend URLs must use https:// (http:// is allowed only for localhost/127.0.0.1).");

        return (true, trimmed);
    }
}

public sealed class AppSettings
{
    public string ApiBaseUrl { get; set; } = "http://127.0.0.1:8000";
    public AppThemeMode Theme { get; set; } = AppThemeMode.Light;
}

public interface ISettingsStore
{
    AppSettings Load();
    void Save(AppSettings settings);
}

public sealed class JsonSettingsStore : ISettingsStore
{
    private readonly string _filePath;
    private AppSettings? _cached;

    public JsonSettingsStore(string? baseDirectory = null)
    {
        var dir = baseDirectory ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "StayEasy"
        );
        Directory.CreateDirectory(dir);
        _filePath = Path.Combine(dir, "settings.json");
    }

    public AppSettings Load()
    {
        if (_cached is not null) return _cached;
        try
        {
            if (File.Exists(_filePath))
            {
                var raw = File.ReadAllText(_filePath);
                var parsed = JsonSerializer.Deserialize<AppSettings>(raw);
                if (parsed is not null)
                {
                    var (ok, normalized) = BackendUrlValidator.Validate(parsed.ApiBaseUrl);
                    parsed.ApiBaseUrl = ok ? normalized : "http://127.0.0.1:8000";
                    _cached = parsed;
                    return _cached;
                }
            }
        }
        catch
        {
            // Fall back safely to defaults on unreadable config.
        }
        _cached = new AppSettings();
        return _cached;
    }

    public void Save(AppSettings settings)
    {
        _cached = settings;
        var json = JsonSerializer.Serialize(settings, new JsonSerializerOptions { WriteIndented = true });
        File.WriteAllText(_filePath, json);
    }
}
