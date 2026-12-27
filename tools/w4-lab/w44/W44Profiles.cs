using System.Text.Json;

internal sealed partial class LauncherForm
{
    private sealed record W44Deck(string Key, string Name)
    {
        public override string ToString() => Name;
    }

    private sealed record W44Row(long Id, string Name, string Token, bool Linked = false)
    {
        public override string ToString() => $"{Name} · {Id}";
    }

    private sealed record W44List(long? Active, W44Row[] Profiles, W44Row[] Archives, W44Deck[] Decks, string Catalog);
    private sealed record W44Reply(bool Saved, bool Refresh, string? Name);

    private async void ManageW44()
    {
        if (busy || lanProcess is not null || !packageVerified) return;
        busy = true;
        table.Enabled = false;
        try
        {
            async Task<R> Command<R>(params string[] args)
            {
                using var timeout = new CancellationTokenSource(TimeSpan.FromMinutes(2));
                var json = await offline.UnifiedProfilesAsync(AppContext.BaseDirectory, ["w44", .. args], timeout.Token);
                return JsonSerializer.Deserialize<R>(json, new JsonSerializerOptions { PropertyNameCaseInsensitive = true })
                       ?? throw new InvalidDataException("Profile response unavailable.");
            }
            var state = await Command<W44List>("list");
            if (IsDisposed) return;
            using var dialog = new Form {
                Text = T("Профили · W4", "Profiles · W4"),
                ClientSize = new(535, 500), StartPosition = FormStartPosition.CenterParent,
                FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false, MinimizeBox = false,
                AutoScaleMode = AutoScaleMode.Dpi, AutoScroll = true
            };
            var box = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.TopDown,
                WrapContents = false, AutoScroll = true, Padding = new(14) };
            dialog.Controls.Add(box);
            void Hint(string text) => box.Controls.Add(new Label {
                Text = text, AutoSize = true, MaximumSize = new(477,0), Margin = new(3,10,3,4) });
            ComboBox Picker(object[] rows)
            {
                var field = new ComboBox { Width = 475, DropDownStyle = ComboBoxStyle.DropDownList };
                field.Items.AddRange(rows);
                if (rows.Length > 0) field.SelectedIndex = 0;
                box.Controls.Add(field);
                return field;
            }
            Button ActionButton(string text, DialogResult result)
            {
                var btn = new Button { AutoSize = true, Text = text, DialogResult = result };
                box.Controls.Add(btn);
                return btn;
            }
            Hint(T("Новый локальный профиль · уровень 1, ресурсы 0, одна колода и 3 бочки. Серверная прогрессия W4 пока отключена.",
                   "New local profile · level 1, zero resources, one deck and 3 kegs. W4 server progression is still offline."));
            var name = new TextBox { Width = 475, MaxLength = 40, PlaceholderText = T("Игровое имя", "Player name") };
            box.Controls.Add(name);
            W44Deck? selected = null;
            var browse = ActionButton(T("Выбрать стартовую колоду…", "Choose a starter deck…"), DialogResult.None);
            browse.Width = 475;
            browse.AutoSize = false;
            browse.Height = 36;
            browse.UseMnemonic = false;
            var summary = new Label { AutoSize = true, MaximumSize = new(477,0) };
            box.Controls.Add(summary);
            var create = ActionButton(T("Создать и выбрать", "Create and select"), DialogResult.Yes);
            void RefreshCreate() => create.Enabled = selected != null && browse.Enabled && name.Text.Trim().Length > 0;
            RefreshCreate();
            name.TextChanged += (_,_) => RefreshCreate();
            browse.Click += async (_,_) =>
            {
                browse.Enabled = false;
                RefreshCreate();
                using var stop = new CancellationTokenSource();
                void Cancel(object? sender, FormClosedEventArgs e) => stop.Cancel();
                dialog.FormClosed += Cancel;
                try
                {
                    var library = await ReadLibrary<Library>(null, stop.Token);
                    if (stop.IsCancellationRequested || dialog.IsDisposed) return;
                    DisplayDecks(library, parent: dialog, choose: (deck, detail) =>
                    {
                        selected = state.Decks.Single(row => row.Key + ".json" == deck.File && row.Name == deck.Name);
                        browse.Text = selected.Name + T("  ·  Изменить…", "  ·  Change…");
                        summary.Text = detail;
                    });
                }
                catch (OperationCanceledException) when (stop.IsCancellationRequested) { }
                catch (Exception ex)
                {
                    Log(ex);
                    if (!dialog.IsDisposed && dialog.Visible)
                        MessageBox.Show(dialog, T("Не удалось открыть каталог колод.", "Cannot open the deck catalogue."));
                }
                finally
                {
                    dialog.FormClosed -= Cancel;
                    if (!dialog.IsDisposed) { browse.Enabled = true; RefreshCreate(); }
                }
            };
            Hint(T("Удалить с этого компьютера можно неактивный профиль. Сначала выберите другой профиль в предыдущем окне.",
                   "Only inactive profiles can be removed here. Switch profiles in the previous window first."));
            var old = Picker(state.Profiles.Where(p => p.Id != state.Active).ToArray());
            ActionButton(T("Удалить с компьютера…", "Remove from computer…"), DialogResult.No).Enabled = old.Items.Count > 0;
            Hint(T("Ранее удалённые профили · локальный архив", "Removed profiles · local archive"));
            var archived = Picker(state.Archives);
            ActionButton(T("Восстановить", "Restore"), DialogResult.Retry).Enabled = archived.Items.Count > 0;
            var close = ActionButton(T("Закрыть", "Close"), DialogResult.Cancel);
            dialog.CancelButton = close;
            string[] args;
            switch (ShowTavernDialog(dialog))
            {
                case DialogResult.Yes when selected != null:
                    args = ["create", state.Catalog, selected.Key, name.Text.Trim()];
                    break;
                case DialogResult.No when old.SelectedItem is W44Row target:
                    var warning = T($"Удалить «{target}» с этого компьютера? Сначала будет проверена копия в Backups. История и данные на сервере сохранятся.",
                                    $"Remove “{target}” from this computer? A copy in Backups will be verified first. History and server data will remain.");
                    if (MessageBox.Show(this, warning, T("Удаление профиля", "Remove profile"), MessageBoxButtons.YesNo,
                                        MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
                    args = ["remove", target.Id.ToString(System.Globalization.CultureInfo.InvariantCulture), target.Token];
                    break;
                case DialogResult.Retry when archived.SelectedItem is W44Row saved:
                    args = ["restore", saved.Id.ToString(System.Globalization.CultureInfo.InvariantCulture), saved.Token];
                    break;
                default: return;
            }
            var result = await Command<W44Reply>(args);
            if (!result.Saved) throw new InvalidDataException("Profile not saved.");
            profileName = result.Name;
            status.Text = result.Refresh ? T("Сохранено. Проверьте выбор профиля.", "Saved. Check the active profile.") :
                args[0] switch {
                    "create" => T("Создан локальный профиль с нулевым прогрессом.", "Created a local profile with zero progress."),
                    "remove" => T("Локальный профиль удалён. Копия проверена.", "Local profile removed. Backup verified."),
                    _ => T("Профиль восстановлен.", "Profile restored.")
                };
        }
        catch (Exception error)
        {
            Log(error);
            MessageBox.Show(this, error.Message, T("Профили · W4", "Profiles · W4"), MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
        finally
        {
            busy = false;
            table.Enabled = true;
            RefreshPlay();
        }
    }
}
