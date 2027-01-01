using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using StayEasy.Core.Services;

namespace StayEasy.Core.ViewModels;

public sealed partial class LoginViewModel : ObservableObject
{
    private readonly AuthState _auth;
    private readonly StayEasyApiClient _api;
    private readonly ISettingsStore _settings;

    [ObservableProperty] private string _email = string.Empty;
    [ObservableProperty] private string _password = string.Empty;
    [ObservableProperty] private string _serverUrl;
    [ObservableProperty] private bool _isBusy;
    [ObservableProperty] private bool _isCheckingServer;
    [ObservableProperty] private string? _errorMessage;
    [ObservableProperty] private string? _serverStatusMessage;
    [ObservableProperty] private bool _serverStatusOk;

    public event Action? LoginSucceeded;

    public LoginViewModel(AuthState auth, StayEasyApiClient api, ISettingsStore settings)
    {
        _auth = auth;
        _api = api;
        _settings = settings;
        _serverUrl = _settings.Load().ApiBaseUrl;
    }

    [RelayCommand]
    private async Task SignInAsync()
    {
        ErrorMessage = null;
        if (string.IsNullOrWhiteSpace(Email) || string.IsNullOrEmpty(Password))
        {
            ErrorMessage = "Enter both email address and password.";
            return;
        }

        IsBusy = true;
        try
        {
            await _auth.LoginAsync(Email.Trim(), Password);
            Password = string.Empty;
            LoginSucceeded?.Invoke();
        }
        catch (ApiException ex)
        {
            ErrorMessage = ex.FriendlyMessage;
        }
        catch (Exception ex)
        {
            ErrorMessage = ex.Message;
        }
        finally
        {
            IsBusy = false;
        }
    }

    [RelayCommand]
    private async Task SaveAndTestServerAsync()
    {
        ServerStatusMessage = null;
        var (ok, valueOrError) = BackendUrlValidator.Validate(ServerUrl);
        if (!ok)
        {
            ServerStatusOk = false;
            ServerStatusMessage = valueOrError;
            return;
        }

        var current = _settings.Load();
        current.ApiBaseUrl = valueOrError;
        _settings.Save(current);
        ServerUrl = valueOrError;

        IsCheckingServer = true;
        try
        {
            await _api.GetLivenessAsync();
            try
            {
                var ready = await _api.GetReadinessAsync();
                ServerStatusOk = ready.Status == "ok";
                ServerStatusMessage = ready.Status == "ok"
                    ? "API live & database ready."
                    : $"API live ({ready.Detail})";
            }
            catch
            {
                ServerStatusOk = false;
                ServerStatusMessage = "API is live, but database readiness returned 503 (unconfigured or offline).";
            }
        }
        catch (ApiException ex)
        {
            ServerStatusOk = false;
            ServerStatusMessage = ex.Message;
        }
        finally
        {
            IsCheckingServer = false;
        }
    }
}
