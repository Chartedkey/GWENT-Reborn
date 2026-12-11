using RebornUI;

internal static class ShopPlacementTests
{
    internal static void Verify()
    {
        // Screen/Canvas projection at 1920x1080 with scale 1.5 gives
        // a 1280x720 local viewport. Exercise explicit measured tile boxes.
        var viewport = new ShopPlacement.Box(-640, -360, 640, 360);
        var kegs = new ShopPlacement.Box(-600, -160, -360, 150);
        var powder = new ShopPlacement.Box(-350, -160, -110, 150);
        var open = new ShopPlacement.Box(-100, -160, 140, 150);
        Require(ShopPlacement.TryPlan(viewport, kegs, powder, open, out var starter, out var shop, out var reason));
        Require(reason.Length == 0 && starter.SamePosition(new(150, -160, 390, 150)));
        Require(shop.SamePosition(new(400, -160, 640, 150)));
        Require(open.SamePosition(new(-100, -160, 140, 150)) && !shop.Overlaps(starter));
        Require(shop.Overlaps(new(630, 0, 670, 100)) && !shop.Overlaps(new(640, 0, 670, 100)));

        // A mask or window can remove usable pixels while screen or Canvas stays wide.
        var masked = viewport.Intersect(new(-620, -300, 625, 300));
        Require(!ShopPlacement.TryPlan(masked, kegs, powder, open, out _, out _, out reason) && reason.Contains("need"));
        Require(!ShopPlacement.TryPlan(viewport, kegs, new(-351, -160, -111, 150), open,
            out _, out _, out reason) && reason.Contains("evenly spaced"));
        Require(!ShopPlacement.TryPlan(new(-640, -360, 640, 140), kegs, powder, open,
            out _, out _, out reason) && reason.Contains("stock"));
        Console.WriteLine("PASS: Shop geometry at 1920x1080 / 1.5 Canvas scale, original gaps, clipping and adjacent-slot detection.");
    }

    private static void Require(bool condition)
    {
        if (!condition) throw new Exception("Shop placement invariant failed.");
    }
}
