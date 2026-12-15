// Shared with WPF and the .NET Framework setup bootstrapper (C# 5).
using System;
using System.IO;
using System.Security.AccessControl;
using System.Security.Principal;

internal sealed class Installation
{
    public readonly bool Single;
    public readonly string Root, Home, Data, Logs, Backups, Restored, Updates;
    internal const string Marker = ".reborn-server-v1";

    private Installation(string root, bool single)
    {
        Single = single;
        Root = root;
        Home = single ? Path.Combine(root, "App") : root;
        Data = single ? Path.Combine(root, "Data") :
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),"RebornServerW1");
        Logs = single ? Path.Combine(root,"Logs") : Data;
        Backups = single ? Path.Combine(root,"Backups") : Path.Combine(Data,"snapshots");
        Restored = Path.Combine(single ? root : Data,"Restored");
        Updates = single ? Path.Combine(root,"Updates") :
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),"Reborn Server Updates");
    }

    internal static Installation Legacy()
    {
        return new Installation(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
            "Reborn Server W1"),false);
    }

    internal static Installation OnDrive(string drive)
    {
        if (drive.Length != 3 || drive[1] != ':' || drive[2] != '\\' ||
            char.ToUpperInvariant(drive[0]) < 'A' || char.ToUpperInvariant(drive[0]) > 'Z')
            throw new IOException("Требуется буква локального диска.");
        return new Installation(Path.Combine(drive,"Reborn Server"),true);
    }

    internal static Installation FromHome(string home)
    {
        home = Path.GetFullPath(home).TrimEnd('\\');
        var candidate = OnDrive(Path.GetPathRoot(home) ?? "");
        return String.Equals(home,candidate.Home,StringComparison.OrdinalIgnoreCase) ? candidate : Legacy();
    }

    internal void CheckVolume()
    {
        var disk = new DriveInfo(Root.Substring(0,3));
        if (disk.DriveType!=DriveType.Fixed || !disk.IsReady || disk.DriveFormat!="NTFS")
            throw new IOException("Нужен доступный локальный диск NTFS.");
    }

    // A secondary drive can grant write permission to everyone by default.
    // Never accept executable files or updater state writable by ordinary users.
    internal void VerifyFolder(string path)
    {
        var dir = new DirectoryInfo(path);
        if ((dir.Attributes & FileAttributes.ReparsePoint)!=0)
            throw new IOException("Нельзя использовать ссылку вместо папки: "+path);
        var acl = dir.GetAccessControl();
        var admins = new SecurityIdentifier("S-1-5-32-544");
        var system = new SecurityIdentifier("S-1-5-18");
        var owner = acl.GetOwner(typeof(SecurityIdentifier));
        if ((!admins.Equals(owner) && !system.Equals(owner)) || (path==Root && !acl.AreAccessRulesProtected))
            throw new IOException("Неожиданный владелец или права папки: "+path);
        foreach (FileSystemAccessRule rule in acl.GetAccessRules(true,true,typeof(SecurityIdentifier)))
            if (rule.AccessControlType==AccessControlType.Allow && !admins.Equals(rule.IdentityReference)
                && !system.Equals(rule.IdentityReference) &&
                (rule.FileSystemRights & ~(FileSystemRights.ReadAndExecute | FileSystemRights.Synchronize))!=0)
                throw new IOException("Папка допускает постороннюю запись: "+path);
    }

    internal void VerifyRoot()
    {
        CheckVolume();
        VerifyFolder(Root);
        var marker = Path.Combine(Root,Marker);
        if (!File.Exists(marker) || File.GetAttributes(marker).HasFlag(FileAttributes.ReparsePoint) ||
            File.ReadAllText(marker)!="RebornServerW1")
            throw new IOException("Каталог занят. Выберите другой диск. Существующие файлы сохранены.");
    }
}
