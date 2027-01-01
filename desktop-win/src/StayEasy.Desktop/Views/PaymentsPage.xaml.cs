using Microsoft.Extensions.DependencyInjection;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using StayEasy.Core.Models;
using StayEasy.Core.ViewModels;

namespace StayEasy.Desktop.Views;

public sealed partial class PaymentsPage : Page
{
    private readonly PaymentsViewModel _vm;

    public PaymentsPage()
    {
        InitializeComponent();
        _vm = App.Services.GetRequiredService<PaymentsViewModel>();
        BookingPicker.ItemsSource = _vm.Bookings;
        PaymentsList.ItemsSource = _vm.Payments;
        Loaded += async (_, _) => await _vm.LoadBookingsCommand.ExecuteAsync(null);
    }

    private async void RefreshBookings_Click(object sender, RoutedEventArgs e)
    {
        await _vm.LoadBookingsCommand.ExecuteAsync(null);
        SyncUi();
    }

    private async void BookingPicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (BookingPicker.SelectedItem is BookingResponse booking)
        {
            _vm.SelectedBooking = booking;
            await _vm.LoadBalanceAsync(booking.Id);
            SyncUi();
        }
    }

    private async void RecordPayment_Click(object sender, RoutedEventArgs e)
    {
        if (_vm.SelectedBooking is null)
        {
            ErrorBar.Message = "Select a booking first.";
            ErrorBar.IsOpen = true;
            return;
        }
        var method = (MethodBox.SelectedItem as ComboBoxItem)?.Tag as string switch
        {
            "cash" => PaymentMethod.Cash,
            "card" => PaymentMethod.Card,
            _ => PaymentMethod.Upi
        };
        await _vm.RecordPaymentAsync(_vm.SelectedBooking.Id, method, AmountBox.Text, RefBox.Text);
        SyncUi();
    }

    private void SyncUi()
    {
        ExpectedText.Text = _vm.ExpectedAmount;
        PaidText.Text = _vm.TotalPaid;
        RefundedText.Text = _vm.TotalRefunded;
        OutstandingText.Text = _vm.OutstandingBalance;
        ErrorBar.Message = _vm.ErrorMessage ?? string.Empty;
        ErrorBar.IsOpen = !string.IsNullOrEmpty(_vm.ErrorMessage);
        SuccessBar.Message = _vm.SuccessMessage ?? string.Empty;
        SuccessBar.IsOpen = !string.IsNullOrEmpty(_vm.SuccessMessage);
    }
}
