using System;
using System.IO;
using System.Runtime.InteropServices;

namespace RebornVoice
{
    // Keep this type independent of Unity so the shipped DLL can be checked on Windows.
    internal static class LocalPack
    {
        // The client's Mono throws in DriveInfo.WindowsGetDrives, even for a fixed disk.
        private const uint FixedDrive = 3;

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
        private static extern uint GetDriveTypeW(string root);

        internal static string Require(string directory)
        {
            // Reject UNC, device paths and E:relative before any filesystem query.
            if (string.IsNullOrEmpty(directory) || directory.Length < 3 ||
                !((directory[0] >= 'A' && directory[0] <= 'Z') ||
                  (directory[0] >= 'a' && directory[0] <= 'z')) ||
                directory[1] != ':' || (directory[2] != '\\' && directory[2] != '/'))
                throw new IOException("Expected an absolute local path");

            string root = directory.Substring(0, 2) + "\\";
            if (GetDriveTypeW(root) != FixedDrive)
                throw new IOException("Non-local drive");
            string folder = Path.GetFullPath(directory);
            if (!folder.StartsWith(root, StringComparison.OrdinalIgnoreCase))
                throw new IOException("Unexpected root");
            for (var parent = new DirectoryInfo(folder); parent != null; parent = parent.Parent)
                if (!parent.Exists || (parent.Attributes & FileAttributes.ReparsePoint) != 0)
                    throw new IOException("Missing or linked pack directory");
            return folder;
        }

        internal static bool ReadableLocalFile(FileInfo file, int maximum)
        {
            return file.Exists && file.Length > 0 && file.Length <= maximum
                && (file.Attributes & FileAttributes.ReparsePoint) == 0;
        }

        internal static string ReadMode(string directory)
        {
            var marker = new FileInfo(Path.Combine(Require(directory), "MODE"));
            if (!ReadableLocalFile(marker, 16)) throw new InvalidDataException("Invalid voice marker");
            return File.ReadAllText(marker.FullName).Trim();
        }
    }
}
