using System.Diagnostics;
using System.Text;
using System.Text.Json;
using Reborn;

internal sealed partial class LauncherForm
{
    internal const string PendingRestore = "Backups/Transactions/StorageE/pending.json";

    private sealed record OldInstallation(string name, string? version, string path, long? size,
        string user_data, bool safe, string reason)
    {
        public override string ToString() =>
            $"{name} · {version ?? "?"}\n{path}\n{size?.ToString("N0") ?? "?"} B · user data: {user_data}\n{reason}";
    }

    private sealed record QuarantineEntry(string id, string path, string? version)
    {
        public override string ToString() => $"{version ?? "?"} · {path}";
    }

    internal static string RunStorageMaintenance(PortableStorage storage, OfflineRuntime offline,
        string action, string? value = null)
    {
        using var session = offline.AcquireUpdateLock();
        if (action is "recover" or "restore" or "backup" or "quarantine")
        {
            var clients = Process.GetProcessesByName("Gwent");
            foreach (var client in clients) client.Dispose();
            if (clients.Length != 0) throw new InvalidOperationException("Close all GWENT sessions before maintenance.");
        }
        var package = AppContext.BaseDirectory;
        if (action == "quarantine") offline.VerifyPreparedForMaintenance(package);
        var info = new ProcessStartInfo(Path.Combine(package, "runtime", "python", "python.exe"))
        {
            UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
        };
        foreach (var item in new[] { "-I", "-B", Path.Combine(package, "tools", "storage_maintenance.py"),
            "--platform", "windows", "--root", storage.Root, action })
            info.ArgumentList.Add(item);
        if (value is not null) info.ArgumentList.Add(value);
        using var process = Process.Start(info) ?? throw new IOException("Cannot start storage maintenance.");
        var error = process.StandardError.ReadToEndAsync();
        var output = process.StandardOutput.ReadToEnd();
        process.WaitForExit();
        if (process.ExitCode != 0) throw new InvalidDataException(error.GetAwaiter().GetResult().Trim());
        return output.Trim();
    }

    private string Maintenance(string action, string? value = null)
    {
        PackageIntegrity.Verify(AppContext.BaseDirectory);
        try
        {
            return RunStorageMaintenance(storage, offline, action, value);
        }
        finally
        {
            // If recovery itself was interrupted, only the startup recovery
            // path may run next. Do not return control to the current session.
            if (File.Exists(storage.PathFor(PendingRestore))) restartRequired = true;
        }
    }

    private void AddMaintenanceMenu(ContextMenuStrip menu)
    {
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add(T("Создать резервную копию", "Create backup"), null, (_, _) =>
        {
            if (busy) return;
            using var picker = new SaveFileDialog { Filter = "ZIP (*.zip)|*.zip", AddExtension = true,
                DefaultExt = "zip", FileName = $"GWENT-Reborn-{DateTime.Now:yyyyMMdd-HHmmss}.zip" };
            if (picker.ShowDialog(this) == DialogResult.OK)
            {
                var path = picker.FileName;
                Perform(() => Maintenance("backup", path));
            }
        });
        menu.Items.Add(T("Восстановить резервную копию", "Restore backup"), null, (_, _) =>
        {
            if (busy) return;
            using var picker = new OpenFileDialog { Filter = "ZIP (*.zip)|*.zip", CheckFileExists = true };
            if (picker.ShowDialog(this) != DialogResult.OK ||
                !ConfirmMaintenance(T("Заменить текущий прогресс данными из ZIP? Перед заменой будет создана резервная копия.",
                    "Replace the current progress with this ZIP? A backup will be created before replacement."))) return;
            var path = picker.FileName;
            Perform(() =>
            {
                var result = Maintenance("restore", path);
                OnUi(() => MessageBox.Show(this, result, Text));
                return RestartToApply();
            });
        });
        menu.Items.Add(T("Найти и очистить старые установки", "Find and quarantine old installations"), null,
            (_, _) => ReviewOldInstallations());
        menu.Items.Add(T("Вернуть из карантина", "Restore from quarantine"), null, (_, _) => ReviewQuarantine());
    }

    private TResult OnUi<TResult>(Func<TResult> action) => (TResult)Invoke((Delegate)action);

    private bool ConfirmMaintenance(string details) =>
        MessageBox.Show(this, details, Text, MessageBoxButtons.YesNo,
            MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) == DialogResult.Yes;

    private void ReviewOldInstallations()
    {
        if (busy) return;
        Perform(() =>
        {
            var known = JsonSerializer.Deserialize<OldInstallation[]>(Maintenance("scan")) ?? [];
            var path = OnUi<string?>(() =>
            {
                var details = known.Length == 0 ? T("В известных путях ничего не найдено.", "No known paths found.")
                    : string.Join("\n\n", known.Select(entry => entry.ToString()));
                if (MessageBox.Show(this, details + "\n\n" + T("Проверить другую папку?", "Inspect another folder?"),
                        Text, MessageBoxButtons.YesNo, MessageBoxIcon.Information) != DialogResult.Yes) return null;
                using var picker = new FolderBrowserDialog();
                return picker.ShowDialog(this) == DialogResult.OK ? picker.SelectedPath : null;
            });
            if (path is null) return T("Очистка отменена.", "Cleanup cancelled.");
            var candidate = JsonSerializer.Deserialize<OldInstallation>(Maintenance("inspect", path))!;
            var approved = OnUi(() =>
            {
                if (candidate.safe) return ConfirmMaintenance(candidate + "\n\n" +
                    T("Переместить этот объект в обратимый карантин?", "Move this item to reversible quarantine?"));
                MessageBox.Show(this, candidate.ToString(), Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
                return false;
            });
            return approved ? T("Карантин: ", "Quarantine: ") + Maintenance("quarantine", path)
                : T("Файлы сохранены на месте.", "Files remain in place.");
        });
    }

    private void ReviewQuarantine()
    {
        if (busy) return;
        Perform(() =>
        {
            var records = JsonSerializer.Deserialize<QuarantineEntry[]>(Maintenance("quarantined")) ?? [];
            var chosen = OnUi<QuarantineEntry?>(() =>
            {
                if (records.Length == 0) return null;
                using var dialog = new Form { Text = T("Карантин", "Quarantine"), Width = 580, Height = 115,
                    StartPosition = FormStartPosition.CenterParent };
                var items = new ComboBox { Dock = DockStyle.Top, DropDownStyle = ComboBoxStyle.DropDownList };
                items.Items.AddRange(records);
                items.SelectedIndex = 0;
                var restore = new Button { Dock = DockStyle.Bottom, DialogResult = DialogResult.OK,
                    Text = T("Вернуть", "Restore") };
                dialog.Controls.Add(items);
                dialog.Controls.Add(restore);
                dialog.AcceptButton = restore;
                return ShowTavernDialog(dialog) == DialogResult.OK ? items.SelectedItem as QuarantineEntry : null;
            });
            if (chosen is null) return T("Восстановление отменено.", "Quarantine restore cancelled.");
            Maintenance("undo-quarantine", chosen.id);
            return T("Объект возвращён.", "Item restored.");
        });
    }
}
