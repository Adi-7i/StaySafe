using System.Collections.ObjectModel;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using StayEasy.Core.Models;
using StayEasy.Core.Services;

namespace StayEasy.Core.ViewModels;

public sealed partial class BookingsViewModel : ObservableObject
{
    private readonly StayEasyApiClient _api;

    [ObservableProperty] private string _searchReference = string.Empty;
    [ObservableProperty] private string _selectedStatusFilter = "all";
    [ObservableProperty] private bool _isLoading;
    [ObservableProperty] private string? _errorMessage;
    [ObservableProperty] private string? _successMessage;
    [ObservableProperty] private BookingResponse? _selectedBooking;

    public ObservableCollection<BookingResponse> Bookings { get; } = [];
    public ObservableCollection<GuestResponse> Guests { get; } = [];
    public ObservableCollection<RoomResponse> ActiveRooms { get; } = [];

    public BookingsViewModel(StayEasyApiClient api) => _api = api;

    [RelayCommand]
    public async Task LoadAsync()
    {
        IsLoading = true;
        ErrorMessage = null;
        try
        {
            var status = SelectedStatusFilter == "all" ? null : SelectedStatusFilter;
            var res = await _api.ListBookingsAsync(
                status: status,
                reference: string.IsNullOrWhiteSpace(SearchReference) ? null : SearchReference.Trim(),
                limit: 50
            );
            Bookings.Clear();
            foreach (var b in res.Items) Bookings.Add(b);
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

    public async Task LoadPickersAsync()
    {
        try
        {
            var guests = await _api.ListGuestsAsync(limit: 100);
            Guests.Clear();
            foreach (var g in guests.Items) Guests.Add(g);

            var rooms = await _api.ListRoomsAsync(isActive: true);
            ActiveRooms.Clear();
            foreach (var r in rooms) ActiveRooms.Add(r);
        }
        catch (ApiException ex)
        {
            ErrorMessage = ex.FriendlyMessage;
        }
    }

    public async Task<bool> CreateBookingAsync(BookingCreate body)
    {
        ErrorMessage = null;
        SuccessMessage = null;
        try
        {
            var created = await _api.CreateBookingAsync(body);
            SuccessMessage = $"Created booking {created.BookingReference}.";
            await LoadAsync();
            SelectedBooking = created;
            return true;
        }
        catch (ApiException ex)
        {
            ErrorMessage = ex.FriendlyMessage;
            return false;
        }
    }

    public async Task<bool> ConfirmAsync(Guid id) => await RunActionAsync(() => _api.ConfirmBookingAsync(id), "Booking confirmed.");
    public async Task<bool> CheckInAsync(Guid id) => await RunActionAsync(() => _api.CheckInAsync(id), "Guest checked in.");
    public async Task<bool> CheckOutAsync(Guid id, bool overrideBalance, string? notes = null) =>
        await RunActionAsync(() => _api.CheckOutAsync(id, notes, overrideBalance), "Guest checked out; room moved to cleaning.");
    public async Task<bool> CancelAsync(Guid id, string reason) =>
        await RunActionAsync(() => _api.CancelBookingAsync(id, reason), "Booking cancelled.");

    private async Task<bool> RunActionAsync(Func<Task<BookingResponse>> action, string okText)
    {
        ErrorMessage = null;
        SuccessMessage = null;
        try
        {
            var updated = await action();
            SelectedBooking = updated;
            SuccessMessage = okText;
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
