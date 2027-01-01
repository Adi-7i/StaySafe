using Microsoft.Extensions.DependencyInjection;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using StayEasy.Core.ViewModels;

namespace StayEasy.Desktop.Views;

public sealed partial class HotelSettingsPage : Page
{
    private readonly HotelSettingsViewModel _vm;

    public HotelSettingsPage()
    {
        InitializeComponent();
        _vm = App.Services.GetRequiredService<HotelSettingsViewModel>();
        Loaded += async (_, _) => await LoadAsync();
    }

    private async Task LoadAsync()
    {
        await _vm.LoadCommand.ExecuteAsync(null);
        NameBox.Text = _vm.HotelName;
        CodeBox.Text = _vm.HotelCode;
        TimezoneBox.Text = _vm.Timezone;
        CurrencyBox.Text = _vm.CurrencyCode;
        PhoneBox.Text = _vm.ContactPhone;
        EmailBox.Text = _vm.ContactEmail;
        AddressBox.Text = _vm.Address;
        InventoryText.Text = $"{_vm.Floors.Count} floors · {_vm.RoomTypes.Count} room types · {_vm.Rooms.Count} rooms";
        SyncBars();
    }

    private async void Save_Click(object sender, RoutedEventArgs e)
    {
        _vm.HotelName = NameBox.Text;
        _vm.HotelCode = CodeBox.Text;
        _vm.Timezone = TimezoneBox.Text;
        _vm.CurrencyCode = CurrencyBox.Text;
        _vm.ContactPhone = PhoneBox.Text;
        _vm.ContactEmail = EmailBox.Text;
        _vm.Address = AddressBox.Text;
        await _vm.SaveHotelCommand.ExecuteAsync(null);
        SyncBars();
    }

    private void SyncBars()
    {
        ErrorBar.Message = _vm.ErrorMessage ?? string.Empty;
        ErrorBar.IsOpen = !string.IsNullOrEmpty(_vm.ErrorMessage);
        SuccessBar.Message = _vm.SuccessMessage ?? string.Empty;
        SuccessBar.IsOpen = !string.IsNullOrEmpty(_vm.SuccessMessage);
    }
}
