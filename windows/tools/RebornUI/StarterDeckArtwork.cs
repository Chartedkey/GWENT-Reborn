using GwentGameplay;
using GwentVisuals;
using UnityEngine;

namespace RebornUI
{
    internal static class StarterDeckArtwork
    {
        private const int Width = 520;
        private const int Height = 730;
        private const int CardWidth = 144;
        private const int CardHeight = 196;
        private const string BackSuffix = "_LargeCardMesh_CardBack";

        // Draw the outer cards first. The central Monsters card sits on top.
        private static readonly EFactionId[] Factions =
        {
            EFactionId.Skellige, EFactionId.Scoiatael, EFactionId.NorthernRealms,
            EFactionId.Nilfgaard, EFactionId.Monsters
        };
        private static readonly string[] AssetPrefixes = { "Skellige", "Scoiatael", "Northern", "Nilfgaard", "Monsters" };
        private static readonly int[] Columns = { 107, 413, 182, 338, 260 };
        private static readonly int[] Rows = { 425, 425, 449, 449, 463 };
        private static readonly int[] Angles = { 22, -22, 12, -12, 0 };

        internal static Texture2D TryCreate(out string missing)
        {
            missing = "CardMeshRegistry is not ready";
            var registry = CardMeshRegistry.Instance;
            if (registry == null) return null;

            var backs = new Texture[Factions.Length];
            for (int i = 0; i < backs.Length; ++i)
            {
                string expected = AssetPrefixes[i] + BackSuffix;
                missing = expected;
                Texture back;
                try { back = registry.GetCardBackTextureForFaction(Factions[i], false); }
                catch (System.Collections.Generic.KeyNotFoundException) { return null; }
                if (back == null || back.name != expected) return null;
                backs[i] = back;
            }

            missing = null;
            return Compose(backs);
        }

        private static Texture2D Compose(Texture[] backs)
        {
            RenderTexture previous = RenderTexture.active;
            bool previousSrgb = GL.sRGBWrite;
            RenderTexture buffer = null;
            Texture2D staging = null;
            Texture2D artwork = null;
            try
            {
                buffer = RenderTexture.GetTemporary(CardWidth, CardHeight, 0, RenderTextureFormat.ARGB32);
                if (!buffer.IsCreated()) throw new System.InvalidOperationException("Cardback readback surface unavailable.");
                staging = new Texture2D(CardWidth, CardHeight, TextureFormat.RGBA32, false);
                var pixels = new Color32[Width * Height];
                for (int y = 0; y < Height; ++y)
                {
                    float dy = (y - 445f) / 390f;
                    for (int x = 0; x < Width; ++x)
                    {
                        float dx = (x - 260f) / 310f;
                        float luminance = Mathf.Max(0, 1f - dx * dx - dy * dy);
                        pixels[y * Width + x] = new Color32((byte)(13 + 36 * luminance),
                            (byte)(11 + 24 * luminance), (byte)(9 + 12 * luminance), 255);
                    }
                }

                for (int i = 0; i < backs.Length; ++i)
                {
                    // In both original quality bundles the complete card is
                    // in the top-left portion of the square UV texture.
                    GL.sRGBWrite = QualitySettings.activeColorSpace == ColorSpace.Linear;
                    Graphics.Blit(backs[i], buffer, new Vector2(0.480f, 0.653f), new Vector2(0.018f, 0.329f));
                    RenderTexture.active = buffer;
                    staging.ReadPixels(new Rect(0, 0, CardWidth, CardHeight), 0, 0, false);
                    Color32[] card = staging.GetPixels32();
                    if (card[(CardHeight / 2) * CardWidth + CardWidth / 2].a < 128)
                        throw new System.InvalidOperationException("Cardback readback is empty: " + backs[i].name);
                    DrawCard(pixels, card, Columns[i], Rows[i], Angles[i]);
                }

                artwork = new Texture2D(Width, Height, TextureFormat.RGBA32, false);
                artwork.name = "RebornUI.StarterDeckArtwork";
                artwork.wrapMode = TextureWrapMode.Clamp;
                artwork.SetPixels32(pixels);
                artwork.Apply(false, true);
                return artwork;
            }
            catch
            {
                if (artwork != null) Object.Destroy(artwork);
                throw;
            }
            finally
            {
                GL.sRGBWrite = previousSrgb;
                RenderTexture.active = previous;
                if (buffer != null) RenderTexture.ReleaseTemporary(buffer);
                if (staging != null) Object.Destroy(staging);
            }
        }

        private static void DrawCard(Color32[] pixels, Color32[] card, int cx, int cy, int angle)
        {
            float radians = angle * Mathf.Deg2Rad;
            float sin = Mathf.Sin(radians), cos = Mathf.Cos(radians);
            int halfWidth = Mathf.CeilToInt((CardWidth * cos + CardHeight * Mathf.Abs(sin)) / 2f);
            int halfHeight = Mathf.CeilToInt((CardHeight * cos + CardWidth * Mathf.Abs(sin)) / 2f);
            for (int y = Mathf.Max(0, cy - halfHeight); y < Mathf.Min(Height, cy + halfHeight); ++y)
            {
                for (int x = Mathf.Max(0, cx - halfWidth); x < Mathf.Min(Width, cx + halfWidth); ++x)
                {
                    float dx = x + 0.5f - cx, dy = y + 0.5f - cy;
                    int u = Mathf.FloorToInt(cos * dx + sin * dy + CardWidth / 2f);
                    int v = Mathf.FloorToInt(-sin * dx + cos * dy + CardHeight / 2f);
                    if (u < 0 || u >= CardWidth || v < 0 || v >= CardHeight) continue;
                    Color32 foreground = card[v * CardWidth + u];
                    int index = y * Width + x;
                    Color32 background = pixels[index];
                    int alpha = foreground.a, inverse = 255 - alpha;
                    pixels[index] = new Color32(
                        (byte)((foreground.r * alpha + background.r * inverse) / 255),
                        (byte)((foreground.g * alpha + background.g * inverse) / 255),
                        (byte)((foreground.b * alpha + background.b * inverse) / 255), 255);
                }
            }
        }
    }
}
