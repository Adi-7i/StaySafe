using Microsoft.Extensions.DependencyInjection;
using Microsoft.UI.Xaml;
using StayEasy.Core.Models;
using StayEasy.Core.Services;
using StayEasy.Core.ViewModels;

namespace StayEasy.Desktop;

public partial class App : Application
{
    public static IServiceProvider Services { get; private set; } = null!;
    public static Window? MainWindowInstance { get; private set; }

    public App()
    {
        InitializeComponent();
        var services = new ServiceCollection();

        services.AddSingleton<ISettingsStore, JsonSettingsStore>();
        services.AddSingleton<ISessionStore, DpapiSessionStore>();
        services.AddSingleton<SwitchableHttpMessageHandler>();
        services.AddSingleton<HttpClient>(sp => new HttpClient(sp.GetRequiredService<SwitchableHttpMessageHandler>())
        {
            Timeout = TimeSpan.FromSeconds(15)
        });
        services.AddSingleton<StayEasyApiClient>();
        services.AddSingleton<AuthState>();

        services.AddTransient<LoginViewModel>();
        services.AddTransient<DashboardViewModel>();
        services.AddTransient<AvailabilityViewModel>();
        services.AddTransient<BookingsViewModel>();
        services.AddTransient<GuestsViewModel>();
        services.AddTransient<PaymentsViewModel>();
        services.AddTransient<ReportsViewModel>();
        services.AddTransient<HotelSettingsViewModel>();
        services.AddTransient<AdminViewModel>();

        Services = services.BuildServiceProvider();
    }

    protected override void OnLaunched(LaunchActivatedEventArgs args)
    {
        var window = new MainWindow();
        MainWindowInstance = window;

        var settings = Services.GetRequiredService<ISettingsStore>().Load();
        if (window.Content is FrameworkElement root)
        {
            root.RequestedTheme = settings.Theme switch
            {
                AppThemeMode.Dark => ElementTheme.Dark,
                AppThemeMode.Light => ElementTheme.Light,
                _ => ElementTheme.Default
            };
        }

        window.Activate();
    }
}
