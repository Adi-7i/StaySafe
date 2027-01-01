using System.Collections.ObjectModel;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using StayEasy.Core.Models;
using StayEasy.Core.Services;

namespace StayEasy.Core.ViewModels;

public sealed partial class HotelSettingsViewModel : ObservableObject
{
    private readonly StayEasyApiClient _api;

    [ObservableProperty] private string _hotelName = string.Empty;
    [ObservableProperty] private string _hotelCode = string.Empty;
    [ObservableProperty] private string _timezone = "UTC";
    [ObservableProperty] private string _currencyCode = "INR";
    [ObservableProperty] private string _address = string.Empty;
    [ObservableProperty] private string _contactPhone = string.Empty;
    [ObservableProperty] private string _contactEmail = string.Empty;
    [ObservableProperty] private bool _isLoading;
    [ObservableProperty] private string? _errorMessage;
    [ObservableProperty] private string? _successMessage;

    public ObservableCollection<FloorResponse> Floors { get; } = [];
    public ObservableCollection<RoomTypeResponse> RoomTypes { get; } = [];
    public ObservableCollection<RoomResponse> Rooms { get; } = [];

    public HotelSettingsViewModel(StayEasyApiClient api) => _api = api;

    [RelayCommand]
    public async Task LoadAsync()
    {
        IsLoading = true;
        ErrorMessage = null;
        try
        {
            try
            {
                var h = await _api.GetHotelAsync();
                HotelName = h.Name;
                HotelCode = h.Code;
                Timezone = h.Timezone;
                CurrencyCode = h.CurrencyCode;
                Address = h.Address ?? string.Empty;
                ContactPhone = h.ContactPhone ?? string.Empty;
                ContactEmail = h.ContactEmail ?? string.Empty;
            }
            catch (ApiException ex) when (ex.StatusCode == 404)
            {
                // Hotel not configured yet.
            }

            var floors = await _api.ListFloorsAsync(true);
            Floors.Clear();
            foreach (var f in floors) Floors.Add(f);

            var rts = await _api.ListRoomTypesAsync(true);
            RoomTypes.Clear();
            foreach (var rt in rts) RoomTypes.Add(rt);

            var rooms = await _api.ListRoomsAsync();
            Rooms.Clear();
            foreach (var r in rooms) Rooms.Add(r);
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

    [RelayCommand]
    private async Task SaveHotelAsync()
    {
        ErrorMessage = null;
        SuccessMessage = null;
        try
        {
            await _api.UpsertHotelAsync(new HotelUpsert(
                HotelName.Trim(),
                HotelCode.Trim().ToUpperInvariant(),
                Timezone.Trim(),
                CurrencyCode.Trim().ToUpperInvariant(),
                string.IsNullOrWhiteSpace(Address) ? null : Address.Trim(),
                string.IsNullOrWhiteSpace(ContactPhone) ? null : ContactPhone.Trim(),
                string.IsNullOrWhiteSpace(ContactEmail) ? null : ContactEmail.Trim()
            ));
            SuccessMessage = "Hotel profile saved.";
            await LoadAsync();
        }
        catch (ApiException ex)
        {
            ErrorMessage = ex.FriendlyMessage;
        }
    }
}
