using Microsoft.Extensions.DependencyInjection;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using StayEasy.Core.Models;
using StayEasy.Core.ViewModels;

namespace StayEasy.Desktop.Views;

public sealed partial class BookingsPage : Page
{
    private readonly BookingsViewModel _vm;

    public BookingsPage()
    {
        InitializeComponent();
        _vm = App.Services.GetRequiredService<BookingsViewModel>();
        BookingsList.ItemsSource = _vm.Bookings;
        Loaded += async (_, _) => await RefreshAsync();
    }

    private async void Search_Click(object sender, RoutedEventArgs e)
    {
        _vm.SearchReference = RefSearchBox.Text;
        if (StatusFilterBox.SelectedItem is ComboBoxItem item && item.Tag is string tag)
            _vm.SelectedStatusFilter = tag;
        await RefreshAsync();
    }

    private async Task RefreshAsync()
    {
        LoadingRing.IsActive = true;
        try
        {
            await _vm.LoadCommand.ExecuteAsync(null);
            SyncBars();
        }
        finally
        {
            LoadingRing.IsActive = false;
        }
    }

    private void BookingsList_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        _vm.SelectedBooking = BookingsList.SelectedItem as BookingResponse;
        UpdateDetailPanel();
    }

    private void UpdateDetailPanel()
    {
        var b = _vm.SelectedBooking;
        if (b is null)
        {
            ActionPanel.Visibility = Visibility.Collapsed;
            SelectedRefText.Text = "Select a booking to view lifecycle actions.";
            SelectedDatesText.Text = string.Empty;
            SelectedStatusText.Text = string.Empty;
            SelectedAmountText.Text = string.Empty;
            return;
        }
        ActionPanel.Visibility = Visibility.Visible;
        SelectedRefText.Text = $"{b.BookingReference} — {b.PrimaryGuestName}";
        SelectedDatesText.Text = $"Stay window: {b.CheckInDate} → {b.CheckOutDate}";
        SelectedStatusText.Text = $"Status: {b.Status} · Source: {b.Source}";
        SelectedAmountText.Text = b.ExpectedAmountFormatted;
    }

    private async void Confirm_Click(object sender, RoutedEventArgs e)
    {
        if (_vm.SelectedBooking is null) return;
        await _vm.ConfirmAsync(_vm.SelectedBooking.Id);
        UpdateDetailPanel();
        SyncBars();
    }

    private async void CheckIn_Click(object sender, RoutedEventArgs e)
    {
        if (_vm.SelectedBooking is null) return;
        await _vm.CheckInAsync(_vm.SelectedBooking.Id);
        UpdateDetailPanel();
        SyncBars();
    }

    private async void CheckOut_Click(object sender, RoutedEventArgs e)
    {
        if (_vm.SelectedBooking is null) return;
        await _vm.CheckOutAsync(_vm.SelectedBooking.Id, overrideBalance: false);
        UpdateDetailPanel();
        SyncBars();
    }

    private async void Cancel_Click(object sender, RoutedEventArgs e)
    {
        if (_vm.SelectedBooking is null) return;
        var reasonBox = new TextBox { Header = "Cancellation reason", PlaceholderText = "Guest requested cancellation..." };
        var dialog = new ContentDialog
        {
            Title = $"Cancel {(_vm.SelectedBooking.BookingReference)}?",
            Content = reasonBox,
            PrimaryButtonText = "Confirm Cancel",
            CloseButtonText = "Keep Booking",
            DefaultButton = ContentDialogButton.Close,
            XamlRoot = XamlRoot
        };
        if (await dialog.ShowAsync() == ContentDialogResult.Primary && reasonBox.Text.Trim().Length >= 2)
        {
            await _vm.CancelAsync(_vm.SelectedBooking.Id, reasonBox.Text.Trim());
            UpdateDetailPanel();
            SyncBars();
        }
    }

    private void SyncBars()
    {
        ErrorBar.Message = _vm.ErrorMessage ?? string.Empty;
        ErrorBar.IsOpen = !string.IsNullOrEmpty(_vm.ErrorMessage);
        SuccessBar.Message = _vm.SuccessMessage ?? string.Empty;
        SuccessBar.IsOpen = !string.IsNullOrEmpty(_vm.SuccessMessage);
    }
}
