using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Windows.Foundation;

namespace StayEasy.Desktop.Controls.Charts;

public sealed partial class RadialGaugeControl : UserControl
{
    private const double SizePx = 136.0;
    private const double StrokePx = 12.0;

    public RadialGaugeControl()
    {
        InitializeComponent();
        SetValue(0, 1, "Occupancy", string.Empty);
    }

    public void SetValue(double value, double max, string label, string sublabel)
    {
        var pct = (max <= 0 || double.IsNaN(value) || double.IsNaN(max))
            ? 0
            : Math.Clamp((value / max) * 100.0, 0.0, 100.0);

        PercentText.Text = $"{Math.Round(pct)}%";
        CenterLabelText.Text = label;
        SublabelText.Text = sublabel;
        SublabelText.Visibility = string.IsNullOrWhiteSpace(sublabel) ? Visibility.Collapsed : Visibility.Visible;

        UpdateArc(pct);
    }

    private void UpdateArc(double pct)
    {
        if (pct <= 0.1)
        {
            ProgressArc.Data = null;
            return;
        }

        // Clamp slightly below 360 to keep SVG/WinUI ArcSegment valid.
        var angleDeg = Math.Min(pct * 3.6, 359.9);
        var radius = (SizePx - StrokePx) / 2.0;
        var center = SizePx / 2.0;

        var startPoint = new Point(center, center - radius);
        var radians = (angleDeg - 90.0) * (Math.PI / 180.0);
        var endPoint = new Point(
            center + (radius * Math.Cos(radians)),
            center + (radius * Math.Sin(radians))
        );

        var figure = new PathFigure { StartPoint = startPoint, IsClosed = false };
        figure.Segments.Add(new ArcSegment
        {
            Point = endPoint,
            Size = new Size(radius, radius),
            IsLargeArc = angleDeg > 180.0,
            SweepDirection = SweepDirection.Clockwise
        });

        var geometry = new PathGeometry();
        geometry.Figures.Add(figure);
        ProgressArc.Data = geometry;
    }
}
