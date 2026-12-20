using System.Text.Json;
using System.Reflection;
using Reborn;

internal sealed partial class LauncherForm : Form
{
    private record Preferences(bool Russian = true, int Difficulty = 1, int Deck = 0, bool Windowed = true,
        CardTextOptions? CardText = null, bool CheckOnStartup = true, bool AutoDownload = false,
        int Workers = SearchWorkers.Default, SearchSpeed Speed = SearchSpeed.Stock,
        PracticePace Pace = PracticePace.Original, bool ReceiveTestBuilds = false, RebornUiMode RebornUI = RebornUiMode.Off, string LastLanAddress = "",
        VoicePilotMode VoicePilot = VoicePilotMode.Disabled, long? LinkedPlayer = null, bool TavernEffects = true);

    private CardTextOptions CardText => preferences.CardText ?? new();


    private readonly ClientStore store;
    private readonly OfflineRuntime offline;
    private readonly ComboBox difficulty = Picker("Easy", "Normal", "Hard", "Impossible");
    private readonly ComboBox speed = Picker();
    private static readonly int[] WorkerModes = [SearchWorkers.Default, 2, 4, 6, SearchWorkers.Automatic];
    private readonly ComboBox workers = Picker("1", "2", "4", "6", "Auto");
    private readonly ComboBox pace = Picker();
    private readonly GroupBox aiSettings = new() { Size = new(420, 151), Padding = new(8) };
    private readonly Label difficultyLabel = new(), workersLabel = new(), speedLabel = new(), paceLabel = new();
    private readonly ComboBox deck = Picker("Historical roster", "Practice roster");
    private readonly ComboBox language = Picker("Русский", "English");
    private readonly CheckBox windowed = new() { AutoSize = true };
    private readonly Label status = new() { AutoSize = true, ForeColor = Color.Gainsboro };
    private readonly TableLayoutPanel table = new() { Dock = DockStyle.Fill, ColumnCount = 1, Padding = new(24),
        AutoScroll = true };
    private readonly Button collectLogs = new() { AutoSize = true, ForeColor = Color.WhiteSmoke,
        BackColor = Color.FromArgb(46, 53, 61), FlatStyle = FlatStyle.Flat };
    private readonly ProgressBar preparation = new() { Width = 440, Visible = false };
    internal static readonly ReleaseVersion Installed = ReleaseVersion.Parse(
        typeof(LauncherForm).Assembly.GetCustomAttribute<AssemblyInformationalVersionAttribute>()!.InformationalVersion);
    private bool packageVerified;
    private Button? play;
    private Label? gameGate;
    private readonly System.Windows.Forms.Timer readiness = new() { Interval = 1000 };
    private CancellationTokenSource? activeSession;
    private bool closeAfterSession;
    private bool restartRequired;
    private bool busy;
    private bool loading;
    private Preferences preferences;

    public LauncherForm(PortableStorage storage, bool legacyExists = false, bool storageB2 = false)
    {
        this.storage = storage;
        this.legacyExists = legacyExists;
        this.storageB2 = storageB2;
        versions = new PortableVersions(storage);
        migration = new PortableMigration(storage, PortableMigration.DefaultRoot);
        store = new ClientStore(storage.PathFor("Original"), storage);
        offline = new OfflineRuntime(storage.Root, storage);
        packageVerified = true;
        preferences = LoadPreferences();
        Text = $"GWENT: Reborn {Installed}";
        ClientSize = new(610, 610);
        MinimumSize = new(530, 580);
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Color.FromArgb(26, 30, 35);
        ForeColor = Color.WhiteSmoke;
        Font = new("Segoe UI", 10);
        Controls.Add(table);
        var footer = new FlowLayoutPanel { Dock = DockStyle.Bottom, AutoSize = true, Padding = new(24, 0, 0, 6) };
        footer.Controls.Add(collectLogs);
        Controls.Add(footer);
        collectLogs.Click += async (_, _) => await CollectLogsAsync();
        Shown += async (_, _) =>
        {
            try
            {
                if (Directory.Exists(storage.PathFor("Cache/DiagnosticExports")))
                    await RunDiagnosticExportAsync(prune: true);
            }
            catch (Exception error) { Log(error); }
        };
        var settings = new TableLayoutPanel { ColumnCount = 2, RowCount = 4, Dock = DockStyle.Fill };
        settings.ColumnStyles.Add(new(SizeType.Absolute, 173));
        settings.ColumnStyles.Add(new(SizeType.Percent, 100));
        for (int row = 0; row < settings.RowCount; row++)
            settings.RowStyles.Add(new(SizeType.Percent, 25));
        foreach (var (label, picker) in new[] { (difficultyLabel, difficulty), (workersLabel, workers),
            (speedLabel, speed), (paceLabel, pace) })
        {
            label.AutoSize = true;
            label.Anchor = AnchorStyles.Left;
            picker.Dock = DockStyle.Fill;
            settings.Controls.Add(label);
            settings.Controls.Add(picker);
        }
        aiSettings.Controls.Add(settings);
        aiSettings.ForeColor = ForeColor;
        Build();
        if (storageB2)
        {
            InstallHome(footer);
            Disposed += (_, _) => aiSettings.Dispose();
        }
        readiness.Tick += (_, _) => RefreshPlay();
        readiness.Start();
        if (storageB2)
            Shown += async (_, _) =>
            {
                if (preferences.CheckOnStartup) await CheckUpdates(startup: true);
                if (!busy && !IsDisposed && lanProcess is null && preferences.LinkedPlayer is null &&
                    packageVerified && offline.LaunchBlocker() is null)
                    await ReadProfileCatalogAsync(silent: true);
                if (!busy && !IsDisposed && lanProcess is null && preferences.LinkedPlayer is long saved &&
                    packageVerified && offline.LaunchBlocker() is null)
                {
                    if ((await ReadProfileCatalogAsync())?.ActiveId == saved && !IsDisposed)
                    {
                        try { StartLan("linked", "", "", "", false, saved); }
                        catch (Exception) { lanStatus.Text = T("Reborn Server недоступен", "Reborn Server unavailable"); }
                    }
                    else lanStatus.Text = T("Выбран другой профиль. Автономная игра.", "Different profile. Offline play.");
                }
            };
        FormClosing += (_, e) =>
        {
            if (!busy) return;
            e.Cancel = true;
            if (activeSession is null) return;
            closeAfterSession = true;
            activeSession.Cancel();
        };
        FormClosed += (_, _) => { readiness.Dispose(); StopLan(); };
    }

    private string T(string ru, string en) => preferences.Russian ? ru : en;
    private readonly PortableStorage storage;
    private readonly bool legacyExists;
    private readonly bool storageB2;
    private readonly PortableVersions versions;
    private readonly PortableMigration migration;
    private string PreferencesPath => storage.PathFor("Settings/Launcher.json");

    internal static void VerifySettings(string screenshot)
    {
        var directory = Directory.CreateTempSubdirectory("reborn-settings-");
        var storage = new PortableStorage(directory.FullName);
        storage.Initialize();
        var path = storage.PathFor("Settings/Launcher.json");
        try
        {
            File.WriteAllText(path, """
                {"Russian":true,"Difficulty":2,"Deck":2,"Windowed":false,"Channel":0,
                 "CheckOnStartup":false,"AutoDownload":true,"Workers":4,"Speed":2}
                """);
            using (var legacy = new LauncherForm(storage))
            {
                if (legacy.difficulty.SelectedIndex != 2 || legacy.workers.SelectedItem is not "4" ||
                    legacy.speed.SelectedIndex != (int)SearchSpeed.Fast ||
                    legacy.pace.SelectedIndex != (int)PracticePace.Original ||
                    legacy.preferences.Deck != 2 || legacy.preferences.Windowed ||
                    legacy.preferences.CheckOnStartup || !legacy.preferences.AutoDownload || legacy.preferences.ReceiveTestBuilds)
                    throw new InvalidDataException("Legacy preferences were not preserved.");
                legacy.workers.SelectedIndex = Array.IndexOf(WorkerModes, SearchWorkers.Automatic);
                legacy.speed.SelectedIndex = (int)SearchSpeed.Balanced;
                legacy.pace.SelectedIndex = (int)PracticePace.Fast;
                legacy.preferences = legacy.preferences with { ReceiveTestBuilds = true };
                legacy.WritePreferences();

            }
            using var saved = JsonDocument.Parse(File.ReadAllText(path));
            if (saved.RootElement.TryGetProperty("Channel", out _))
                throw new InvalidDataException("The legacy update channel is still persisted.");

            using (var reloaded = new LauncherForm(storage))
            {
                if (reloaded.difficulty.SelectedIndex != 2 || reloaded.workers.SelectedItem is not "Авто" ||
                    reloaded.speed.SelectedIndex != (int)SearchSpeed.Balanced ||
                    reloaded.pace.SelectedIndex != (int)PracticePace.Fast || !reloaded.preferences.ReceiveTestBuilds)
                    throw new InvalidDataException("AI preferences did not survive a fresh launcher instance.");
                reloaded.Show();
                reloaded.Refresh();
                var group = reloaded.aiSettings;
                var grid = group.Controls[0];
                if (group.Width < 400 || group.Height < 100 ||
                    grid.Controls.Cast<Control>().Any(control => !control.Visible ||
                        !grid.ClientRectangle.Contains(control.Bounds)))
                    throw new InvalidDataException($"AI settings are clipped or hidden ({group.Size}, grid {grid.Size}).");
                using var image = new Bitmap(group.Width, group.Height);
                group.DrawToBitmap(image, group.ClientRectangle);
                image.Save(screenshot, System.Drawing.Imaging.ImageFormat.Png);
            }

            File.WriteAllText(storage.PathFor("Core/active-version"), $"{Installed}\n{new string('0', 64)}\n");
            using (var lanLauncher = new LauncherForm(storage, storageB2: true))
            {
                lanLauncher.Build();
                if (lanLauncher.lanAddress.IsDisposed || lanLauncher.lanCode.IsDisposed || lanLauncher.lanStatus.IsDisposed || lanLauncher.lanTrust.IsDisposed)
                    throw new InvalidDataException("Changing launcher language disposed the LAN controls.");
            }

            File.WriteAllText(path, """{"Difficulty":99,"Deck":-1,"Workers":3,"Speed":99,"Pace":99}""");
            using var invalid = new LauncherForm(storage);
            if (invalid.preferences is not { Difficulty: 3, Deck: 0, Workers: SearchWorkers.Default,
                Speed: SearchSpeed.Stock, Pace: PracticePace.Original })
                throw new InvalidDataException("Invalid stored options were not normalized before use.");
        }
        finally { directory.Delete(recursive: true); }
    }

    private void Build()
    {
        loading = true;
        collectLogs.Text = T("Собрать журналы", "Collect logs");
        table.SuspendLayout();
        var previous = table.Controls.Cast<Control>().ToArray();
        table.Controls.Clear();
        foreach (var control in previous)
            if (control != status && control != preparation && control != aiSettings &&
                control != deck && control != language && control != windowed &&
                control != lanAddress && control != lanCode && control != lanStatus && control != lanTrust)
                control.Dispose();

        table.Controls.Add(new Label { Text = "GWENT: Reborn", AutoSize = true,
            Font = new(Font.FontFamily, 27, FontStyle.Bold), ForeColor = Color.FromArgb(237, 199, 116) });
        if (!storageB2) table.Controls.Add(new Label { Text = T("Сервер остановлен. Доступна подготовка клиента.", "Server stopped. Client preparation is available."), AutoSize = true });
        if (legacyExists && !storageB2)
            table.Controls.Add(new Label { AutoSize = true, MaximumSize = new(535, 0), Text = T(
                "Обнаружена прежняя установка. Эта сборка использует отдельные профили и настройки.",
                "An earlier installation was found. This build uses separate profiles and settings.") });
        table.Controls.Add(new Label { AutoSize = true, Text = $"{Installed} · Windows" });
        if (storageB2 && migration.CanOffer)
        {
            AddButton("Импортировать прежние профили", "Import legacy profiles", ImportProfiles);
            AddButton("Продолжить с новой установкой", "Continue with a clean installation", () =>
                Perform(() => { migration.ContinueClean(); return RestartToApply(); }));
        }
        table.Controls.Add(status);
        table.Controls.Add(preparation);
        play = AddButton("Играть", "Play", Play);
        gameGate = new Label { AutoSize = true, MaximumSize = new(535, 0) };
        table.Controls.Add(gameGate);
        aiSettings.Text = T("Настройки ИИ", "AI settings");
        difficultyLabel.Text = T("Сложность", "Difficulty");
        workersLabel.Text = T("Поисковые процессы", "Search workers");
        speedLabel.Text = T("Скорость поиска", "Search speed");
        paceLabel.Text = T("Темп Practice", "Practice pace");
        workers.Items[WorkerModes.Length - 1] = T("Авто", "Auto");
        speed.Items.Clear();
        speed.Items.AddRange([
            T("Штатная", "Stock"),
            T("Молниеносная · 1 с", "Lightning · 1 s"),
            T("Быстрая · 3 с", "Fast · 3 s"),
            T("Сбалансированная · 5 с", "Balanced · 5 s"),
            T("Вдумчивая · 10 с", "Deliberate · 10 s"),
            T("Максимум · 20–30 с", "Maximum · 20–30 s")
        ]);
        pace.Items.Clear();
        pace.Items.AddRange([T("Оригинальный", "Original"), T("Ускоренный", "Fast")]);
        void Section(string ru, string en)
        {
            if (storageB2) table.Controls.Add(new Label { AutoSize = true, ForeColor = Color.Goldenrod,
                Margin = new Padding(3,14,3,5), Text = T(ru,en) });
        }
        if (!storageB2) table.Controls.Add(aiSettings);
        else AddButton("Боты…", "Bots…", EditBots);
        Section("Игровое окружение", "Game environment");
        AddButton("Импортировать архив клиента", "Import client archive", Import);
        AddButton("Подготовить окружение", "Prepare environment", StartPreparation);
        AddButton("Проверить целостность", "Verify integrity", () => Perform(() =>
        {
            var packageFiles = PackageIntegrity.Verify(AppContext.BaseDirectory);
            packageVerified = true;
            var clientFiles = Directory.Exists(store.Current) ? store.Verify() : 0;
            return T($"Файлы программы: {packageFiles}. Файлы клиента: {clientFiles}.",
                $"Program files: {packageFiles}. Client files: {clientFiles}.");
        }));
        AddButton("Диагностика локального TLS", "Local TLS diagnostics", Diagnose);
        AddButton("Открыть папку игры", "Open game folder", () => OpenFolder(storage.Root));
        AddButton("Открыть папку журналов", "Open logs", () => OpenFolder(storage.PathFor("Logs")));
        var storageMenu = new ContextMenuStrip();
        storageMenu.Items.Add(T("Проверить комплектность", "Check archived dependencies"), null, (_, _) => DependencyAction("check"));
        storageMenu.Items.Add(T("Скачать недостающие файлы", "Download missing archives"), null, (_, _) => DependencyAction("download"));
        storageMenu.Items.Add(T("Импортировать зависимости", "Import dependencies"), null, (_, _) => ChooseDependencies());
        storageMenu.Items.Add(T("Экспортировать зависимости", "Export dependencies"), null, (_, _) => ExportDependencies());
        storageMenu.Items.Add(T("Открыть папку зависимостей", "Open dependencies folder"), null, (_, _) =>
            OpenFolder(storage.PathFor("Dependencies")));
        AddMaintenanceMenu(storageMenu);
        var storageButton = AddButton("Хранилище", "Storage", () => { });
        storageButton.ContextMenuStrip = storageMenu;
        storageButton.Click += (_, _) => storageMenu.Show(storageButton, 0, storageButton.Height);
        storageButton.Disposed += (_, _) => storageMenu.Dispose();
        AddButton("Восстановить компоненты", "Repair components", StartPreparation);
        AddButton("Восстановить предыдущую копию", "Restore previous copy", () => Perform(() =>
        {
            store.Restore();
            offline.Remove();
            return T("Копия восстановлена.", "Client copy restored.");
        }));
        Section("Профили и подключение", "Profiles and connection");
        AddButton("Локальные профили", "Local profiles", ManageProfiles);
        if (storageB2)
        {
            AddButton("Режим игры…", "Play mode…", ChooseLanMode);
            table.Controls.Add(lanAddress);
            table.Controls.Add(lanCode);
            table.Controls.Add(lanTrust);
            table.Controls.Add(lanStatus);
            AddButton("Синхронизация…", "Sync profile…", SyncProfile);
        }
        if (storageB2)
        {
            Section("Обслуживание", "Maintenance");
            AddButton("Проверить обновления", "Check for updates", async () => await CheckUpdates());
            AddButton("Установить пакет из CI", "Install a CI package", InstallLocalUpdate);
            if (versions.CanRollback)
                AddButton("Откатить версию программы", "Roll back program version", () => Perform(() =>
                {
                    versions.Rollback(Installed);
                    return RestartToApply();
                }));
            var testBuilds = new CheckBox { AutoSize = true, Checked = preferences.ReceiveTestBuilds,
                Text = T("Получать тестовые сборки", "Receive test builds") };
            testBuilds.CheckedChanged += (_, _) =>
            {
                preferences = preferences with { ReceiveTestBuilds = testBuilds.Checked };
                WritePreferences();
            };
            table.Controls.Add(testBuilds);

        }
        AddButton("История матчей", "Match history", ShowHistory);
        Section("Локализация, модули и игра", "Localization, modules and game");
        AddLocalizationMenu();
        AddButton("Экспорт аудита локализации", "Export localization audit", ExportLocalization);
        table.Controls.Add(new Label { Text = T("Колоды ИИ", "AI deck selection"), AutoSize = true });
        deck.Items.Clear();
        deck.Items.AddRange([T("Историческая библиотека", "Historical roster"), T("Зеркальная колода", "Mirror deck"),
            T("Случайная фракция", "Surprise faction")]);
        table.Controls.Add(deck);
        windowed.Text = T("Оконный режим", "Windowed mode");
        table.Controls.Add(windowed);
        table.Controls.Add(language);
        AddButton("Удалить рабочую копию", "Remove working copy", Remove);
        AddButton("Выход", "Exit", Close);

        difficulty.SelectedIndexChanged -= SavePreferences;
        speed.SelectedIndexChanged -= SavePreferences;
        workers.SelectedIndexChanged -= SavePreferences;
        pace.SelectedIndexChanged -= SavePreferences;
        deck.SelectedIndexChanged -= SavePreferences;
        windowed.CheckedChanged -= SavePreferences;
        language.SelectedIndexChanged -= ChangeLanguage;
        difficulty.SelectedIndex = Math.Clamp(preferences.Difficulty, 0, 3);
        speed.SelectedIndex = Enum.IsDefined(preferences.Speed) ? (int)preferences.Speed : (int)SearchSpeed.Stock;
        workers.SelectedIndex = Math.Max(0, Array.IndexOf(WorkerModes, preferences.Workers));
        pace.SelectedIndex = Enum.IsDefined(preferences.Pace) ? (int)preferences.Pace : (int)PracticePace.Original;
        deck.SelectedIndex = Math.Clamp(preferences.Deck, 0, 2);
        windowed.Checked = preferences.Windowed;
        language.SelectedIndex = preferences.Russian ? 0 : 1;
        difficulty.SelectedIndexChanged += SavePreferences;
        speed.SelectedIndexChanged += SavePreferences;
        workers.SelectedIndexChanged += SavePreferences;
        pace.SelectedIndexChanged += SavePreferences;
        deck.SelectedIndexChanged += SavePreferences;
        windowed.CheckedChanged += SavePreferences;
        language.SelectedIndexChanged += ChangeLanguage;
        status.Text = T("Приложение готово к диагностике.", "Diagnostics available.");
        table.ResumeLayout();
        loading = false;
        RefreshPlay();
    }

    private void RefreshPlay()
    {
        if (play is null || gameGate is null || busy) { tavern?.Sync(); return; }
        var blocker = File.Exists(storage.PathFor(PendingRestore)) ? "restore" : offline.LaunchBlocker();
        play.Enabled = packageVerified && blocker is null && (!lanDesired || lanConnection is not null);
        gameGate.Text = blocker switch
        {
            "restore" => T("Перезапустите лаунчер для восстановления данных.", "Restart the launcher to recover your data."),
            "preparation" => T("Сначала подготовьте игровое окружение.", "Prepare the game environment first."),
            _ => T("Готово к локальному запуску.", "Ready for local play.")
        };
        tavern?.Sync();
    }

    private void AddLocalizationMenu()
    {
        var menu = new ContextMenuStrip();
        var button = AddButton("Локализация карт", "Card localization", () => { });
        button.ContextMenuStrip = menu;
        button.Click += (_, _) => menu.Show(button, 0, button.Height);
        button.Disposed += (_, _) => menu.Dispose();
        menu.Items.Add(T("Русский для карт", "Russian cards"), null, (_, _) => SaveText(new()));
        menu.Items.Add(T("Английский для карт", "English cards"), null, (_, _) => SaveText(CardTextOptions.English));
        AddToggle(T("Русские названия", "Russian names"), () => CardText.Names, value => CardText with { Names = value });
        AddToggle(T("Русские способности", "Russian abilities"), () => CardText.Descriptions, value => CardText with { Descriptions = value });
        AddToggle(T("Русские категории и термины", "Russian categories and terms"), () => CardText.Terms, value => CardText with { Terms = value });
        if (storageB2)
        {
            var voice = new ToolStripMenuItem(T("Пилот озвучки…", "Voice pilot…"));
            foreach (var choice in new[] {
                (VoicePilotMode.Disabled, T("Disabled · Оригинальная", "Disabled · Original")),
                (VoicePilotMode.EnWem, "EN WEM"), (VoicePilotMode.RuPcm, "RU PCM") })
            {
                var option = new ToolStripMenuItem(choice.Item2);
                menu.Opening += (_, _) => option.Checked = preferences.VoicePilot == choice.Item1;
                option.Click += (_, _) =>
                {
                    preferences = preferences with { VoicePilot = choice.Item1 };
                    WritePreferences();
                    status.Text = T("Режим озвучки применяется в следующем автономном сеансе.",
                        "Voice mode applies to the next offline game session.");
                };
                voice.DropDownItems.Add(option);
            }
            // Let the drop-down finish processing the click before starting a modal message loop.
            voice.DropDownItems.Add(T("Импортировать частный ZIP…", "Import private ZIP…"), null, (_, _) =>
                BeginInvoke(new Action(ImportVoicePilot)));
            menu.Items.Add(voice);
        }
        menu.Items.Add(T("Сверить оригинальный пакет", "Verify original language data"), null, (_, _) => Perform(() =>
        {
            var count = offline.VerifyCardLocalization();
            return T($"Проверено текстовых ключей: {count}.", $"Verified localization keys: {count}.");
        }));
        void AddToggle(string title, Func<bool> enabled, Func<bool, CardTextOptions> update)
        {
            var item = new ToolStripMenuItem(title) { CheckOnClick = true };
            menu.Opening += (_, _) => item.Checked = enabled();
            item.Click += (_, _) => SaveText(update(item.Checked));
            menu.Items.Add(item);
        }

        void SaveText(CardTextOptions options)
        {
            preferences = preferences with { CardText = options };
            WritePreferences();
            status.Text = T("Язык карточек изменится при следующем запуске игры.",
                "Card language applies at the next game launch.");
        }
    }

    private void ImportVoicePilot()
    {
        if (IsDisposed || Disposing || busy) return;
        using var picker = new OpenFileDialog { Filter = "Voice C.1 ZIP (*.zip)|*.zip" };
        if (picker.ShowDialog(this) != DialogResult.OK) return;
        var archive = picker.FileName;
        Perform(() =>
        {
            offline.ImportVoicePilotAsync(AppContext.BaseDirectory, archive, CancellationToken.None)
                .GetAwaiter().GetResult();
            return T("Частный пакет Voice C.1 проверен и сохранён.", "Private Voice C.1 package verified and saved.");
        });
    }

    private void ExportLocalization()
    {
        if (!Directory.Exists(store.Current))
        {
            status.Text = T("Для экспорта нужен импортированный клиент.", "Import the client before exporting.");
            return;
        }
        using var picker = new SaveFileDialog { Filter = "ZIP (*.zip)|*.zip", FileName = "GWENT-Reborn-localization-audit.zip" };
        if (picker.ShowDialog(this) != DialogResult.OK) return;
        var path = picker.FileName;
        Perform(() =>
        {
            using var timeout = new CancellationTokenSource(TimeSpan.FromMinutes(2));
            offline.ExportLocalizationAsync(AppContext.BaseDirectory, store.Current, path, timeout.Token)
                .GetAwaiter().GetResult();
            return T("Реестр с исходными текстами сохранён локально.", "The audit and original texts were saved locally.");
        });
    }

    private async void Play()
    {
        if (busy || !packageVerified || offline.LaunchBlocker() is not null) return;
        var connection = lanConnection;
        if (lanDesired && connection is null) return;
        var runtime = connection is null ? offline : new OfflineRuntime(storage.Root, storage, lanProfile: true);
        var catalog = await ReadProfileCatalogAsync(runtime);
        if (catalog is null || IsDisposed || connection != lanConnection) return;

        string? username = null;
        if (catalog.Profiles.Length == 0)
        {
            if (connection is not null) return;
            username = AskForFirstProfile();
            if (username is null) return;
        }
        else if (catalog.ActiveId is null)
        {
            if (connection is null) ShowProfiles(catalog);
            return;
        }

        var session = new CancellationTokenSource();
        activeSession = session;
        Perform(() =>
        {
            if (username is not null)
            {
                using var registration = CancellationTokenSource.CreateLinkedTokenSource(session.Token);
                registration.CancelAfter(TimeSpan.FromMinutes(2));
                offline.CreateProfileAsync(AppContext.BaseDirectory, username, registration.Token).GetAwaiter().GetResult();
                profileName = username;
            }
            string? sync=null;
            bool linked=preferences.LinkedPlayer is long saved && connection!=null && lanPlayer==saved;
            var results = runtime.PlayAsync(AppContext.BaseDirectory, preferences.Difficulty, preferences.Deck,
                preferences.Windowed, session.Token, CardText, ResolveSearchWorkers(), preferences.Speed,
                preferences.Pace, RebornUiMode.Off, preferences.Russian, connection, preferences.VoicePilot,linked ? code=>sync=code : null).GetAwaiter().GetResult();
            return T($"Сеанс завершён. Новых записей: {results}.", $"Session ended. New match records: {results}.")+(sync==null?"":" "+SyncNotice(sync));
        });
    }

    internal bool VerifyFirstProfileCancel() => AskForFirstProfile(probeCancel: true) is null;

    private string? AskForFirstProfile(bool probeCancel = false)
    {
        using var dialog = new Form { Text = T("Локальный профиль", "Local profile"),
            ClientSize = new(420, 115), StartPosition = FormStartPosition.CenterParent,
            FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false, MinimizeBox = false };
        var nickname = new TextBox { Left = 12, Top = 32, Width = 395, MaxLength = 40 };
        var confirm = new Button { Left = 12, Top = 67, AutoSize = true, Enabled = false,
            Text = T("Создать профиль", "Create profile"), DialogResult = DialogResult.OK };
        var cancel = new Button { Left = 174, Top = 67, AutoSize = true,
            Text = T("Отмена", "Cancel"), DialogResult = DialogResult.Cancel };
        nickname.TextChanged += (_, _) => confirm.Enabled = !string.IsNullOrWhiteSpace(nickname.Text);
        dialog.Controls.AddRange([new Label { Left = 12, Top = 12, AutoSize = true,
            Text = T("Игровой никнейм", "In-game nickname") }, nickname, confirm, cancel]);
        dialog.AcceptButton = confirm;
        dialog.CancelButton = cancel;
        dialog.ActiveControl = nickname;
        if (probeCancel)
            dialog.Shown += (_, _) => dialog.BeginInvoke((Action)(() =>
            {
                nickname.Text = "Ведьмак-42";
                cancel.PerformClick();
            }));
        return ShowTavernDialog(dialog) == DialogResult.OK ? nickname.Text.Trim() : null;
    }

    private int ResolveSearchWorkers() => ResolveSearchWorkers(preferences.Workers);

    private int ResolveSearchWorkers(int mode)
    {
        ulong availableMemory = 0;
        if (mode == SearchWorkers.Automatic)
        {
            try { availableMemory = new Microsoft.VisualBasic.Devices.ComputerInfo().AvailablePhysicalMemory; }
            catch (InvalidOperationException error) { Log(error); }
        }
        return SearchWorkers.Resolve(mode, Environment.ProcessorCount, availableMemory);
    }

    private static ComboBox Picker(params string[] values)
    {
        var picker = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Width = 260 };
        picker.Items.AddRange(values);
        return picker;
    }

    private Button AddButton(string ru, string en, Action action)
    {
        var button = new Button { Text = T(ru, en), AutoSize = true, ForeColor = Color.WhiteSmoke,
            BackColor = Color.FromArgb(46, 53, 61), FlatStyle = FlatStyle.Flat };
        button.Click += (_, _) => action();
        table.Controls.Add(button);
        return button;
    }

    private async Task CollectLogsAsync()
    {
        if (!collectLogs.Enabled) return;
        collectLogs.Enabled = false;
        try
        {
            await RunDiagnosticExportAsync();
            if (!IsDisposed) OpenFolder(storage.PathFor("Cache/DiagnosticExports"));
        }
        catch (Exception error)
        {
            Log(error);
            if (!IsDisposed) MessageBox.Show(this, T("Не удалось собрать журналы. Проверьте launcher.log.",
                "Could not collect logs. See launcher.log."), Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
        finally { if (!IsDisposed) collectLogs.Enabled = true; }
    }

    private Task RunDiagnosticExportAsync(bool prune = false) => Task.Run(async () =>
    {
        var package = AppContext.BaseDirectory;
        PackageIntegrity.Verify(package);
        var info = new System.Diagnostics.ProcessStartInfo(Path.Combine(package, "runtime", "python", "python.exe"))
        {
            UseShellExecute = false, CreateNoWindow = true,
            WorkingDirectory = package
        };
        foreach (var argument in new[] { "-I", "-B", Path.Combine(package, "tools", "diagnostic_export.py"),
                     "--platform", "Windows", "--root", storage.Root, "--version", Installed.ToString() })
            info.ArgumentList.Add(argument);
        if (prune) info.ArgumentList.Add("--prune");
        using var process = System.Diagnostics.Process.Start(info) ?? throw new IOException("Diagnostics could not start.");
        using var timeout = new CancellationTokenSource(TimeSpan.FromMinutes(2));
        try { await process.WaitForExitAsync(timeout.Token); }
        finally { if (!process.HasExited) process.Kill(entireProcessTree: true); }
        if (process.ExitCode != 0) throw new IOException("Diagnostic archive could not be created.");
    });

    private static void OpenFolder(string directory) =>
        System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(directory) { UseShellExecute = true });

    private void ChooseDependencies()
    {
        if (busy) return;
        var choice = MessageBox.Show(this, T("Да — выбрать папку, Нет — выбрать файл.",
            "Yes opens a folder picker. No opens a file picker."), Text, MessageBoxButtons.YesNoCancel);
        string source;
        if (choice == DialogResult.Yes)
        {
            using var picker = new FolderBrowserDialog();
            if (picker.ShowDialog(this) != DialogResult.OK) return;
            source = picker.SelectedPath;
        }
        else if (choice == DialogResult.No)
        {
            using var picker = new OpenFileDialog { CheckFileExists = true };
            if (picker.ShowDialog(this) != DialogResult.OK) return;
            source = picker.FileName;
        }
        else return;

        DependencyAction("import", source);
    }

    private void ExportDependencies()
    {
        if (busy) return;
        using var picker = new FolderBrowserDialog
        {
            Description = T("Выберите место для папки личного архива.", "Select a parent folder for the personal archive.")
        };
        if (picker.ShowDialog(this) != DialogResult.OK) return;
        var path = Path.TrimEndingDirectorySeparator(picker.SelectedPath);
        DependencyAction("export", Path.GetFileName(path) == "GWENT Reborn Archive"
            ? path : Path.Combine(path, "GWENT Reborn Archive"));
    }

    private void DependencyAction(string action, string? path = null)
    {
        if (busy) return;
        activeSession = new CancellationTokenSource();
        var token = activeSession.Token;
        IProgress<string> progress = new Progress<string>(line =>
        {
            if (!busy || IsDisposed) return;
            status.Text = line;
            preparation.Style = ProgressBarStyle.Marquee;
            preparation.Visible = true;
        });
        Perform(() =>
        {
            PackageIntegrity.Verify(AppContext.BaseDirectory);
            var info = new System.Diagnostics.ProcessStartInfo(
                Path.Combine(AppContext.BaseDirectory, "runtime", "python", "python.exe"))
            {
                UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardOutput = true, RedirectStandardError = true,
                StandardOutputEncoding = System.Text.Encoding.UTF8,
                StandardErrorEncoding = System.Text.Encoding.UTF8
            };
            foreach (var argument in new[] { "-B", Path.Combine(AppContext.BaseDirectory, "tools", "dependency_archive.py"),
                "--registry", Path.Combine(AppContext.BaseDirectory, PortableStorage.RegistryName),
                "--platform", "windows", "--root", storage.Root, action })
                info.ArgumentList.Add(argument);
            if (path is not null) info.ArgumentList.Add(path);
            using var log = new StreamWriter(storage.PathFor("Logs/dependencies.log"), append: false);
            using var process = System.Diagnostics.Process.Start(info) ?? throw new IOException("Cannot start storage tool.");
            using var stop = token.Register(() =>
            {
                try { if (!process.HasExited) process.Kill(entireProcessTree: true); }
                catch (InvalidOperationException) { }
                catch (System.ComponentModel.Win32Exception) { }
            });
            var errors = process.StandardError.ReadToEndAsync();
            while (process.StandardOutput.ReadLine() is { } line)
            {
                log.WriteLine(line);
                if (line.EndsWith(" …", StringComparison.Ordinal)) progress.Report(line);
            }
            process.WaitForExit();
            log.Write(errors.GetAwaiter().GetResult());
            token.ThrowIfCancellationRequested();
            return process.ExitCode == 0
                ? T("Операция завершена. Отчёт в Logs/dependencies.log.", "Done. See Logs/dependencies.log.")
                : T("Есть недостающие или повреждённые файлы. См. Logs/dependencies.log.",
                    "Some archives are missing or invalid. See Logs/dependencies.log.");
        });
    }

    private void Import()
    {
        if (busy) return;
        using var picker = new OpenFileDialog { Filter = "ZIP (*.zip)|*.zip", CheckFileExists = true };
        if (picker.ShowDialog(this) != DialogResult.OK) return;
        var path = picker.FileName;
        var progress = NewProgress();
        activeSession = new CancellationTokenSource();
        var token = activeSession.Token;
        Perform(() =>
        {
            using (offline.AcquireUpdateLock())
            {
                progress.Report(new(PreparationStage.Package));
                PackageIntegrity.Verify(AppContext.BaseDirectory);
                packageVerified = true;
                store.Import(path, progress, token);
            }
            return Prepare(progress, token);
        });
    }

    private string RestartToApply()
    {
        restartRequired = true;
        return "";
    }

    private void ImportProfiles()
    {
        if (busy) return;
        if (MessageBox.Show(this, T(
            "Импортируйте данные только после закрытия прежней игры и лаунчера. Прежняя база сохранится в резерве, а старый путь будет заблокирован. После импорта откройте лаунчер снова.",
            "Close the previous game and launcher before importing. The legacy database will remain in a backup and its old path will be blocked. Reopen this launcher after importing."),
            Text, MessageBoxButtons.OKCancel, MessageBoxIcon.Warning) != DialogResult.OK) return;
        activeSession = new CancellationTokenSource();
        var token = activeSession.Token;
        Perform(() =>
        {
            migration.ImportAsync(AppContext.BaseDirectory, token).GetAwaiter().GetResult();
            return RestartToApply();
        });
    }

    private async Task CheckUpdates(bool startup = false)
    {
        if (busy || IsDisposed) return;
        busy = true;
        table.Enabled = false;
        ReleaseUpdates.Release? release;
        try
        {
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(25));
            release = await ReleaseUpdates.CheckAsync(Installed, preferences.ReceiveTestBuilds, timeout.Token,
                portable: true);
            if (release is null && !startup)
                status.Text = T("Обновлений для этой установки нет.", "No updates for this installation.");
        }
        catch (Exception error)
        {
            Log(error);
            if (!startup) status.Text = T("Не удалось проверить обновления. См. журнал.", "Update check failed. See log.");
            return;
        }
        finally { table.Enabled = true; busy = false; }
        if (release is null || IsDisposed ||
            MessageBox.Show(this, $"{release.Version}\n\n{release.Notes}",
                T("Загрузить обновление?", "Download update?"), MessageBoxButtons.YesNo,
                MessageBoxIcon.Information) != DialogResult.Yes) return;
        var progress = new Progress<ReleaseUpdates.Progress>(item =>
        {
            if (!busy) return;
            status.Text = item.Total > 0 ? $"{item.Received * 100 / item.Total}%" :
                T("Проверка обновления…", "Verifying update…");
        });
        activeSession = new CancellationTokenSource(TimeSpan.FromMinutes(15));
        var token = activeSession.Token;
        Perform(() =>
        {
            versions.InstallAsync(release, Installed, token, progress).GetAwaiter().GetResult();
            return RestartToApply();
        });
    }

    private void InstallLocalUpdate()
    {
        if (busy) return;
        using var picker = new OpenFileDialog { Filter = "Update package (*.json;*.zip)|*.json;*.zip", CheckFileExists = true };
        if (picker.ShowDialog(this) != DialogResult.OK) return;
        using var prompt = new Form { Text = T("SHA-256 из CI", "SHA-256 from CI"), Width = 570, Height = 122,
            StartPosition = FormStartPosition.CenterParent, FormBorderStyle = FormBorderStyle.FixedDialog };
        var digest = new TextBox { Dock = DockStyle.Top, MaxLength = 64 };
        var confirm = new Button { Dock = DockStyle.Bottom, Text = T("Установить", "Install"), DialogResult = DialogResult.OK };
        prompt.Controls.Add(digest);
        prompt.Controls.Add(confirm);
        prompt.AcceptButton = confirm;
        if (ShowTavernDialog(prompt) != DialogResult.OK) return;
        var hash = digest.Text.Trim();
        var source = picker.FileName;
        activeSession = new CancellationTokenSource(TimeSpan.FromMinutes(15));
        var token = activeSession.Token;
        Perform(() =>
        {
            versions.InstallLocalAsync(source, hash, Installed, token).GetAwaiter().GetResult();
            return RestartToApply();
        });
    }

    private void StartPreparation()
    {
        if (busy) return;
        var progress = NewProgress();
        activeSession = new CancellationTokenSource();
        var token = activeSession.Token;
        Perform(() => Prepare(progress, token));
    }

    private string Prepare(IProgress<PreparationProgress> progress, CancellationToken token = default)
    {
        progress.Report(new(PreparationStage.Package));
        PackageIntegrity.Verify(AppContext.BaseDirectory);
        packageVerified = true;
        store.Verify();
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(token);
        timeout.CancelAfter(TimeSpan.FromMinutes(8));
        offline.PrepareAsync(store.Current, AppContext.BaseDirectory, preferences.Difficulty, preferences.Deck,
            timeout.Token, progress, ResolveSearchWorkers(), preferences.Speed).GetAwaiter().GetResult();
        return T("Игровое окружение подготовлено.", "Game environment prepared.");
    }

    private IProgress<PreparationProgress> NewProgress() => new Progress<PreparationProgress>(update =>
    {
        if (!busy) return;
        var phase = update.Stage switch
        {
            PreparationStage.Package => T("Проверка комплекта", "Verifying package"),
            PreparationStage.Archive => T("Проверка SHA-256 архива", "Checking archive SHA-256"),
            PreparationStage.Import => T("Распаковка клиента", "Extracting client"),
            PreparationStage.ClientFiles => T("Копирование клиента", "Copying client"),
            PreparationStage.RuntimeFiles => T("Копирование компонентов сервера", "Copying runtime"),
            PreparationStage.Unity => T("Проверка и исправление Unity", "Checking and patching Unity"),
            PreparationStage.Setup => T("Настройка локального сервера", "Configuring local services"),
            PreparationStage.Smoke => T("Проверка TLS и поисковых процессов", "Testing TLS and search workers"),
            _ => T("Запись манифеста готовности", "Recording integrity manifest")
        };
        status.Text = update.Percent is int percent ? $"{phase} — {percent}%" : phase;
        preparation.Style = update.Percent.HasValue ? ProgressBarStyle.Continuous : ProgressBarStyle.Marquee;
        if (update.Percent is int value) preparation.Value = value;
        preparation.Visible = true;
    });

    private async void Perform(Func<string> action)
    {
        if (busy) return;
        busy = true;
        table.Enabled = false;
        status.Text = T("Проверка…", "Working…");
        try { status.Text = await Task.Run(action); }
        catch (OperationCanceledException) when (activeSession?.IsCancellationRequested == true)
        {
            status.Text = T("Операция остановлена.", "Operation stopped.");
        }
        catch (Exception error)
        {
            Log(error);
            status.Text = T("Операция завершилась ошибкой. См. журнал.", "Operation failed. See the local log.");
            var details = error is InvalidDataException || activeSession is null || !preferences.Russian ? error.Message :
                error.Message.StartsWith("Занят") || error.Message.StartsWith("Не запустился") ||
                error.Message.StartsWith("Локальный сервер") || error.Message.StartsWith("Игровое")
                    ? error.Message : error is FileNotFoundException missing
                        ? $"Не найден необходимый компонент: {missing.FileName ?? missing.Message}."
                        : "Проверьте совместимость среды или выберите «Восстановить компоненты». Подробности в launcher.log.";
            MessageBox.Show(this, details, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
        finally
        {
            preparation.Visible = false;
            activeSession?.Dispose();
            activeSession = null;
            table.Enabled = true;
            busy = false;
            if (restartRequired)
                MessageBox.Show(this, T("Откройте GWENT Reborn.exe снова.", "Open GWENT Reborn.exe again."), Text);
            if (closeAfterSession || restartRequired) Close();
            else RefreshPlay();
        }
    }

    private void Diagnose() => Perform(() =>
    {
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        LoopbackDiagnostic.CheckAsync(timeout.Token).GetAwaiter().GetResult();
        return T("TLS: ожидаемый сертификат принят, посторонний отклонён.",
            "TLS: expected certificate accepted, unexpected certificate rejected.");
    });

    private async void ManageProfiles()
    {
        if (busy || lanProcess is not null || !packageVerified || offline.LaunchBlocker() is not null) return;
        var catalog = await ReadProfileCatalogAsync();
        if (catalog is not null && !IsDisposed) ShowProfiles(catalog);
    }

    private async Task<OfflineRuntime.ProfileCatalog?> ReadProfileCatalogAsync(OfflineRuntime? runtime = null, bool silent = false)
    {
        busy = true;
        table.Enabled = false;
        try
        {
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15));
            var catalog = await (runtime ?? offline).ProfilesAsync(AppContext.BaseDirectory, null, timeout.Token);
            profileName = catalog.Profiles.FirstOrDefault(p => p.Id == catalog.ActiveId)?.Username;
            return catalog;
        }
        catch (Exception error)
        {
            Log(error);
            if (!silent) MessageBox.Show(this, error.Message, T("Локальные профили", "Local profiles"));
            return null;
        }
        finally
        {
            busy = false;
            table.Enabled = true;
            RefreshPlay();
        }
    }

    private void ShowProfiles(OfflineRuntime.ProfileCatalog catalog)
    {
        using var dialog = new Form { Text = T("Локальные профили", "Local profiles"),
            ClientSize = new(420, 250), StartPosition = FormStartPosition.CenterParent,
            FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false, MinimizeBox = false };
        var existing = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Width = 374 };
        existing.Items.AddRange(catalog.Profiles);
        var index = Array.FindIndex(catalog.Profiles, profile => profile.Id == catalog.ActiveId);
        if (index >= 0) existing.SelectedIndex = index;
        var name = new TextBox { Width = 374, MaxLength = 40 };
        var use = new Button { Text = T("Выбрать", "Select"), AutoSize = true,
            DialogResult = DialogResult.OK, Enabled = existing.SelectedIndex >= 0 };
        var create = new Button { Text = T("Создать", "Create"), AutoSize = true,
            DialogResult = DialogResult.Yes, Enabled = false };
        existing.SelectedIndexChanged += (_, _) => use.Enabled = existing.SelectedIndex >= 0;
        name.TextChanged += (_, _) => create.Enabled = !string.IsNullOrWhiteSpace(name.Text);
        var panel = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.TopDown, Padding = new(12) };
        panel.Controls.Add(new Label { Text = T("Существующий профиль", "Existing profile"), AutoSize = true });
        panel.Controls.Add(existing);
        panel.Controls.Add(use);
        panel.Controls.Add(new Label { Text = T("Имя нового профиля", "New profile name"), AutoSize = true });
        panel.Controls.Add(name);
        panel.Controls.Add(create);
        dialog.Controls.Add(panel);
        var unify = new Button { Text = T("Перенос Offline / LAN…", "Migrate Offline / LAN…"),
            AutoSize = true, DialogResult = DialogResult.Retry };
        panel.Controls.Add(unify);
        var response = ShowTavernDialog(dialog);
        if (response == DialogResult.Retry)
        {
            _ = EnsureUnifiedProfilesAsync(interactive: true);
            return;
        }
        if (response == DialogResult.OK && existing.SelectedItem is OfflineRuntime.LocalProfile profile)
        {
            Perform(() =>
            {
                using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15));
                offline.ProfilesAsync(AppContext.BaseDirectory, profile.Id, timeout.Token).GetAwaiter().GetResult();
                profileName = profile.Username;
                return T($"Выбран профиль {profile.Username}.", $"Selected profile {profile.Username}.");
            });
        }
        else if (response == DialogResult.Yes)
        {
            var username = name.Text.Trim();
            Perform(() =>
            {
                using var timeout = new CancellationTokenSource(TimeSpan.FromMinutes(2));
                offline.CreateProfileAsync(AppContext.BaseDirectory, username, timeout.Token).GetAwaiter().GetResult();
                profileName = username;
                return T($"Создан профиль {username}.", $"Created profile {username}.");
            });
        }
    }

    private void ShowHistory()
    {
        var path = storage.PathFor("Profiles/History/Legacy");
        var legacy = Directory.Exists(path) ? Directory.GetFiles(path, "*.json") : [];
        var games = legacy.Concat(offline.ProfileMatchReports()).Select(Path.GetFileNameWithoutExtension)
            .OrderDescending(StringComparer.Ordinal).Take(20).ToArray();
        MessageBox.Show(this, games.Length == 0 ? T("Локальных записей пока нет.", "No local match records yet.")
            : string.Join(Environment.NewLine, games), T("История матчей", "Match history"));
    }

    private void Remove()
    {
        if (MessageBox.Show(this, T("Удалить рабочую копию? Архив, профили, история и настройки сохранятся.",
                "Remove the working copy? The archive, profiles, history and preferences will be preserved."),
            Text, MessageBoxButtons.YesNo, MessageBoxIcon.Warning) != DialogResult.Yes) return;
        Perform(() =>
        {
            offline.Remove();
            return T("Рабочая копия удалена.", "Working copy removed.");
        });
    }

    private Preferences LoadPreferences()
    {
        try
        {
            var saved = JsonSerializer.Deserialize<Preferences>(File.ReadAllText(PreferencesPath)) ?? new();
            return saved with
            {
                Difficulty = Math.Clamp(saved.Difficulty, 0, difficulty.Items.Count - 1),
                Deck = Math.Clamp(saved.Deck, 0, 2),
                Workers = WorkerModes.Contains(saved.Workers) ? saved.Workers : SearchWorkers.Default,
                Speed = Enum.IsDefined(saved.Speed) ? saved.Speed : SearchSpeed.Stock,
                Pace = Enum.IsDefined(saved.Pace) ? saved.Pace : PracticePace.Original
            };
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or JsonException) { return new(); }
    }

    private void SavePreferences(object? sender, EventArgs e)
    {
        if (loading) return;
        preferences = preferences with
        {
            Russian = language.SelectedIndex == 0, Difficulty = difficulty.SelectedIndex,
            Deck = deck.SelectedIndex, Windowed = windowed.Checked,
            Workers = WorkerModes[workers.SelectedIndex], Speed = (SearchSpeed)speed.SelectedIndex,
            Pace = (PracticePace)pace.SelectedIndex
        };
        WritePreferences();
    }

    private void WritePreferences()
    {
        try
        {
            var pending = PreferencesPath + ".tmp";
            File.WriteAllText(pending, JsonSerializer.Serialize(preferences));
            File.Move(pending, PreferencesPath, true);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException) { Log(error); }
    }

    private void ChangeLanguage(object? sender, EventArgs e)
    {
        if (loading) return;
        SavePreferences(sender, e);
        Build();
    }

    private void Log(Exception error)
    {
        try
        {
            File.AppendAllText(storage.PathFor("Logs/launcher.log"), $"{DateTimeOffset.UtcNow:O} {error}{Environment.NewLine}");
        }
        catch (Exception logError) when (logError is IOException or UnauthorizedAccessException) { }
    }
}
