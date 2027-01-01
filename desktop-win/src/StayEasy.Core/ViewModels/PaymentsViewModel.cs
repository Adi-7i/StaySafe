using System.Collections.ObjectModel;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using StayEasy.Core.Models;
using StayEasy.Core.Serialization;
using StayEasy.Core.Services;

namespace StayEasy.Core.ViewModels;

public sealed partial class PaymentsViewModel : ObservableObject
{
    private readonly StayEasyApiClient _api;

    [ObservableProperty] private BookingResponse? _selectedBooking;
    [ObservableProperty] private string _expectedAmount = "—";
    [ObservableProperty] private string _totalPaid = "—";
    [ObservableProperty] private string _totalRefunded = "—";
    [ObservableProperty] private string _outstandingBalance = "—";
    [ObservableProperty] private bool _isLoading;
    [ObservableProperty] private bool _replayedNotice;
    [ObservableProperty] private string? _errorMessage;
    [ObservableProperty] private string? _successMessage;

    public ObservableCollection<BookingResponse> Bookings { get; } = [];
    public ObservableCollection<PaymentResponse> Payments { get; } = [];

    public PaymentsViewModel(StayEasyApiClient api) => _api = api;

    [RelayCommand]
    public async Task LoadBookingsAsync()
    {
        IsLoading = true;
        ErrorMessage = null;
        try
        {
            var res = await _api.ListBookingsAsync(limit: 100);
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

    public async Task LoadBalanceAsync(Guid bookingId)
    {
        IsLoading = true;
        ErrorMessage = null;
        try
        {
            var bal = await _api.GetBookingBalanceAsync(bookingId);
            ExpectedAmount = MoneyFormatter.Format(bal.ExpectedAmount);
            TotalPaid = MoneyFormatter.Format(bal.TotalPaid);
            TotalRefunded = MoneyFormatter.Format(bal.TotalRefunded);
            OutstandingBalance = MoneyFormatter.Format(bal.OutstandingBalance);
            Payments.Clear();
            foreach (var p in bal.Payments) Payments.Add(p);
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

    public async Task<bool> RecordPaymentAsync(Guid bookingId, PaymentMethod method, string rawAmount, string? refCode, string? idempotencyKey = null)
    {
        ErrorMessage = null;
        SuccessMessage = null;
        ReplayedNotice = false;

        if (!MoneyFormatter.TryParsePositive(rawAmount, out var amount))
        {
            ErrorMessage = "Enter a valid positive decimal amount (e.g., 1500.00).";
            return false;
        }

        var key = idempotencyKey ?? Guid.NewGuid().ToString();
        try
        {
            var res = await _api.RecordPaymentAsync(new PaymentCreate(bookingId, method, amount, string.IsNullOrWhiteSpace(refCode) ? null : refCode.Trim()), key);
            ReplayedNotice = res.Replayed;
            SuccessMessage = res.Replayed
                ? "Idempotent replay detected: returned original transaction."
                : $"Recorded {MoneyFormatter.Format(res.Data.Amount)} via {res.Data.Method}.";
            await LoadBalanceAsync(bookingId);
            return true;
        }
        catch (ApiException ex)
        {
            ErrorMessage = ex.FriendlyMessage;
            return false;
        }
    }
}
