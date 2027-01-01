using System.Collections.ObjectModel;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using StayEasy.Core.Models;
using StayEasy.Core.Services;

namespace StayEasy.Core.ViewModels;

public sealed partial class GuestsViewModel : ObservableObject
{
    private readonly StayEasyApiClient _api;

    [ObservableProperty] private string _searchQuery = string.Empty;
    [ObservableProperty] private bool _isLoading;
    [ObservableProperty] private string? _errorMessage;
    [ObservableProperty] private string? _successMessage;

    public ObservableCollection<GuestResponse> Guests { get; } = [];

    public GuestsViewModel(StayEasyApiClient api) => _api = api;

    [RelayCommand]
    public async Task LoadAsync()
    {
        IsLoading = true;
        ErrorMessage = null;
        try
        {
            var res = await _api.ListGuestsAsync(string.IsNullOrWhiteSpace(SearchQuery) ? null : SearchQuery.Trim(), limit: 50);
            Guests.Clear();
            foreach (var g in res.Items) Guests.Add(g);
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

    public async Task<bool> CreateGuestAsync(GuestCreate body)
    {
        ErrorMessage = null;
        SuccessMessage = null;
        try
        {
            var created = await _api.CreateGuestAsync(body);
            SuccessMessage = $"Saved guest profile: {created.FullName}.";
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
