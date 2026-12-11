using Avalonia.Controls;
using Avalonia.Media;
using Avalonia.Media.Imaging;
using Avalonia.Platform;

namespace SchoolScheduleAI.Views.Controls;

/// <summary>The same packaged artwork as the window and desktop shortcut.</summary>
public static class AppBrandIcon
{
    private static readonly Lazy<Bitmap> Artwork = new(() =>
    {
        using var stream = AssetLoader.Open(new Uri("avares://SchoolScheduleAI/Assets/AppIcon.png"));
        return new Bitmap(stream);
    });

    public static Image Create(double size) => new()
    {
        Source = Artwork.Value, Width = size, Height = size, Stretch = Stretch.Uniform
    };
}
