using System.Security.Cryptography;
using System.Text;

namespace StayEasy.Core.Services;

public interface ISessionStore
{
    string? GetToken();
    void SetToken(string token);
    void ClearToken();
    bool HasToken { get; }
}

/// <summary>
/// Encrypts the opaque StayEasy bearer token using Windows DPAPI (CurrentUser scope).
/// Falls back to in-memory storage on non-Windows hosts (e.g. unit tests).
/// </summary>
public sealed class DpapiSessionStore : ISessionStore
{
    private readonly string _filePath;
    private string? _inMemoryToken;

    public DpapiSessionStore(string? baseDirectory = null)
    {
        var dir = baseDirectory ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "StayEasy"
        );
        Directory.CreateDirectory(dir);
        _filePath = Path.Combine(dir, "session.dat");
    }

    public bool HasToken => !string.IsNullOrEmpty(GetToken());

    public string? GetToken()
    {
        if (!string.IsNullOrEmpty(_inMemoryToken))
            return _inMemoryToken;

        if (!OperatingSystem.IsWindows() || !File.Exists(_filePath))
            return null;

        try
        {
            var encrypted = File.ReadAllBytes(_filePath);
            var decrypted = ProtectedData.Unprotect(encrypted, null, DataProtectionScope.CurrentUser);
            _inMemoryToken = Encoding.UTF8.GetString(decrypted);
            return _inMemoryToken;
        }
        catch
        {
            ClearToken();
            return null;
        }
    }

    public void SetToken(string token)
    {
        _inMemoryToken = token;
        if (!OperatingSystem.IsWindows())
            return;

        var raw = Encoding.UTF8.GetBytes(token);
        var encrypted = ProtectedData.Protect(raw, null, DataProtectionScope.CurrentUser);
        File.WriteAllBytes(_filePath, encrypted);
    }

    public void ClearToken()
    {
        _inMemoryToken = null;
        try
        {
            if (File.Exists(_filePath))
                File.Delete(_filePath);
        }
        catch
        {
            // Best-effort cleanup.
        }
    }
}
