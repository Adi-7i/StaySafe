using System.Collections.ObjectModel;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using StayEasy.Core.Models;
using StayEasy.Core.Services;

namespace StayEasy.Core.ViewModels;

public sealed partial class AvailabilityViewModel : ObservableObject
{
    private readonly StayEasyApiClient _api;

    [ObservableProperty] private DateTimeOffset _checkInDate = DateTimeOffset.Now;
    [ObservableProperty] private DateTimeOffset _checkOutDate = DateTimeOffset.Now.AddDays(1);
    [ObservableProperty] private bool _onlyReady;
    [ObservableProperty] private bool _isLoading;
    [ObservableProperty] private string? _errorMessage;
    [ObservableProperty] private string _summaryText = string.Empty;

    public ObservableCollection<AvailableRoomItem> Rooms { get; } = [];

    public AvailabilityViewModel(StayEasyApiClient api) => _api = api;

    [RelayCommand]
    public async Task LoadAsync()
    {
        var cIn = CheckInDate.ToString("yyyy-MM-dd");
        var cOut = CheckOutDate.ToString("yyyy-MM-dd");
        if (string.Compare(cOut, cIn, StringComparison.Ordinal) <= 0)
        {
            ErrorMessage = "Check-out date must be strictly after check-in date.";
            return;
        }

        IsLoading = true;
        ErrorMessage = null;
        try
        {
            var res = await _api.CheckAvailabilityAsync(cIn, cOut, onlyReady: OnlyReady);
            Rooms.Clear();
            foreach (var r in res.Rooms) Rooms.Add(r);
            SummaryText = $"{res.AvailableCount} date-available of {res.TotalActiveRooms} active rooms [{res.CheckInDate}, {res.CheckOutDate})";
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

    public async Task<bool> UpdateRoomStateAsync(Guid roomId, OperationalState state, string? notes)
    {
        ErrorMessage = null;
        try
        {
            await _api.UpdateRoomStateAsync(roomId, new RoomStateUpdate(state, string.IsNullOrWhiteSpace(notes) ? null : notes.Trim()));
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
