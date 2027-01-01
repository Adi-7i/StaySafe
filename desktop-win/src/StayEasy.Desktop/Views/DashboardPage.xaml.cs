using Microsoft.Extensions.DependencyInjection;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using StayEasy.Core.ViewModels;
using StayEasy.Desktop.Controls.Charts;
using Windows.UI;

namespace StayEasy.Desktop.Views;

public sealed partial class DashboardPage : Page
{
    private readonly DashboardViewModel _vm;

    public DashboardPage()
    {
        InitializeComponent();
        _vm = App.Services.GetRequiredService<DashboardViewModel>();
        ArrivalsList.ItemsSource = _vm.Arrivals;
        DeparturesList.ItemsSource = _vm.Departures;
        Loaded += async (_, _) => await RefreshDataAsync();
    }

    private async void Refresh_Click(object sender, RoutedEventArgs e) => await RefreshDataAsync();

    private async Task RefreshDataAsync()
    {
        LoadingRing.IsActive = true;
        try
        {
            await _vm.LoadCommand.ExecuteAsync(null);
            HotelDateText.Text = _vm.HotelDate;
            OccupiedText.Text = _vm.OccupiedTonight;
            ArrivalsText.Text = _vm.ArrivalsToday;
            DeparturesText.Text = _vm.DeparturesToday;
            ReadyUnallocText.Text = _vm.UnallocatedReady;
            StateReadyText.Text = _vm.ReadyCount;
            StateCleaningText.Text = _vm.CleaningCount;
            StateMaintText.Text = _vm.MaintenanceCount;
            StateInactiveText.Text = _vm.InactiveCount;

            double.TryParse(_vm.ReadyCount, out var readyVal);
            double.TryParse(_vm.CleaningCount, out var cleanVal);
            double.TryParse(_vm.MaintenanceCount, out var maintVal);
            double.TryParse(_vm.InactiveCount, out var inactVal);
            double.TryParse(_vm.OccupiedTonight, out var occVal);
            var activeTotal = readyVal + cleanVal + maintVal;

            OpsStateBar.SetSegments([
                new SegmentedBarItem("Ready", readyVal, Color.FromArgb(255, 22, 163, 74)),
                new SegmentedBarItem("Cleaning", cleanVal, Color.FromArgb(255, 217, 119, 6)),
                new SegmentedBarItem("Maintenance", maintVal, Color.FromArgb(255, 220, 38, 38)),
                new SegmentedBarItem("Inactive", inactVal, Color.FromArgb(255, 100, 116, 139))
            ]);
            OccupancyGauge.SetValue(occVal, activeTotal, "Occupied", $"{occVal:0} of {activeTotal:0} active");

            NoArrivalsText.Visibility = _vm.Arrivals.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
            NoDeparturesText.Visibility = _vm.Departures.Count == 0 ? Visibility.Visible : Visibility.Collapsed;

            ErrorBar.Message = _vm.ErrorMessage ?? string.Empty;
            ErrorBar.IsOpen = !string.IsNullOrEmpty(_vm.ErrorMessage);
        }
        finally
        {
            LoadingRing.IsActive = false;
        }
    }
}
