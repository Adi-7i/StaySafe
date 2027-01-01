using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Windows.UI;

namespace StayEasy.Desktop.Controls.Charts;

public sealed record SegmentedBarItem(string Label, double Value, Color Color, string? DisplayValue = null);

public sealed partial class SegmentedBarControl : UserControl
{
    public SegmentedBarControl()
    {
        InitializeComponent();
    }

    public void SetSegments(IReadOnlyList<SegmentedBarItem> items)
    {
        BarGrid.Children.Clear();
        BarGrid.ColumnDefinitions.Clear();
        LegendPanel.Children.Clear();

        var total = items.Where(i => i.Value > 0).Sum(i => i.Value);
        var col = 0;

        foreach (var item in items)
        {
            if (item.Value > 0 && total > 0)
            {
                BarGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(item.Value, GridUnitType.Star) });
                var pill = new Border
                {
                    Background = new SolidColorBrush(item.Color),
                    CornerRadius = new CornerRadius(5)
                };
                Grid.SetColumn(pill, col++);
                BarGrid.Children.Add(pill);
            }

            var pct = total > 0 ? Math.Round((item.Value / total) * 100.0) : 0;
            var dot = new Border
            {
                Width = 9,
                Height = 9,
                CornerRadius = new CornerRadius(5),
                Background = new SolidColorBrush(item.Color),
                VerticalAlignment = VerticalAlignment.Center
            };
            var text = new TextBlock
            {
                Text = $"{item.Label}: {item.DisplayValue ?? item.Value.ToString("0")} ({pct}%)",
                FontSize = 12,
                VerticalAlignment = VerticalAlignment.Center
            };
            var row = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 6 };
            row.Children.Add(dot);
            row.Children.Add(text);
            LegendPanel.Children.Add(row);
        }
    }
}
