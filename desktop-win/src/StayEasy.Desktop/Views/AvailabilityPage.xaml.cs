using Microsoft.Extensions.DependencyInjection;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using StayEasy.Core.Models;
using StayEasy.Core.ViewModels;

namespace StayEasy.Desktop.Views;

public sealed partial class AvailabilityPage : Page
{
    private readonly AvailabilityViewModel _vm;

    public AvailabilityPage()
    {
        InitializeComponent();
        _vm = App.Services.GetRequiredService<AvailabilityViewModel>();
        CheckInPicker.Date = _vm.CheckInDate;
        CheckOutPicker.Date = _vm.CheckOutDate;
        RoomsList.ItemsSource = _vm.Rooms;
        Loaded += async (_, _) => await RunCheckAsync();
    }

    private async void Check_Click(object sender, RoutedEventArgs e)
    {
        _vm.CheckInDate = CheckInPicker.Date;
        _vm.CheckOutDate = CheckOutPicker.Date;
        _vm.OnlyReady = OnlyReadySwitch.IsOn;
        await RunCheckAsync();
    }

    private async void UpdateState_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button btn || btn.Tag is not AvailableRoomItem room) return;

        var stateBox = new ComboBox { Header = "Operational state", HorizontalAlignment = HorizontalAlignment.Stretch };
        stateBox.Items.Add(new ComboBoxItem { Content = "Ready", Tag = OperationalState.Ready });
        stateBox.Items.Add(new ComboBoxItem { Content = "Cleaning", Tag = OperationalState.Cleaning });
        stateBox.Items.Add(new ComboBoxItem { Content = "Maintenance", Tag = OperationalState.Maintenance });
        stateBox.SelectedIndex = room.OperationalState switch
        {
            OperationalState.Cleaning => 1,
            OperationalState.Maintenance => 2,
            _ => 0
        };

        var notesBox = new TextBox { Header = "Notes (optional)", PlaceholderText = "Housekeeping or maintenance note..." };
        var panel = new StackPanel { Spacing = 12 };
        panel.Children.Add(stateBox);
        panel.Children.Add(notesBox);

        var dialog = new ContentDialog
        {
            Title = $"Update Room {room.RoomNumber} State",
            Content = panel,
            PrimaryButtonText = "Update State",
            CloseButtonText = "Cancel",
            DefaultButton = ContentDialogButton.Primary,
            XamlRoot = XamlRoot
        };

        if (await dialog.ShowAsync() == ContentDialogResult.Primary &&
            stateBox.SelectedItem is ComboBoxItem sel &&
            sel.Tag is OperationalState nextState)
        {
            var ok = await _vm.UpdateRoomStateAsync(room.RoomId, nextState, notesBox.Text);
            SuccessBar.Message = $"Room {room.RoomNumber} updated to {nextState}.";
            SuccessBar.IsOpen = ok;
            ErrorBar.Message = _vm.ErrorMessage ?? string.Empty;
            ErrorBar.IsOpen = !string.IsNullOrEmpty(_vm.ErrorMessage);
        }
    }

    private async Task RunCheckAsync()
    {
        LoadingRing.IsActive = true;
        try
        {
            await _vm.LoadCommand.ExecuteAsync(null);
            SummaryText.Text = _vm.SummaryText;
            ErrorBar.Message = _vm.ErrorMessage ?? string.Empty;
            ErrorBar.IsOpen = !string.IsNullOrEmpty(_vm.ErrorMessage);
        }
        finally
        {
            LoadingRing.IsActive = false;
        }
    }
}
