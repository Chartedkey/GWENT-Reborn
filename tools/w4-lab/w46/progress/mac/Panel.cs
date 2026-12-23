// Wine can render GUI textures while IMGUI labels produce no glyphs.
// Use a private, read-only atlas. No platform font registration or game asset changes.
namespace RebornLan
{
    using System;
    using UnityEngine;

    internal static class Panel
    {
        private static Texture2D sheet;
        private static readonly byte[] advances = Convert.FromBase64String(Atlas.Advances);
        private static bool failed;

        internal static bool Ready()
        {
            if (failed) return false;
            if (sheet != null) return true;
            try
            {
                sheet = new Texture2D(2, 2, TextureFormat.RGBA32, false);
                if (!sheet.LoadImage(Convert.FromBase64String(Atlas.Sheet), true) ||
                    sheet.width != 768 || sheet.height != 528) throw new InvalidOperationException();
                sheet.filterMode = FilterMode.Bilinear;
                sheet.wrapMode = TextureWrapMode.Clamp;
                sheet.hideFlags = HideFlags.HideAndDontSave;
                MelonLoader.MelonLogger.Msg("[W4] F8 atlas ready");
                return true;
            }
            catch (Exception)
            {
                failed = true;
                if (sheet != null) UnityEngine.Object.Destroy(sheet);
                MelonLoader.MelonLogger.Warning("[W4] F8 atlas unavailable");
                return false;
            }
        }

        internal static float Height(string value, float scale)
        {
            int lines = 1;
            foreach (char c in value) if (c == '\n') lines++;
            return lines * 23f * scale;
        }

        internal static void Text(string value, float x, float y, float width, float scale, Color color, bool center = false)
        {
            var old = GUI.color;
            try
            {
                GUI.color = color;
                for (int start = 0; start < value.Length;)
                {
                    int end = value.IndexOf('\n', start);
                    if (end < 0) end = value.Length;
                    int sum = 0;
                    for (int i = start; i < end; i++) sum += advances[Glyph(value[i])];
                    float size = Mathf.Min(18f * scale / 32f, width / Math.Max(1, sum));
                    float pen = x + (center ? (width - sum*size)*.5f : 0f);
                    for (int i = start; i < end; i++)
                    {
                        int g = Glyph(value[i]);
                        if (g != 0)
                            GUI.DrawTextureWithTexCoords(
                                new Rect(pen - 4*size, y + 11.5f*scale - 24*size, 48*size, 48*size), sheet,
                                new Rect((g%16)/16f, (10-g/16)/11f, 1f/16f, 1f/11f));
                        pen += advances[g]*size;
                    }
                    y += 23f * scale;
                    start = end + 1;
                }
            }
            finally { GUI.color = old; }
        }

        private static int Glyph(char c)
        {
            int index = Atlas.Chars.IndexOf(c);
            return index < 0 ? '?' - ' ' : index;
        }
    }
}
