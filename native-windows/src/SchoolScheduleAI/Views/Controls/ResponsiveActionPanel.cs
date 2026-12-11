using Avalonia;
using Avalonia.Controls;

namespace SchoolScheduleAI.Views.Controls;

// Mirrors the native ViewThatFits: one horizontal row, otherwise a vertical stack.
public sealed class ResponsiveActionPanel : Panel
{
    private const double Spacing = 10;
    private bool _vertical;

    protected override Size MeasureOverride(Size availableSize)
    {
        var visible = Children.Where(c => c.IsVisible).ToArray();
        foreach (var child in visible) child.Measure(Size.Infinity);
        var width = visible.Sum(c => c.DesiredSize.Width) + Math.Max(0, visible.Length - 1) * Spacing;
        _vertical = width > availableSize.Width;
        if (!_vertical) return new Size(width, visible.Select(c => c.DesiredSize.Height).DefaultIfEmpty().Max());
        foreach (var child in visible) child.Measure(new Size(availableSize.Width, double.PositiveInfinity));
        return new Size(visible.Select(c => c.DesiredSize.Width).DefaultIfEmpty().Max(),
            visible.Sum(c => c.DesiredSize.Height) + Math.Max(0, visible.Length - 1) * Spacing);
    }

    protected override Size ArrangeOverride(Size finalSize)
    {
        double offset = 0;
        foreach (var child in Children.Where(c => c.IsVisible))
        {
            child.Arrange(_vertical
                ? new Rect(0, offset, finalSize.Width, child.DesiredSize.Height)
                : new Rect(offset, 0, child.DesiredSize.Width, finalSize.Height));
            offset += (_vertical ? child.DesiredSize.Height : child.DesiredSize.Width) + Spacing;
        }
        return finalSize;
    }
}
