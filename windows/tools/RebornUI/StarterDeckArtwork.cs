using System;
using System.IO;
using System.Security.Cryptography;
using UnityEngine;

namespace RebornUI
{
    internal static class StarterDeckArtwork
    {
        private const int MaxBytes = 2 * 1024 * 1024;
        private const int Width = 520;
        private const int Height = 730;

        internal static Texture2D Load()
        {
            string path = Environment.GetEnvironmentVariable("REBORN_UI_STARTER_PNG");
            string expected = Environment.GetEnvironmentVariable("REBORN_UI_STARTER_SHA256");
            if (string.IsNullOrEmpty(path) || string.IsNullOrEmpty(expected)) return null;

            byte[] data;
            using (var stream = File.OpenRead(path))
            {
                if (stream.Length < 24 || stream.Length > MaxBytes)
                    throw new InvalidDataException("Unexpected Starter Deck PNG size.");
                using (var reader = new BinaryReader(stream))
                    data = reader.ReadBytes((int)stream.Length);
            }

            using (var sha = SHA256.Create())
            {
                string actual = BitConverter.ToString(sha.ComputeHash(data)).Replace("-", "");
                if (!string.Equals(actual, expected, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("Starter Deck PNG SHA-256 mismatch.");
            }

            // Check the IHDR dimensions before passing the bytes to the decoder.
            if (data.Length < 24 || data[0] != 137 || data[1] != 80 || data[2] != 78 || data[3] != 71 ||
                data[12] != 73 || data[13] != 72 || data[14] != 68 || data[15] != 82 ||
                ReadBigEndian(data, 16) != Width || ReadBigEndian(data, 20) != Height)
                throw new InvalidDataException("Unexpected Starter Deck PNG header.");

            var image = new Texture2D(2, 2, TextureFormat.RGBA32, false);
            try
            {
                if (!ImageConversion.LoadImage(image, data, true) || image.width != Width || image.height != Height)
                    throw new InvalidDataException("Starter Deck PNG could not be decoded.");
                image.name = "RebornUI.StarterDeckArtwork";
                image.wrapMode = TextureWrapMode.Clamp;
                return image;
            }
            catch
            {
                UnityEngine.Object.Destroy(image);
                throw;
            }
        }

        private static int ReadBigEndian(byte[] data, int index)
        {
            return (data[index] << 24) | (data[index + 1] << 16) | (data[index + 2] << 8) | data[index + 3];
        }
    }
}
