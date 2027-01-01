using System.Collections.ObjectModel;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using StayEasy.Core.Models;
using StayEasy.Core.Services;

namespace StayEasy.Core.ViewModels;

public sealed partial class DashboardViewModel : ObservableObject
{
    private readonly StayEasyApiClient _api;
    private readonly AuthState _auth;

    [ObservableProperty] private bool _isLoading;
    [ObservableProperty] private string? _errorMessage;
    [ObservableProperty] private string _hotelDate = "—";
    [ObservableProperty] private string _occupiedTonight = "—";
    [ObservableProperty] private string _arrivalsToday = "—";
    [ObservableProperty] private string _departuresToday = "—";
    [ObservableProperty] private string _unallocatedReady = "—";
    [ObservableProperty] private string _readyCount = "—";
    [ObservableProperty] private string _cleaningCount = "—";
    [ObservableProperty] private string _maintenanceCount = "—";
    [ObservableProperty] private string _inactiveCount = "—";

    public ObservableCollection<BookingResponse> Arrivals { get; } = [];
    public ObservableCollection<BookingResponse> Departures { get; } = [];

    public DashboardViewModel(StayEasyApiClient api, AuthState auth)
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
            if (_auth.HasPermission(Permissions.DashboardView))
            {
                var summary = await _api.GetDashboardSummaryAsync();
                HotelDate = $"Hotel date: {summary.HotelDate}";
                OccupiedTonight = summary.OccupiedTonight.ToString();
                ArrivalsToday = summary.ReservedArrivalsToday.ToString();
                DeparturesToday = summary.ExpectedDeparturesToday.ToString();
                UnallocatedReady = summary.UnallocatedReadyRooms.ToString();
                ReadyCount = summary.OperationalReady.ToString();
                CleaningCount = summary.OperationalCleaning.ToString();
                MaintenanceCount = summary.OperationalMaintenance.ToString();
                InactiveCount = summary.InactiveRooms.ToString();
            }

            if (_auth.HasPermission(Permissions.BookingsView))
            {
                var arr = await _api.ListArrivalsAsync();
                Arrivals.Clear();
                foreach (var item in arr) Arrivals.Add(item);

                var dep = await _api.ListDeparturesAsync();
                Departures.Clear();
                foreach (var item in dep) Departures.Add(item);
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
}
