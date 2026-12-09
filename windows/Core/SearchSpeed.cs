namespace Reborn;

public enum SearchSpeed { Stock, Lightning, Fast, Balanced, Deliberate, Maximum }
public enum PracticePace { Original, Fast }

public static class SearchClock
{
    public const string OverrideVariable = "GWENT_REBORN_CLOCK_MS";
    public const double AdaptiveExtension = 1.5;
    public const int MaximumBaseMs = 20_000;

    // Presets specify the nominal upper budget of a single PlayCard request.
    // The engine compares confidence against the base, then extends it once.
    public static int BaseMilliseconds(SearchSpeed speed)
    {
        var ceiling = speed switch
        {
            SearchSpeed.Lightning => 1_000,
            SearchSpeed.Fast => 3_000,
            SearchSpeed.Balanced => 5_000,
            SearchSpeed.Deliberate => 10_000,
            SearchSpeed.Maximum => (int)(MaximumBaseMs * AdaptiveExtension),
            _ => 0
        };
        return (int)(ceiling / AdaptiveExtension);
    }
}
