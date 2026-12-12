using System;
using System.Globalization;

namespace RebornUI
{
    internal static class ShopPlacement
    {
        internal struct Box
        {
            internal readonly float Left, Bottom, Right, Top;

            internal Box(float left, float bottom, float right, float top)
            {
                Left = left;
                Bottom = bottom;
                Right = right;
                Top = top;
            }

            internal float Width { get { return Right - Left; } }
            internal float Height { get { return Top - Bottom; } }
            internal bool IsUsable
            {
                get { return Width > 0 && Height > 0 && !float.IsInfinity(Width) && !float.IsInfinity(Height); }
            }

            internal Box Intersect(Box other)
            {
                return new Box(Math.Max(Left, other.Left), Math.Max(Bottom, other.Bottom),
                    Math.Min(Right, other.Right), Math.Min(Top, other.Top));
            }

            internal bool Covers(Box other)
            {
                return other.Width > 0 && other.Height > 0 && other.Left >= Left - Tolerance &&
                    other.Bottom >= Bottom - Tolerance && other.Right <= Right + Tolerance && other.Top <= Top + Tolerance;
            }

            internal bool SamePosition(Box other)
            {
                return Math.Abs(Left - other.Left) <= Tolerance && Math.Abs(Right - other.Right) <= Tolerance &&
                    Math.Abs(Bottom - other.Bottom) <= Tolerance && Math.Abs(Top - other.Top) <= Tolerance;
            }

            internal bool Overlaps(Box other)
            {
                Box overlap = Intersect(other);
                return overlap.Width > Tolerance && overlap.Height > Tolerance;
            }

            public override string ToString()
            {
                return string.Format(CultureInfo.InvariantCulture, "x={0:0.##},y={1:0.##},w={2:0.##},h={3:0.##}",
                    Left, Bottom, Width, Height);
            }
        }

        private const float Tolerance = 0.25f;

        internal static bool TryViewportBox(float x0, float y0, float x1, float y1, float x2, float y2,
            float x3, float y3, out Box viewport)
        {
            // Use the inner edges so numerical error cannot enlarge the clip.
            viewport = new Box(Math.Max(x0, x1), Math.Max(y0, y3), Math.Min(x2, x3), Math.Min(y1, y2));
            return viewport.IsUsable && Math.Abs(x0 - x1) <= Tolerance && Math.Abs(x2 - x3) <= Tolerance &&
                Math.Abs(y0 - y3) <= Tolerance && Math.Abs(y1 - y2) <= Tolerance;
        }

        internal static bool TryPlan(Box viewport, Box first, Box second, Box third,
            out Box starter, out Box shop, out string reason)
        {
            starter = default(Box);
            shop = default(Box);
            if (!viewport.Covers(first) || !viewport.Covers(second) || !viewport.Covers(third))
            {
                reason = "a stock Shop tile is outside the visible viewport";
                return false;
            }
            float firstGap = second.Left - first.Right;
            float lastGap = third.Left - second.Right;
            if (firstGap < 0 || lastGap < 0 || Math.Abs(firstGap - lastGap) > Tolerance ||
                Math.Abs(first.Bottom - third.Bottom) > Tolerance || Math.Abs(second.Bottom - third.Bottom) > Tolerance ||
                Math.Abs(first.Width - third.Width) > Tolerance || Math.Abs(second.Width - third.Width) > Tolerance ||
                Math.Abs(first.Height - third.Height) > Tolerance || Math.Abs(second.Height - third.Height) > Tolerance)
            {
                reason = "the stock Shop tiles do not form an evenly spaced row of identical tiles";
                return false;
            }
            float left = third.Right + lastGap;
            starter = new Box(left, third.Bottom, left + third.Width, third.Top);
            left = starter.Right + lastGap;
            shop = new Box(left, third.Bottom, left + third.Width, third.Top);
            if (!viewport.Covers(starter) || !viewport.Covers(shop))
            {
                reason = string.Format(CultureInfo.InvariantCulture,
                    "need {0:0.##} Canvas-content units after Open Keg, have {1:0.##}",
                    shop.Right - third.Right, viewport.Right - third.Right);
                return false;
            }
            reason = string.Empty;
            return true;
        }
    }
}
