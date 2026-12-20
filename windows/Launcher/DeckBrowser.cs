using System.Diagnostics;
using System.Text;
using System.Text.Json;

internal sealed partial class LauncherForm
{
    private record HistoricalDeck(string Name, string Source, string Tip, int F, int Count, int Leader, int[][] Cards, int[] Tags, string Family, string Change);
    private record CardInfo(string Name, string Info, string Text);
    private record Library(string[] Categories, HistoricalDeck[] Decks, Dictionary<int,string> Names, Dictionary<int,CardInfo> Details);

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

    private void DisplayDecks(Library library, bool verify = false)
    {
        using var dialog = new DeckGallery(this);
        var factions = dialog.Factions;
        var categories = dialog.Categories;
        categories.Items.AddRange(library.Categories);
        var decks = dialog.Decks;
        var variants = dialog.Variants;
        HistoricalDeck[][] groups = [];
        var list = dialog.Cards;
        var rows = new List<int>();
        var art = new Dictionary<int,string>();
        CancellationTokenSource? request = null;
        void Preview()
        {
            var index = list.SelectedIndex;
            if (index < 0 || index >= rows.Count) return;
            int id = rows[index];
            var card = library.Details.GetValueOrDefault(id);
            dialog.ShowCard(card?.Name ?? library.Names[id], card, art.GetValueOrDefault(id));
        }
        void Pin(int index)
        {
            if (index < 0 || index >= rows.Count) return;
            dialog.Pinned = dialog.Pinned == index ? null : index;
            list.SelectedIndex = index;
            list.Invalidate();
        }
        list.MouseDown += (_, e) =>
        {
            if (e.Button == MouseButtons.Left) Pin(list.IndexFromPoint(e.Location));
        };
        list.KeyDown += (_, e) =>
        {
            if (e.KeyCode is Keys.Space or Keys.Enter)
            {
                Pin(list.SelectedIndex);
                e.SuppressKeyPress = true;
            }
            else if (e.KeyCode is Keys.Up or Keys.Down or Keys.Home or Keys.End or Keys.PageDown or Keys.PageUp)
            {
                dialog.Pinned = null;
                list.Invalidate();
            }
        };
        list.SelectedIndexChanged += (_,_) => Preview();
        void Hover(int index)
        {
            if (dialog.Pinned == null && index >= 0 && list.SelectedIndex != index) list.SelectedIndex = index;
        }
        list.MouseMove += (_,e) => Hover(list.IndexFromPoint(e.Location));
        void ClearSelection()
        {
            request?.Cancel();
            dialog.Pinned = null;
            dialog.Change = "";
            dialog.Counts.Clear();
            art.Clear();
            list.Items.Clear();
            rows.Clear();
        }
        variants.SelectionChanged += async (_,_) =>
        {
            ClearSelection();
            var deck = groups[decks.SelectedIndex][variants.SelectedIndex];
            dialog.Faction = deck.F;
            dialog.Header = $"{factions.Items[deck.F]} · {deck.Count} карт · {deck.Source}";
            if (categories.SelectedIndex == 2) dialog.Header += " · Кандидат";
            dialog.Change = deck.Change;
            dialog.Tip = deck.Tip;
            void Add(int key, int amount)
            {
                rows.Add(key);
                dialog.Counts.Add(amount == 0 ? "" : $"×{amount}");
                list.Items.Add((amount == 0 ? "Лидер · " : "") + (library.Details.GetValueOrDefault(key)?.Name ?? library.Names[key]));
            }
            Add(deck.Leader,0);
            foreach (var pair in deck.Cards) Add(pair[0],pair[1]);
            dialog.LayoutPage();
            list.SelectedIndex = rows.Count > 1 ? 1 : 0;
            list.TopIndex = 0;
            if (library.Details.Count == 0) return;
            using var current = request = new CancellationTokenSource();
            try
            {
                var result = await ReadLibrary<Dictionary<int,string>>(Array.IndexOf(library.Decks,deck),current.Token);
                if (current.IsCancellationRequested || dialog.IsDisposed || dialog.Disposing) return;
                art = result;
                Preview();
            }
            catch (OperationCanceledException) { }
            catch (Exception ex) { Log(ex); }
            finally { if (request == current) request = null; }
        };
        decks.SelectionChanged += (_,_) =>
        {
            var group = groups[decks.SelectedIndex];
            variants.ResetChoices();
            variants.Visible = group.Length > 1;
            for (int i = 0; i < group.Length; i++)
                variants.Items.Add($"{i+1}/{group.Length}  ·  {group[i].Name}");
            variants.Choose(0);
        };
        void Filter(object? sender, EventArgs e)
        {
            if (factions.SelectedIndex < 0 || categories.SelectedIndex < 0) return;
            groups = library.Decks.Where(d =>
                    (factions.SelectedIndex == 0 || d.F == factions.SelectedIndex) &&
                    (categories.SelectedIndex == 0 || d.Tags.Contains(categories.SelectedIndex)))
                .GroupBy(d => d.Family).Select(group => group.ToArray()).ToArray();
            decks.ResetChoices("Нет колод");
            decks.Enabled = list.Visible = groups.Length != 0;
            if (groups.Length == 0)
            {
                ClearSelection();
                variants.ResetChoices();
                variants.Visible = false;
                dialog.Header = "Нет колод по выбранным фильтрам";
                dialog.Tip = "Выберите другую категорию или все фракции.";
                dialog.ShowCard("", null, null);
                dialog.LayoutPage();
                return;
            }
            foreach (var group in groups)
                decks.Items.Add(group.Length == 1 ? group[0].Name : $"{group[0].Family}  ·  {group.Length}");
            decks.Choose(0);
        }
        factions.SelectionChanged += Filter;
        categories.SelectionChanged += Filter;
        dialog.FormClosed += (_,_) => request?.Cancel();
        categories.Choose(0);
        factions.Choose(0);
        if (!verify)
        {
            dialog.ShowDialog(this);
            return;
        }

        dialog.StartPosition = FormStartPosition.Manual;
        dialog.Location = new(-3000,-3000);
        dialog.ShowInTaskbar = false;
        dialog.Show();
        Pin(0);
        Hover(2);
        if (list.SelectedIndex != 0 || dialog.Icon == null) throw new InvalidDataException("Deck pin or crown");
        Pin(0);
        Hover(2);
        if (list.SelectedIndex != 2) throw new InvalidDataException("Unpin");
        if (groups.Length != 51 || variants.Items.Count != 8) throw new InvalidDataException("Deck families");
        variants.Choose(3);
        if (!dialog.Header.Contains("53732") || !dialog.Change.Contains("Мардрём"))
            throw new InvalidDataException("Historical variant");
        for (int i = 1; i <= 5; i++)
        {
            factions.Choose(i);
            if (dialog.Faction != i || dialog.Pinned != null || list.Items.Count != dialog.Counts.Count)
                throw new InvalidDataException("Filter or stale card");
        }
        categories.Choose(4);
        if (decks.Enabled || list.Items.Count != 0 || variants.Visible || dialog.Pinned != null)
            throw new InvalidDataException("Stale tournament deck");
        factions.Choose(0);
        int[] totals = [78,10,10,35,9,34,19];
        for (int i = 0; i < totals.Length; i++)
        {
            categories.Choose(i);
            if (!decks.Enabled || groups.Sum(g => g.Length) != totals[i])
                throw new InvalidDataException("Category count");
        }
        categories.Choose(0);
        foreach (var (w,h) in new[] { (720,500), (1100,530), (800,850), (1152,728), (960,640) })
        {
            dialog.ClientSize = new(w,h);
            dialog.LayoutPage();
            dialog.PerformLayout();
            if (!dialog.ClientRectangle.Contains(list.Bounds) || list.Top <= factions.Bottom || list.Top <= decks.Bottom)
                throw new InvalidDataException("Gallery clipping");
            using var bitmap = new Bitmap(dialog.Width,dialog.Height);
            var capture = new Rectangle(Point.Empty,bitmap.Size);
            dialog.DrawToBitmap(bitmap,capture);
            if (!dialog.Fits) throw new InvalidDataException("Deck preview outside viewport");
            if (w == 960 || w == 720)
                bitmap.Save(Path.Combine(Environment.GetEnvironmentVariable("RUNNER_TEMP")!, $"Deck{w}.png"),System.Drawing.Imaging.ImageFormat.Png);
            variants.Choose(3);
            var prose = string.Concat(Enumerable.Repeat("Длинное описание карты в окне. ",8)) + "Конец.";
            dialog.ShowCard("Проверка длинного описания",new CardInfo("Проверка","Серебро",prose),null);
            dialog.DrawToBitmap(bitmap,capture);
            if (!dialog.Fits) throw new InvalidDataException("Long card outside viewport");
            variants.Choose(0);
        }
        dialog.Close();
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
        if (catalog.Names.Count != 342 || catalog.Decks.Length != 78 || catalog.Details.Count != 0)
            throw new InvalidDataException("Unexpected fallback catalogue.");
        DisplayDecks(catalog,verify: true);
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
