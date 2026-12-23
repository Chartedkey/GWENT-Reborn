    private void AddVoiceMenu(ContextMenuStrip menu)
    {
        var voice = new ToolStripMenuItem(T("Озвучка", "Voice language"));
        var summary = new ToolStripMenuItem { Enabled = false };
        var original = new ToolStripMenuItem(T("Оригинальная", "Original"));
        var russian = new ToolStripMenuItem(T("Русская · вся коллекция", "Russian · full collection"));
        var previous = new ToolStripMenuItem(T("Ранее установленная озвучка", "Previous voice pack")) { Enabled = false };
        var install = new ToolStripMenuItem(T("Установить или обновить озвучку…", "Install or update Russian voice pack…"));
        var verify = new ToolStripMenuItem(T("Проверить целостность", "Verify files"));
        var remove = new ToolStripMenuItem(T("Удалить пакет…", "Remove pack…"));
        voice.DropDownItems.AddRange(new ToolStripItem[] {
            summary, new ToolStripSeparator(), original, russian, previous, new ToolStripSeparator(),
            install, verify, remove, new ToolStripSeparator(),
            new ToolStripMenuItem(T("Автономно и через Reborn Server", "Offline and on Reborn Server")) { Enabled = false }
        });
        voice.DropDownOpening += (_, _) =>
        {
            var folder = storage.PathFor("Dependencies/RebornVoice.C5");
            var extension = storage.PathFor("Dependencies/RebornVoice.C6");
            var updated = Directory.Exists(extension);
            var exists = Directory.Exists(folder) || updated;
            var version = updated ? "1.0.1" : "1.0.0";
            var total = updated ? 894 : 882;
            var active = preferences.VoicePilot;
            original.Checked = active == VoicePilotMode.Disabled;
            russian.Checked = active == VoicePilotMode.CollectionRu;
            previous.Visible = previous.Checked = !original.Checked && !russian.Checked;
            var count = 0;
            try
            {
                if (Directory.Exists(folder)) count = Directory.EnumerateFiles(folder, "*.ru.wav").Take(883).Count();
                if (updated) count += Directory.EnumerateFiles(extension, "*.ru.wav").Take(13).Count();
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { count = -1; }
            russian.Enabled = count == total && File.Exists(Path.Combine(folder, "SHA256SUMS"))
                && (!updated || File.Exists(Path.Combine(extension, "SHA256SUMS")));
            verify.Enabled = remove.Enabled = exists;
            summary.Text = !exists ? T("Русский пакет не установлен", "Russian pack not installed")
                : count < 0 ? T("Папка недоступна", "Folder unavailable")
                : T($"Пакет {version} · записей {count} / {total}", $"Pack {version} · {count} / {total} recordings");
        };
        original.Click += (_, _) => SelectVoice(VoicePilotMode.Disabled);
        russian.Click += (_, _) => SelectVoice(VoicePilotMode.CollectionRu);
        install.Click += (_, _) => BeginInvoke(new Action(() => ManageVoice("install-ru")));
        verify.Click += (_, _) => BeginInvoke(new Action(() => ManageVoice("verify-ru")));
        remove.Click += (_, _) => BeginInvoke(new Action(() => ManageVoice("remove-ru")));
        menu.Items.Add(voice);
    }

    private void SelectVoice(VoicePilotMode mode)
    {
        preferences = preferences with { VoicePilot = mode };
        WritePreferences();
        status.Text = T("Озвучка изменится при следующем запуске игры.", "Applies to the next game.");
    }

    private void ManageVoice(string command)
    {
        if (IsDisposed || Disposing || busy) return;
        string[] args = Array.Empty<string>();
        if (command == "install-ru")
        {
            using var picker = new OpenFileDialog { Filter = "Reborn Voice RU 1.0.0 / 1.0.1 (*.zip)|*.zip" };
            if (picker.ShowDialog(this) != DialogResult.OK) return;
            args = new[] { picker.FileName };
        }
        if (command == "remove-ru" && MessageBox.Show(this,
                T("Удалить русскую озвучку с этого компьютера?", "Remove Russian voice pack from this computer?"),
                Text, MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) != DialogResult.Yes)
            return;
        Perform(() =>
        {
            offline.ManageVoiceAsync(AppContext.BaseDirectory, command, args, CancellationToken.None).GetAwaiter().GetResult();
            if (command == "verify-ru")
                return T("Проверены все записи.", "All recordings verified.");
            Invoke(new Action(() =>
            {
                if (command == "install-ru") SelectVoice(VoicePilotMode.CollectionRu);
                else if (preferences.VoicePilot == VoicePilotMode.CollectionRu) SelectVoice(VoicePilotMode.Disabled);
            }));
            return command == "install-ru"
                ? T("Русская озвучка установлена и выбрана. ZIP можно удалить.", "Russian pack installed and selected. You can delete the ZIP.")
                : T("Пакет удалён.", "Pack removed.");
        });
    }
