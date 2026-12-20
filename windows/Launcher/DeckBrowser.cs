using System.Diagnostics;
using System.Text;
using System.Text.Json;

internal sealed partial class LauncherForm
{
    private record HistoricalDeck(string Name, string Source, string Tip, int F, int Count, int Leader, int[][] Cards);
    private record CardInfo(string Name, string Info, string Text);
    private record Library(HistoricalDeck[] Decks, Dictionary<int,string> Names, Dictionary<int,CardInfo> Details);

    private async Task<T> ReadLibrary<T>(int? deckIndex, CancellationToken token)
    {
        var root = AppContext.BaseDirectory;
        var info = new ProcessStartInfo(Path.Combine(root,"runtime","python","python.exe"))
        {
            WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, StandardOutputEncoding = Encoding.UTF8
        };
        foreach (var arg in new[] { "-I","-B",Path.Combine(root,"tools","tavern.py"),storage.Root })
            info.ArgumentList.Add(arg);
        if (deckIndex is int index) info.ArgumentList.Add(index.ToString());
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(token);
        timeout.CancelAfter(TimeSpan.FromSeconds(25));
        using var process = Process.Start(info) ?? throw new IOException("Catalogue failed to start.");
        try
        {
            var json = await process.StandardOutput.ReadToEndAsync(timeout.Token);
            await process.WaitForExitAsync(timeout.Token);
            if (process.ExitCode != 0) throw new InvalidDataException("Catalogue unavailable.");
            return JsonSerializer.Deserialize<T>(json, JsonSerializerOptions.Web) ?? throw new InvalidDataException();
        }
        finally
        {
            if (!process.HasExited)
                try { process.Kill(true); } catch (InvalidOperationException) { }
        }
    }

    private async Task BrowseDecks()
    {
        if (busy || browsing) return;
        browsing = true;
        tavern?.Sync();
        try
        {
            var catalog = await ReadLibrary<Library>(null, CancellationToken.None);
            if (!IsDisposed) DisplayDecks(catalog);
        }
        catch (Exception ex)
        {
            if (!IsDisposed) { Log(ex); status.Text = T("Не удалось открыть каталог.", "Cannot open the catalogue."); }
        }
        finally { browsing = false; tavern?.Sync(); }
    }

    private void DisplayDecks(Library library)
    {
        using var dialog = new Form { Text = T("Стартовые колоды · Только просмотр", "Starter decks · Preview only"),
            StartPosition = FormStartPosition.CenterParent, BackColor = Color.FromArgb(8,19,17), ForeColor = Color.Cornsilk,
            Font = Font, MinimumSize = new(720,520), ClientSize = new(820,575), AutoScroll = true };
        var factions = Picker("Все фракции","Нильфгаард","Скоя’таэли","Чудовища","Север","Скеллиге");
        factions.Bounds = new(18,16,215,34);
        var decks = Picker();
        decks.Bounds = new(245,16,420,34);
        var tip = new Label { Bounds = new(18,62,Width - 40,85), UseMnemonic = false };
        var list = new ListBox { BackColor = dialog.BackColor, ForeColor = Color.Wheat, IntegralHeight = false,
            BorderStyle = BorderStyle.FixedSingle };
        var image = new PictureBox { SizeMode = PictureBoxSizeMode.Zoom };
        var detail = new TextBox { Multiline = true, ReadOnly = true, BorderStyle = BorderStyle.None, ScrollBars = ScrollBars.Vertical,
            BackColor = dialog.BackColor, ForeColor = Color.Cornsilk, TextAlign = HorizontalAlignment.Center };
        dialog.Controls.AddRange([factions, decks, tip, list, image, detail]);
        void LayoutPage()
        {
            int w = dialog.ClientSize.Width, h = dialog.ClientSize.Height;
            tip.Width = w-36;
            list.Bounds = new(18,145,w/2-24,h-162);
            int height = Math.Clamp(h-320, 120, 246);
            image.Bounds = new(w/2+12,145,w/2-30,height);
            detail.Bounds = new(w/2+12,155+height,w/2-30,h-height-171);
        }
        LayoutPage();
        dialog.Resize += (_,_) => LayoutPage();
        var rows = new List<int>();
        var art = new Dictionary<int,string>();
        CancellationTokenSource? request = null;
        void Preview()
        {
            var index = list.SelectedIndex;
            if (index < 0 || index >= rows.Count) return;
            int id = rows[index];
            detail.Text = library.Details.TryGetValue(id,out var card) ?
                $"{card.Name} · {card.Info}\r\n\r\n{card.Text}" :
                library.Names[id] + "\r\n\r\nДля описаний и иллюстраций подготовьте клиент Open Beta 0.9.24.3.432.";
            image.Image?.Dispose();
            image.Image = null;
            if (art.TryGetValue(id,out var png))
            {
                using var input = new MemoryStream(Convert.FromBase64String(png));
                using var decoded = Image.FromStream(input);
                image.Image = new Bitmap(decoded);
            }
        }
        int? pinned = null;
        list.MouseDown += (_, e) =>
        {
            int row = list.IndexFromPoint(e.Location);
            if (row < 0) return;
            pinned = pinned == row ? null : row;
            dialog.Text = pinned.HasValue ? "Карточка закреплена · Щёлкните для открепления" : "Стартовые колоды · Только просмотр";
            list.SelectedIndex = row;
        };
        list.SelectedIndexChanged += (_,_) => Preview();
        list.MouseMove += (_,e) =>
        {
            var row = list.IndexFromPoint(e.Location);
            if (pinned == null && row >= 0 && list.SelectedIndex != row) list.SelectedIndex = row;
        };
        decks.DisplayMember = nameof(HistoricalDeck.Name);
        decks.SelectedIndexChanged += async (_,_) =>
        {
            if (decks.SelectedItem is not HistoricalDeck deck) return;
            request?.Cancel();
            pinned = null;
            dialog.Text = T("Стартовые колоды · Только просмотр", "Starter decks · Preview only");
            art.Clear();
            list.Items.Clear();
            rows.Clear();
            tip.Text = $"{factions.Items[deck.F]} · {deck.Count} карт · {deck.Source}\r\n{deck.Tip}";
            void Add(int key, string amount)
            {
                rows.Add(key);
                list.Items.Add(amount + (library.Details.GetValueOrDefault(key)?.Name ?? library.Names[key]));
            }
            Add(deck.Leader,"Лидер · ");
            foreach (var pair in deck.Cards) Add(pair[0],pair[1]+" × ");
            list.SelectedIndex = 0;
            if (library.Details.Count == 0) return;
            using var current = request = new CancellationTokenSource();
            try
            {
                var result = await ReadLibrary<Dictionary<int,string>>(Array.IndexOf(library.Decks,deck),current.Token);
                if (current.IsCancellationRequested || dialog.IsDisposed) return;
                art = result;
                Preview();
            }
            catch (OperationCanceledException) { }
            catch (Exception ex) { Log(ex); }
            finally { if (request == current) request = null; }
        };
        factions.SelectedIndexChanged += (_,_) =>
        {
            decks.Items.Clear();
            foreach (var deck in library.Decks.Where(d => factions.SelectedIndex == 0 || d.F == factions.SelectedIndex))
                decks.Items.Add(deck);
            decks.SelectedIndex = 0;
        };
        dialog.FormClosed += (_,_) => { request?.Cancel(); image.Image?.Dispose(); };
        factions.SelectedIndex = 0;
        dialog.ShowDialog(this);
    }

    internal void VerifyHome()
    {
        if (Icon is null || tavern is null || play is null) throw new InvalidDataException("Missing launcher artwork");
        if (Environment.GetEnvironmentVariable("GITHUB_ACTIONS") != "true") throw new InvalidOperationException();
        var output = Environment.GetEnvironmentVariable("RUNNER_TEMP")!;
        if (!storage.Root.StartsWith(Path.GetFullPath(output) + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Expected a disposable CI install.");
        Console.WriteLine("Tavern: verifying catalogue without a client");
        var catalog = Task.Run(() => ReadLibrary<Library>(null, CancellationToken.None))
            .WaitAsync(TimeSpan.FromSeconds(35)).GetAwaiter().GetResult();
        if (catalog.Names.Count != 112 || catalog.Decks.Length != 9 || catalog.Details.Count != 0)
            throw new InvalidDataException("Unexpected fallback catalogue.");
        Console.WriteLine("Tavern: preparing offline UI fixture");
        using var sample = new Form { ClientSize = new(960,640), ShowInTaskbar = false, StartPosition = FormStartPosition.Manual,
            Location = new(-3000,-3000), FormBorderStyle = FormBorderStyle.None };
        sample.Controls.Add(tavern);
        sample.Show();
        readiness.Stop();
        profileName = "Профили";
        play.Enabled = true;
        lanDesired = true;
        tavern.Sync();
        if (tavern.Actions[1].Enabled) throw new InvalidDataException("Play must wait for LAN.");
        lanDesired = false;
        status.Text = "Проверка интерфейса";
        tavern.Sync();
        if (!tavern.Actions[1].Enabled) throw new InvalidDataException("Ready state unavailable.");
        foreach (var (width, height) in new[] { (750,500), (960,640), (1536,1024), (1280,550), (1290,550), (800,850), (800,860), (750,500) })
        {
            Console.WriteLine($"Tavern: rendering {width} x {height}");
            sample.ClientSize = new(width, height);
            sample.PerformLayout();
            if (tavern.Actions.Any(a => a.Height < 25 || !tavern.ClientRectangle.Contains(a.Bounds)))
                throw new InvalidDataException("Tavern clipping");
            using var image = new Bitmap(tavern.Width,tavern.Height);
            tavern.DrawToBitmap(image,tavern.ClientRectangle);
            if (width == 960)
                image.Save(Path.Combine(output,"Tavern.png"),System.Drawing.Imaging.ImageFormat.Png);
        }
    }
}
