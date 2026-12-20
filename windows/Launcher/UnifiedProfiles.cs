using System.Globalization;
using System.Text.Json;

internal sealed partial class LauncherForm
{
    private sealed record SourceProfile(string Source, long Id, string Username)
    {
        public override string ToString() => $"{Source.ToUpperInvariant()} · {Username} · {Id}";
    }

    private sealed record ProfileInventory(bool Migrated, SourceProfile[] Profiles);

    private async Task<bool> EnsureUnifiedProfilesAsync(bool interactive)
    {
        busy = true;
        table.Enabled = false;
        try
        {
            using var timeout = new CancellationTokenSource(TimeSpan.FromMinutes(3));
            var json = await offline.UnifiedProfilesAsync(AppContext.BaseDirectory, ["inventory"], timeout.Token);
            var inventory = JsonSerializer.Deserialize<ProfileInventory>(json,
                new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower })
                ?? throw new InvalidDataException("Profile inventory is unavailable.");
            if (inventory.Migrated || !inventory.Profiles.Any(profile => profile.Source == "lan"))
            {
                if (interactive) MessageBox.Show(this, T("Перенос профилей не требуется.", "Profile migration is not required."));
                return true;
            }
            var arguments = ChoosePrimaryProfile(inventory.Profiles);
            if (arguments is null) return false;
            var result = await offline.UnifiedProfilesAsync(AppContext.BaseDirectory, arguments, timeout.Token);
            using var report = JsonDocument.Parse(result);
            var skipped = report.RootElement.GetProperty("deck_import").GetProperty("skipped").GetArrayLength();
            MessageBox.Show(this, T($"Профили перенесены. Пропущено колод: {skipped}. Копии сохранены в Backups.",
                                    $"Profiles migrated. Decks skipped: {skipped}. Copies are in Backups."));
            return true;
        }
        catch (Exception error)
        {
            Log(error);
            MessageBox.Show(this, error.Message, T("Перенос профилей", "Profile migration"));
            return false;
        }
        finally
        {
            busy = false;
            table.Enabled = true;
            RefreshPlay();
        }
    }

    private string[]? ChoosePrimaryProfile(SourceProfile[] profiles)
    {
        using var dialog = new Form {
            Text = T("Единый профиль Offline и LAN", "Unified Offline and LAN profile"),
            ClientSize = new(535, 305), StartPosition = FormStartPosition.CenterParent,
            FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false, MinimizeBox = false
        };
        var primary = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Width = 480 };
        primary.Items.AddRange(profiles);
        var secondary = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Width = 480 };
        var decks = new CheckBox { AutoSize = true, Text = T("Перенести доступные колоды", "Import compatible decks"), Enabled = false };
        var history = new CheckBox { AutoSize = true, Text = T("Перенести историю матчей", "Import match history"), Enabled = false };
        var confirm = new Button { AutoSize = true, Text = T("Создать копии и перенести", "Back up and migrate"),
            DialogResult = DialogResult.OK, Enabled = false };
        var cancel = new Button { AutoSize = true, Text = T("Отмена", "Cancel"), DialogResult = DialogResult.Cancel };
        primary.SelectedIndexChanged += (_, _) =>
        {
            secondary.Items.Clear();
            secondary.Items.Add(T("Без вторичного профиля", "No secondary profile"));
            secondary.Items.AddRange(profiles.Where(profile => profile.Source != ((SourceProfile)primary.SelectedItem!).Source).ToArray());
            secondary.SelectedIndex = 0;
            confirm.Enabled = true;
        };
        secondary.SelectedIndexChanged += (_, _) =>
        {
            decks.Enabled = history.Enabled = secondary.SelectedItem is SourceProfile;
            decks.Checked = history.Checked = false;
        };
        var panel = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.TopDown, Padding = new(12) };
        panel.Controls.Add(new Label { AutoSize = true, MaximumSize = new(485, 0), Text = T(
            "Сохраняются ID, коллекция, ресурсы и прогресс основного профиля. Второе хранилище сохраняется в резервной копии. Старый лаунчер сможет использовать общий профиль в автономном режиме.",
            "The primary profile keeps its ID, collection, resources and progress. The other store is backed up. Older launchers can use the unified profile in Offline mode.") });
        panel.Controls.Add(new Label { AutoSize = true, Text = T("Основной профиль", "Primary profile") });
        panel.Controls.Add(primary);
        panel.Controls.Add(new Label { AutoSize = true, Text = T("Дополнительный перенос", "Optional import") });
        panel.Controls.Add(secondary);
        panel.Controls.Add(decks);
        panel.Controls.Add(history);
        panel.Controls.Add(confirm);
        panel.Controls.Add(cancel);
        dialog.Controls.Add(panel);
        dialog.CancelButton = cancel;
        if (ShowTavernDialog(dialog) != DialogResult.OK || primary.SelectedItem is not SourceProfile chosen) return null;
        var args = new List<string> { "migrate", chosen.Source, chosen.Id.ToString(CultureInfo.InvariantCulture) };
        if (secondary.SelectedItem is SourceProfile other && (decks.Checked || history.Checked))
        {
            args.AddRange(["--secondary", other.Source, "--old-id", other.Id.ToString(CultureInfo.InvariantCulture)]);
            if (decks.Checked) args.Add("--decks");
            if (history.Checked) args.Add("--history");
        }
        return args.ToArray();
    }
}
