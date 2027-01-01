using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Data;
using Microsoft.UI.Xaml.Media;
using StayEasy.Core.Models;
using Windows.UI;

namespace StayEasy.Desktop.Converters;

public sealed class StatusToBrushConverter : IValueConverter
{
    public object Convert(object value, Type targetType, object parameter, string language)
    {
        var key = value switch
        {
            BookingStatus.CheckedIn => Color.FromArgb(42, 22, 163, 74),
            BookingStatus.Confirmed => Color.FromArgb(42, 37, 99, 235),
            BookingStatus.Pending => Color.FromArgb(42, 217, 119, 6),
            BookingStatus.Cancelled or BookingStatus.NoShow => Color.FromArgb(42, 220, 38, 38),
            OperationalState.Ready => Color.FromArgb(42, 22, 163, 74),
            OperationalState.Cleaning => Color.FromArgb(42, 217, 119, 6),
            OperationalState.Maintenance => Color.FromArgb(42, 220, 38, 38),
            PaymentType.Payment => Color.FromArgb(42, 22, 163, 74),
            PaymentType.Refund => Color.FromArgb(42, 217, 119, 6),
            PaymentType.Reversal => Color.FromArgb(42, 220, 38, 38),
            _ => Color.FromArgb(30, 100, 116, 139)
        };
        return new SolidColorBrush(key);
    }

    public object ConvertBack(object value, Type targetType, object parameter, string language) =>
        throw new NotSupportedException();
}

public sealed class AvailabilityToBrushConverter : IValueConverter
{
    public object Convert(object value, Type targetType, object parameter, string language)
    {
        var isAvailable = value is bool b && b;
        return new SolidColorBrush(
            isAvailable ? Color.FromArgb(42, 22, 163, 74) : Color.FromArgb(42, 220, 38, 38)
        );
    }

    public object ConvertBack(object value, Type targetType, object parameter, string language) =>
        throw new NotSupportedException();
}

public sealed class BoolToVisibilityConverter : IValueConverter
{
    public object Convert(object value, Type targetType, object parameter, string language)
    {
        var flag = value is bool b && b;
        if (parameter is string s && s == "Invert") flag = !flag;
        return flag ? Visibility.Visible : Visibility.Collapsed;
    }

    public object ConvertBack(object value, Type targetType, object parameter, string language) =>
        throw new NotSupportedException();
}
