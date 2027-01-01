using Microsoft.Extensions.DependencyInjection;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using StayEasy.Core.Models;
using StayEasy.Core.ViewModels;

namespace StayEasy.Desktop.Views;

public sealed partial class GuestsPage : Page
{
    private readonly GuestsViewModel _vm;

    public GuestsPage()
    {
        InitializeComponent();
        _vm = App.Services.GetRequiredService<GuestsViewModel>();
        GuestsList.ItemsSource = _vm.Guests;
        Loaded += async (_, _) => await RefreshAsync();
    }

    private async void Search_Click(object sender, RoutedEventArgs e)
    {
        _vm.SearchQuery = QueryBox.Text;
        await RefreshAsync();
    }

    private async void AddGuest_Click(object sender, RoutedEventArgs e)
    {
        var nameBox = new TextBox { Header = "Full name *", PlaceholderText = "Guest full name" };
        var phoneBox = new TextBox { Header = "Phone", PlaceholderText = "+91 ..." };
        var emailBox = new TextBox { Header = "Email", PlaceholderText = "guest@example.com" };
        var panel = new StackPanel { Spacing = 10 };
        panel.Children.Add(nameBox);
        panel.Children.Add(phoneBox);
        panel.Children.Add(emailBox);

        var dialog = new ContentDialog
        {
            Title = "New Guest Profile",
            Content = panel,
            PrimaryButtonText = "Save Guest",
            CloseButtonText = "Cancel",
            DefaultButton = ContentDialogButton.Primary,
            XamlRoot = XamlRoot
        };

        if (await dialog.ShowAsync() == ContentDialogResult.Primary && nameBox.Text.Trim().Length >= 2)
        {
            var ok = await _vm.CreateGuestAsync(new GuestCreate(
                nameBox.Text.Trim(),
                string.IsNullOrWhiteSpace(phoneBox.Text) ? null : phoneBox.Text.Trim(),
                string.IsNullOrWhiteSpace(emailBox.Text) ? null : emailBox.Text.Trim()
            ));
            SuccessBar.Message = _vm.SuccessMessage ?? string.Empty;
            SuccessBar.IsOpen = ok && !string.IsNullOrEmpty(_vm.SuccessMessage);
            ErrorBar.Message = _vm.ErrorMessage ?? string.Empty;
            ErrorBar.IsOpen = !string.IsNullOrEmpty(_vm.ErrorMessage);
        }
    }

    private async Task RefreshAsync()
    {
        LoadingRing.IsActive = true;
        try
        {
            await _vm.LoadCommand.ExecuteAsync(null);
            ErrorBar.Message = _vm.ErrorMessage ?? string.Empty;
            ErrorBar.IsOpen = !string.IsNullOrEmpty(_vm.ErrorMessage);
        }
        finally
        {
            LoadingRing.IsActive = false;
        }
    }
}
