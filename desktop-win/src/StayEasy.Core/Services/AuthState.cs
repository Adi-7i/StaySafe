using StayEasy.Core.Models;

namespace StayEasy.Core.Services;

public sealed class AuthState
{
    private readonly StayEasyApiClient _api;
    private readonly ISessionStore _sessions;
    private HashSet<string> _permissions = [];

    public StaffUserResponse? CurrentUser { get; private set; }
    public event Action? StateChanged;

    public AuthState(StayEasyApiClient api, ISessionStore sessions)
    {
        _api = api;
        _sessions = sessions;
        _api.SessionExpired += () => SetUser(null);
    }

    public bool HasPermission(string permission) => _permissions.Contains(permission);
    public bool HasAnyPermission(params string[] permissions) => permissions.Any(p => _permissions.Contains(p));

    public async Task<bool> TryRestoreSessionAsync(CancellationToken ct = default)
    {
        if (!_sessions.HasToken)
            return false;
        try
        {
            var me = await _api.GetMeAsync(ct);
            SetUser(me);
            return true;
        }
        catch
        {
            _sessions.ClearToken();
            SetUser(null);
            return false;
        }
    }

    public async Task LoginAsync(string email, string password, CancellationToken ct = default)
    {
        var res = await _api.LoginAsync(email, password, ct);
        SetUser(res.User);
    }

    public async Task LogoutAsync(CancellationToken ct = default)
    {
        try
        {
            await _api.LogoutAsync(ct);
        }
        catch
        {
            _sessions.ClearToken();
        }
        finally
        {
            SetUser(null);
        }
    }

    private void SetUser(StaffUserResponse? user)
    {
        CurrentUser = user;
        _permissions = user is null ? [] : [.. user.EffectivePermissions];
        StateChanged?.Invoke();
    }
}
