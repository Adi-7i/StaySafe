using Microsoft.Extensions.DependencyInjection;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Animation;
using StayEasy.Core.Models;
using StayEasy.Core.Services;
using StayEasy.Desktop.Views;
using Windows.UI;

namespace StayEasy.Desktop;

public sealed partial class MainWindow : Window
{
    private readonly AuthState _auth;
    private readonly StayEasyApiClient _api;
    private readonly ISettingsStore _settings;
    private readonly SwitchableHttpMessageHandler _handler;
    private readonly DispatcherTimer _healthTimer;

    public MainWindow()
    {
        InitializeComponent();

        // Modern integrated WinUI 3 title bar
        ExtendsContentIntoTitleBar = true;
        SetTitleBar(AppTitleBar);

        _auth = App.Services.GetRequiredService<AuthState>();
        _api = App.Services.GetRequiredService<StayEasyApiClient>();
        _settings = App.Services.GetRequiredService<ISettingsStore>();
        _handler = App.Services.GetRequiredService<SwitchableHttpMessageHandler>();

        _auth.StateChanged += () => DispatcherQueue.TryEnqueue(UpdateAuthShell);

        _healthTimer = new DispatcherTimer { Interval = TimeSpan.FromSeconds(30) };
        _healthTimer.Tick += async (_, _) => await RefreshHealthAsync();

        RootGrid.Loaded += async (_, _) =>
        {
            UpdateThemeUi();
            await _auth.TryRestoreSessionAsync();
            UpdateAuthShell();
            _healthTimer.Start();
            await RefreshHealthAsync();
        };
    }

    private void UpdateAuthShell()
    {
        if (_auth.CurrentUser is null)
        {
            ShellNav.Visibility = Visibility.Collapsed;
            LoginFrame.Visibility = Visibility.Visible;
            if (LoginFrame.CurrentSourcePageType != typeof(LoginPage))
                LoginFrame.Navigate(typeof(LoginPage), null, new EntranceNavigationTransitionInfo());
            return;
        }

        LoginFrame.Visibility = Visibility.Collapsed;
        ShellNav.Visibility = Visibility.Visible;
        PreviewBadge.Visibility = _handler.IsPreviewMode ? Visibility.Visible : Visibility.Collapsed;
        UserNameText.Text = _auth.CurrentUser.FullName;
        UserRoleText.Text = $"{_auth.CurrentUser.Role} · {_auth.CurrentUser.Email}";

        // Permission-gated navigation visibility
        NavDashboard.Visibility = _auth.HasPermission(Permissions.DashboardView) ? Visibility.Visible : Visibility.Collapsed;
        NavAvailability.Visibility = _auth.HasPermission(Permissions.RoomsView) ? Visibility.Visible : Visibility.Collapsed;
        NavBookings.Visibility = _auth.HasPermission(Permissions.BookingsView) ? Visibility.Visible : Visibility.Collapsed;
        NavGuests.Visibility = _auth.HasPermission(Permissions.GuestsView) ? Visibility.Visible : Visibility.Collapsed;
        NavPayments.Visibility = _auth.HasPermission(Permissions.PaymentsView) ? Visibility.Visible : Visibility.Collapsed;
        NavReports.Visibility = _auth.HasPermission(Permissions.ReportsView) ? Visibility.Visible : Visibility.Collapsed;
        NavHotel.Visibility = _auth.HasAnyPermission(Permissions.HotelManage, Permissions.RoomsManage, Permissions.RoomsView) ? Visibility.Visible : Visibility.Collapsed;
        NavAdmin.Visibility = _auth.HasAnyPermission(Permissions.AccountsView, Permissions.AccountsManage, Permissions.AuditView) ? Visibility.Visible : Visibility.Collapsed;

        if (ShellNav.SelectedItem is null)
        {
            ShellNav.SelectedItem = NavDashboard;
        }
    }

    private void ShellNav_SelectionChanged(NavigationView sender, NavigationViewSelectionChangedEventArgs args)
    {
        if (args.SelectedItemContainer?.Tag is not string tag) return;
        var transition = new EntranceNavigationTransitionInfo();

        switch (tag)
        {
            case "dashboard":
                HeaderTitle.Text = "Dashboard";
                HeaderSubtitle.Text = "Operational overview and today's arrivals & departures";
                ContentFrame.Navigate(typeof(DashboardPage), null, transition);
                break;
            case "availability":
                HeaderTitle.Text = "Room Board";
                HeaderSubtitle.Text = "Date-based availability separated from housekeeping state";
                ContentFrame.Navigate(typeof(AvailabilityPage), null, transition);
                break;
            case "bookings":
                HeaderTitle.Text = "Bookings & Stays";
                HeaderSubtitle.Text = "Reservations, check-ins, check-outs, and cancellations";
                ContentFrame.Navigate(typeof(BookingsPage), null, transition);
                break;
            case "guests":
                HeaderTitle.Text = "Guests";
                HeaderSubtitle.Text = "Guest profiles and permission-aware ID masking";
                ContentFrame.Navigate(typeof(GuestsPage), null, transition);
                break;
            case "payments":
                HeaderTitle.Text = "Payments & Ledger";
                HeaderSubtitle.Text = "Append-only decimal ledger with idempotency keys";
                ContentFrame.Navigate(typeof(PaymentsPage), null, transition);
                break;
            case "reports":
                HeaderTitle.Text = "Reports";
                HeaderSubtitle.Text = "Daily collections, pending balances, and occupancy";
                ContentFrame.Navigate(typeof(ReportsPage), null, transition);
                break;
            case "hotel":
                HeaderTitle.Text = "Hotel & Rooms";
                HeaderSubtitle.Text = "Single-hotel configuration, floors, types, and rooms";
                ContentFrame.Navigate(typeof(HotelSettingsPage), null, transition);
                break;
            case "admin":
                HeaderTitle.Text = "Staff & Audit";
                HeaderSubtitle.Text = "Account management, permissions, and immutable audit trail";
                ContentFrame.Navigate(typeof(AdminPage), null, transition);
                break;
        }
    }

    private async Task RefreshHealthAsync()
    {
        try
        {
            var ready = await _api.GetReadinessAsync();
            if (ready.Status == "ok")
            {
                HealthText.Text = _handler.IsPreviewMode ? "Mock DB Ready" : "DB Ready";
                HealthIcon.Glyph = "\uE73E";
                HealthBadge.Background = new SolidColorBrush(Color.FromArgb(42, 22, 163, 74));
            }
            else
            {
                HealthText.Text = "DB Degraded";
                HealthIcon.Glyph = "\uE7BA";
                HealthBadge.Background = new SolidColorBrush(Color.FromArgb(42, 217, 119, 6));
            }
        }
        catch (ApiException ex) when (ex.StatusCode == 503)
        {
            HealthText.Text = "DB Degraded";
            HealthIcon.Glyph = "\uE7BA";
            HealthBadge.Background = new SolidColorBrush(Color.FromArgb(42, 217, 119, 6));
        }
        catch
        {
            HealthText.Text = "API Offline";
            HealthIcon.Glyph = "\uE711";
            HealthBadge.Background = new SolidColorBrush(Color.FromArgb(42, 220, 38, 38));
        }
    }

    private void ToggleTheme_Click(object sender, RoutedEventArgs e)
    {
        var current = RootGrid.RequestedTheme;
        var next = current == ElementTheme.Dark ? ElementTheme.Light : ElementTheme.Dark;
        RootGrid.RequestedTheme = next;

        var cfg = _settings.Load();
        cfg.Theme = next == ElementTheme.Dark ? AppThemeMode.Dark : AppThemeMode.Light;
        _settings.Save(cfg);
        UpdateThemeUi();
    }

    private void UpdateThemeUi()
    {
        var isDark = RootGrid.RequestedTheme == ElementTheme.Dark;
        ThemeLabel.Text = isDark ? "Light" : "Dark";
        ThemeIcon.Glyph = isDark ? "\uE706" : "\uE708";
    }

    private async void SignOut_Click(object sender, RoutedEventArgs e)
    {
        _handler.IsPreviewMode = false;
        PreviewBadge.Visibility = Visibility.Collapsed;
        await _auth.LogoutAsync();
    }
}
