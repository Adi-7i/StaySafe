using System.Collections.ObjectModel;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using StayEasy.Core.Models;
using StayEasy.Core.Serialization;
using StayEasy.Core.Services;

namespace StayEasy.Core.ViewModels;

public sealed partial class ReportsViewModel : ObservableObject
{
    private readonly StayEasyApiClient _api;

    [ObservableProperty] private DateTimeOffset _reportDate = DateTimeOffset.Now;
    [ObservableProperty] private DateTimeOffset _occFrom = DateTimeOffset.Now.AddDays(-7);
    [ObservableProperty] private DateTimeOffset _occTo = DateTimeOffset.Now;
    [ObservableProperty] private bool _isLoading;
    [ObservableProperty] private string? _errorMessage;

    [ObservableProperty] private string _checkInsCount = "—";
    [ObservableProperty] private string _checkOutsCount = "—";
    [ObservableProperty] private string _totalCollected = "—";
    [ObservableProperty] private string _netCollections = "—";

    [ObservableProperty] private string _totalOutstanding = "—";
    [ObservableProperty] private string _pendingBookingsCount = "—";

    [ObservableProperty] private string _occupancyRate = "—";
    [ObservableProperty] private string _activeRooms = "—";
    [ObservableProperty] private string _nightsBooked = "—";
    [ObservableProperty] private string _nightsAvailable = "—";

    public ObservableCollection<CollectionsByMethod> CollectionsByMethod { get; } = [];
    public ObservableCollection<PendingBalanceItem> PendingItems { get; } = [];

    public ReportsViewModel(StayEasyApiClient api) => _api = api;

    [RelayCommand]
    public async Task LoadAllAsync()
    {
        IsLoading = true;
        ErrorMessage = null;
        try
        {
            var daily = await _api.GetDailyReportAsync(ReportDate.ToString("yyyy-MM-dd"));
            CheckInsCount = daily.CheckInsCount.ToString();
            CheckOutsCount = daily.CheckOutsCount.ToString();
            TotalCollected = MoneyFormatter.Format(daily.TotalCollected);
            NetCollections = MoneyFormatter.Format(daily.NetCollections);
            CollectionsByMethod.Clear();
            foreach (var row in daily.CollectionsByMethod) CollectionsByMethod.Add(row);

            var pending = await _api.GetPendingBalancesReportAsync();
            TotalOutstanding = MoneyFormatter.Format(pending.TotalOutstanding);
            PendingBookingsCount = pending.BookingsCount.ToString();
            PendingItems.Clear();
            foreach (var item in pending.Items) PendingItems.Add(item);

            var fromStr = OccFrom.ToString("yyyy-MM-dd");
            var toStr = OccTo.ToString("yyyy-MM-dd");
            if (string.Compare(toStr, fromStr, StringComparison.Ordinal) > 0)
            {
                var occ = await _api.GetOccupancyReportAsync(fromStr, toStr);
                OccupancyRate = $"{occ.OccupancyRatePercent:0.00}%";
                ActiveRooms = occ.ActiveRooms.ToString();
                NightsBooked = occ.TotalRoomNightsBooked.ToString();
                NightsAvailable = occ.TotalRoomNightsAvailable.ToString();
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
