using System.Collections.ObjectModel;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using StayEasy.Core.Models;
using StayEasy.Core.Services;

namespace StayEasy.Core.ViewModels;

public sealed partial class AdminViewModel : ObservableObject
{
    private readonly StayEasyApiClient _api;
    private readonly AuthState _auth;

    [ObservableProperty] private string _auditActionFilter = string.Empty;
    [ObservableProperty] private string _auditTargetFilter = string.Empty;
    [ObservableProperty] private bool _isLoading;
    [ObservableProperty] private string? _errorMessage;
    [ObservableProperty] private string? _successMessage;

    public ObservableCollection<StaffUserResponse> Staff { get; } = [];
    public ObservableCollection<AuditLogResponse> AuditLogs { get; } = [];

    public AdminViewModel(StayEasyApiClient api, AuthState auth)
    {
        _api = api;
        _auth = auth;
    }

    [RelayCommand]
    public async Task LoadAsync()
    {
        IsLoading = true;
        ErrorMessage = null;
        try
        {
            if (_auth.HasPermission(Permissions.AccountsView))
            {
                var staff = await _api.ListStaffAsync(100);
                Staff.Clear();
                foreach (var u in staff.Items) Staff.Add(u);
            }
            if (_auth.HasPermission(Permissions.AuditView))
            {
                var logs = await _api.ListAuditLogsAsync(
                    action: string.IsNullOrWhiteSpace(AuditActionFilter) ? null : AuditActionFilter.Trim(),
                    targetType: string.IsNullOrWhiteSpace(AuditTargetFilter) ? null : AuditTargetFilter.Trim(),
                    limit: 50
                );
                AuditLogs.Clear();
                foreach (var log in logs.Items) AuditLogs.Add(log);
            }
        }
        catch (ApiException ex)
        {
            ErrorMessage = ex.FriendlyMessage;
        }
        finally
        {
            IsLoading = false;
        }
    }

    public async Task<bool> ToggleActiveAsync(StaffUserResponse user)
    {
        ErrorMessage = null;
        SuccessMessage = null;
        try
        {
            await _api.UpdateStaffAsync(user.Id, new StaffUserUpdate(IsActive: !user.IsActive));
            SuccessMessage = user.IsActive ? $"Disabled {user.Email}." : $"Enabled {user.Email}.";
            await LoadAsync();
            return true;
        }
        catch (ApiException ex)
        {
            ErrorMessage = ex.FriendlyMessage;
            return false;
        }
    }
}
