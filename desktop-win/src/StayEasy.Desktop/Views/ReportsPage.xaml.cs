using Microsoft.Extensions.DependencyInjection;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using StayEasy.Core.Models;
using StayEasy.Core.Serialization;
using StayEasy.Core.ViewModels;
using StayEasy.Desktop.Controls.Charts;
using Windows.UI;

namespace StayEasy.Desktop.Views;

public sealed partial class ReportsPage : Page
{
    private readonly ReportsViewModel _vm;

    public ReportsPage()
    {
        InitializeComponent();
        _vm = App.Services.GetRequiredService<ReportsViewModel>();
        ReportDatePicker.Date = _vm.ReportDate;
        OccFromPicker.Date = _vm.OccFrom;
        OccToPicker.Date = _vm.OccTo;
        Loaded += async (_, _) => await LoadAsync();
    }

    private async void Load_Click(object sender, RoutedEventArgs e)
    {
        _vm.ReportDate = ReportDatePicker.Date;
        _vm.OccFrom = OccFromPicker.Date;
        _vm.OccTo = OccToPicker.Date;
        await LoadAsync();
    }

    private async Task LoadAsync()
    {
        await _vm.LoadAllCommand.ExecuteAsync(null);
        CheckInsText.Text = _vm.CheckInsCount;
        CheckOutsText.Text = _vm.CheckOutsCount;
        CollectedText.Text = _vm.TotalCollected;
        NetText.Text = _vm.NetCollections;
        OccupancyText.Text = _vm.OccupancyRate;
        BookedText.Text = _vm.NightsBooked;
        OutstandingText.Text = _vm.TotalOutstanding;
        UnpaidCountText.Text = _vm.PendingBookingsCount;

        var segs = _vm.CollectionsByMethod.Select(r => new SegmentedBarItem(
            r.Method.ToString().ToUpperInvariant(),
            (double)Math.Max(0m, r.Net),
            r.Method switch
            {
                PaymentMethod.Upi => Color.FromArgb(255, 37, 99, 235),
                PaymentMethod.Cash => Color.FromArgb(255, 22, 163, 74),
                _ => Color.FromArgb(255, 245, 158, 11)
            },
            MoneyFormatter.Format(r.Net)
        )).ToList();
        CollectionsBar.SetSegments(segs);

        double.TryParse(_vm.NightsBooked, out var booked);
        double.TryParse(_vm.NightsAvailable, out var avail);
        OccGauge.SetValue(booked, avail, "Occupancy", $"{booked:0} / {avail:0} room-nights");

        ErrorBar.Message = _vm.ErrorMessage ?? string.Empty;
        ErrorBar.IsOpen = !string.IsNullOrEmpty(_vm.ErrorMessage);
    }
}
