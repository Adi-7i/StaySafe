using Microsoft.Extensions.DependencyInjection;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using StayEasy.Core.Services;
using StayEasy.Core.ViewModels;

namespace StayEasy.Desktop.Views;

public sealed partial class LoginPage : Page
{
    private readonly LoginViewModel _vm;
    private readonly AuthState _auth;
    private readonly SwitchableHttpMessageHandler _handler;

    public LoginPage()
    {
        InitializeComponent();
        _vm = App.Services.GetRequiredService<LoginViewModel>();
        _auth = App.Services.GetRequiredService<AuthState>();
        _handler = App.Services.GetRequiredService<SwitchableHttpMessageHandler>();
        ServerUrlBox.Text = _vm.ServerUrl;
#if DEBUG
        PreviewButton.Visibility = Visibility.Visible;
#endif
    }

    private async void SignIn_Click(object sender, RoutedEventArgs e)
    {
        _handler.IsPreviewMode = false;
        _vm.Email = EmailBox.Text;
        _vm.Password = PasswordBox.Password;
        SignInButton.IsEnabled = false;
        ErrorBar.IsOpen = false;
        try
        {
            await _vm.SignInCommand.ExecuteAsync(null);
            if (!string.IsNullOrEmpty(_vm.ErrorMessage))
            {
                ErrorBar.Message = _vm.ErrorMessage;
                ErrorBar.IsOpen = true;
            }
        }
        finally
        {
            SignInButton.IsEnabled = true;
        }
    }

    private async void Preview_Click(object sender, RoutedEventArgs e)
    {
#if DEBUG
        _handler.IsPreviewMode = true;
        ErrorBar.IsOpen = false;
        await _auth.LoginAsync("preview@stayeasy.local", "preview");
#else
        await Task.CompletedTask;
#endif
    }

    private async void TestServer_Click(object sender, RoutedEventArgs e)
    {
        _vm.ServerUrl = ServerUrlBox.Text;
        await _vm.SaveAndTestServerCommand.ExecuteAsync(null);
        ServerUrlBox.Text = _vm.ServerUrl;
        ServerStatusBar.Severity = _vm.ServerStatusOk ? InfoBarSeverity.Success : InfoBarSeverity.Warning;
        ServerStatusBar.Message = _vm.ServerStatusMessage ?? string.Empty;
        ServerStatusBar.IsOpen = !string.IsNullOrEmpty(_vm.ServerStatusMessage);
    }
}
