using Microsoft.Extensions.DependencyInjection;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using StayEasy.Core.ViewModels;

namespace StayEasy.Desktop.Views;

public sealed partial class AdminPage : Page
{
    private readonly AdminViewModel _vm;

    public AdminPage()
    {
        InitializeComponent();
        _vm = App.Services.GetRequiredService<AdminViewModel>();
        StaffList.ItemsSource = _vm.Staff;
        AuditList.ItemsSource = _vm.AuditLogs;
        Loaded += async (_, _) => await LoadAsync();
    }

    private async void Filter_Click(object sender, RoutedEventArgs e)
    {
        _vm.AuditActionFilter = ActionFilterBox.Text;
        await LoadAsync();
    }

    private async Task LoadAsync()
    {
        await _vm.LoadCommand.ExecuteAsync(null);
        ErrorBar.Message = _vm.ErrorMessage ?? string.Empty;
        ErrorBar.IsOpen = !string.IsNullOrEmpty(_vm.ErrorMessage);
    }
}
