using System.Drawing.Drawing2D;
using Reborn;

internal sealed partial class LauncherForm
{
    private Tavern? tavern;
    private string? profileName;
    private bool browsing;
    private void InstallHome(Control footer)
    {
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        HandleCreated += (_,_) => DarkTitle(this);
        if (IsHandleCreated) DarkTitle(this);
        var area = Screen.FromPoint(Cursor.Position).WorkingArea;
        int width = Math.Clamp(Math.Min(area.Width - 48, (area.Height - 80) * 3 / 2), 750, 1152);
        MinimumSize = SizeFromClientSize(new(750, 500));
        ClientSize = new(width, width * 2 / 3);
        var back = new Button { AutoSize = true, FlatStyle = FlatStyle.Flat };
        var effects = new CheckBox { AutoSize = true, Checked = preferences.TavernEffects };
        footer.Controls.Add(back);
        footer.Controls.Add(effects);
        if (!SystemInformation.HighContrast)
        {
            BackColor = Ink;
            ForeColor = Paper;
            Decorate(this);
        }
        tavern = new Tavern(this);
        Controls.Add(tavern);
        void Page(bool home)
        {
            footer.Visible = table.Visible = !home;
            tavern.Visible = home;
            if (home) { tavern.BringToFront(); tavern.Sync(); tavern.FocusPlay(); }
            else
            {
                back.Text = T("‹ В таверну", "‹ Home");
                effects.Text = T("Подсветка свечей и переходы", "Candlelight and transitions");
                back.Focus();
            }
        }
        back.Click += (_, _) => Page(true);
        effects.CheckedChanged += (_, _) =>
        {
            preferences = preferences with { TavernEffects = effects.Checked };
            WritePreferences();
        };
        tavern.Actions[0].Click += (_, _) => ManageProfiles();
        tavern.Actions[1].Click += (_, _) => Play();
        tavern.Actions[2].Click += async (_, _) => await BrowseDecks();
        tavern.Actions[3].Click += (_, _) => EditBots();
        tavern.Actions[4].Click += (_, _) => Page(false);
        tavern.Actions[5].Click += async (_, _) => await CollectLogsAsync();
        tavern.Actions[6].Click += async (_, _) => await CheckUpdates();
        table.EnabledChanged += (_, _) => tavern.Sync();
        lanStatus.TextChanged += (_, _) => tavern.Sync();
        status.TextChanged += (_, _) => tavern.Sync();
        collectLogs.EnabledChanged += (_, _) => tavern.Sync();
        Page(true);
    }

    private sealed class MenuAction : Button
    {
        public string Glyph = "";
        public bool Plain, Primary, Hot;
        public MenuAction()
        {
            FlatStyle = FlatStyle.Flat;
            FlatAppearance.BorderSize = 0;
            // A plain button never fills its own surface. Do not let WinForms
            // reuse bits left by another control in its shared buffered DC.
            SetStyle(ControlStyles.Opaque | ControlStyles.ResizeRedraw, true);
            DoubleBuffered = true;
            UseMnemonic = false;
        }
        protected override void OnMouseEnter(EventArgs e) { Hot = true; base.OnMouseEnter(e); Invalidate(); }
        protected override void OnMouseLeave(EventArgs e) { Hot = false; base.OnMouseLeave(e); Invalidate(); }
        protected override void OnPaint(PaintEventArgs e)
        {
            var g = e.Graphics;
            if (Parent is Tavern home) home.PaintScene(g, Bounds);
            else g.Clear(Ink);
            if (Width < 8 || Height < 8) return;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            var gold = Color.FromArgb(235, 182, 85);
            bool lit = Enabled && (Hot || (Focused && ShowFocusCues));
            if (!Plain)
            {
                using var path = new GraphicsPath();
                path.AddRoundedRectangle(new Rectangle(2, 2, Width - 4, Height - 4), new Size(Math.Min(8, (Width-4)/2), Math.Min(8,(Height-4)/2)));
                using var fill = new LinearGradientBrush(ClientRectangle,
                    Primary ? (lit ? Color.DarkGoldenrod : Color.FromArgb(154, 78, 7)) :
                    (lit ? Color.FromArgb(66, 49, 24) : Color.FromArgb(22, 24, 21)),
                    Primary ? Color.FromArgb(73, 33, 2) : Color.FromArgb(8, 12, 11), 90f);
                g.FillPath(fill, path);
                using var border = new Pen(lit ? Color.Cornsilk : gold, Primary || lit ? 2 : 1);
                g.DrawPath(border, path);
            }
            var rect = ClientRectangle;
            const TextFormatFlags flags = TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter |
                TextFormatFlags.SingleLine | TextFormatFlags.NoPrefix | TextFormatFlags.EndEllipsis;
            if (Glyph != "")
            {
                using var glyph = new Font("Segoe MDL2 Assets", Height * .48f, GraphicsUnit.Pixel);
                TextRenderer.DrawText(g, Glyph, glyph, new Rectangle(Height/3, 0, Height, Height), gold, flags);
                rect.X += Height;
                rect.Width -= Height;
            }
            TextRenderer.DrawText(g, Text, Font, rect, !Enabled ? Color.DarkGray : lit ? gold : Color.Cornsilk, flags);
        }
    }

    private sealed class Tavern : Panel
    {
        internal readonly MenuAction[] Actions = Enumerable.Range(0, 7).Select(i => new MenuAction
        {
            Primary = i == 1, Plain = i is 0 or 6,
            Glyph = i switch { 2 => "\uE8F1", 3 => "\uE99A", 4 => "\uE713", 5 => "\uE8A5", _ => "" }
        }).ToArray();
        private readonly LauncherForm app;
        private readonly Label network = Line(), message = Line(), version = Line();
        private static Label Line() => new() { AutoEllipsis = true, BackColor = Color.Transparent,
            TextAlign = ContentAlignment.MiddleCenter, ForeColor = Color.Cornsilk, UseMnemonic = false };
        private readonly System.Windows.Forms.Timer pulse = new() { Interval = 125 };
        private readonly Bitmap scene;
        // WinForms can keep an equivalent Font after an assignment. The view owns
        // all sizes until its children are disposed, including on repeated resizes.
        private readonly Dictionary<int,Font> faces = new();
        private float intensity;
        private byte transition;
        private bool Animate => app.preferences.TavernEffects && SystemInformation.IsMenuAnimationEnabled;
        protected override void OnVisibleChanged(EventArgs e)
        {
            base.OnVisibleChanged(e);
            transition = Visible && Animate ? (byte)80 : (byte)0;
        }
        private float ScaleFactor => Math.Min(Width/1536f, Height/1024f);
        private Rectangle Frame(int x, int y, int w, int h) => Rectangle.Round(new RectangleF(
            Width/2f + (x-768)*ScaleFactor, Height/2f + (y-512)*ScaleFactor, w*ScaleFactor, h*ScaleFactor));
        public Tavern(LauncherForm owner)
        {
            app = owner;
            using var stream = typeof(Tavern).Assembly.GetManifestResourceStream("Tavern.png")!;
            using var source = Image.FromStream(stream);
            scene = new Bitmap(source);
            BackColor = Color.FromArgb(5, 12, 10);
            DoubleBuffered = ResizeRedraw = true;
            Dock = DockStyle.Fill;
            version.TextAlign = ContentAlignment.MiddleLeft;
            Controls.AddRange(Actions);
            Controls.AddRange([version, network, message]);
            pulse.Tick += (_, _) =>
            {
                if (transition > 0) { transition = (byte)Math.Max(0,transition-40); Invalidate(true); }
                if (!Visible || !app.ContainsFocus || !Animate || app.busy) return;
                intensity = Random.Shared.Next(16, 62);
                Invalidate(Frame(1170, 180, 364, 385));
            };
            pulse.Start();
        }
        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                pulse.Dispose();
                scene.Dispose();
            }
            base.Dispose(disposing);
            if (disposing)
            {
                foreach (var face in faces.Values) face.Dispose();
                faces.Clear();
            }
        }
        internal void FocusPlay() { if (Actions[1].Enabled) Actions[1].Focus(); }
        internal void Sync()
        {
            if (IsDisposed || Disposing || app.IsDisposed || app.Disposing) return;
            var free = !app.busy && app.table.Enabled;
            var active = app.play?.Enabled == true;
            string T(string ru, string en) => app.T(ru, en);
            Actions[0].Text = (app.profileName ?? T("Профили", "Profiles")) + "  ⌄";
            Actions[1].Text = T("ИГРАТЬ", "PLAY");
            Actions[2].Text = T("Стартовые колоды", "Starter decks");
            Actions[3].Text = T("Боты", "Bots");
            Actions[4].Text = T("Настройки", "Settings");
            Actions[5].Text = T("Собрать журналы", "Collect logs");
            Actions[6].Text = T("Проверить обновления", "Check for updates");
            Actions[0].Enabled = free && active && app.lanProcess is null;
            Actions[1].Enabled = free && active && (!app.lanDesired || app.lanConnection != null);
            Actions[2].Enabled = free && !app.browsing;
            Actions[3].Enabled = Actions[6].Enabled = free;
            Actions[5].Enabled = app.collectLogs.Enabled;
            network.Text = (app.lanConnection is null ? "" : "●  ") +
                (app.lanStatus.Text.Length == 0 ? T("Автономная игра", "Offline play") : app.lanStatus.Text);
            network.ForeColor = app.lanConnection is null ? Color.Cornsilk : Color.PaleGreen;
            message.Text = !active && free && !app.lanDesired && app.status.Text == T("Приложение готово к диагностике.", "Diagnostics available.") ?
                T("Настройки → ", "Settings → ") + app.gameGate?.Text : app.status.Text;
            version.Text = T("Версия ", "Version ") + Installed;
        }
        protected override void OnResize(EventArgs e)
        {
            base.OnResize(e);
            if (Width < 200 || Height < 150 || Actions is null) return;
            void Place(Control c, Rectangle r, int size)
            {
                c.Bounds = r;
                int pixels = Math.Max(12, (int)Math.Round(size * ScaleFactor));
                if (!faces.TryGetValue(pixels, out var font))
                    faces.Add(pixels, font = new Font("Georgia", pixels, GraphicsUnit.Pixel));
                c.Font = font;
            }
            Place(Actions[0], Frame(450,316,636,53), 33);
            Place(Actions[1], Frame(495,434,544,101), 60);
            for (int i=0; i<4; i++) Place(Actions[i+2], Frame(499,559+i*86,538,72), 30);
            Place(Actions[6], Frame(1110,948,410,58), 22);
            Place(network, Frame(360,370,816,51), 23);
            Place(message, Frame(40,901,1456,42), 21);
            Place(version, Frame(38,953,440,48), 21);
        }
        protected override void OnPaintBackground(PaintEventArgs e)
        {
            PaintScene(e.Graphics, ClientRectangle);
        }
        // Paint in the target control's local coordinates, including when its
        // origin has changed after a DPI change or resize.
        internal void PaintScene(Graphics g, Rectangle target)
        {
            var frame = Frame(0,0,1536,1024);
            frame.Offset(-target.X,-target.Y);
            using var brush = new SolidBrush(BackColor);
            g.FillRectangle(brush, 0, 0, target.Width, target.Height);
            if (frame.IsEmpty || scene is null) return;
            g.InterpolationMode = InterpolationMode.HighQualityBilinear;
            g.DrawImage(scene, frame);
            if (!Animate) return;
            if (transition != 0)
            {
                using var veil = new SolidBrush(Color.FromArgb(transition,Color.Black));
                g.FillRectangle(veil, 0, 0, target.Width, target.Height);
            }
            foreach (var (x,y) in new[] { (1271,400), (1343,290), (1430,455) })
            {
                var rect = Frame(x-86,y-86,172,172);
                if (!rect.IntersectsWith(target) || rect.Width < 2) continue;
                rect.Offset(-target.X,-target.Y);
                using var path = new GraphicsPath();
                path.AddEllipse(rect);
                using var glow = new PathGradientBrush(path) { CenterColor = Color.FromArgb((int)intensity, Color.Orange),
                    SurroundColors = [Color.Transparent] };
                g.FillEllipse(glow,rect);
            }
        }
    }

    private void EditBots()
    {
        if (busy) return;
        using var form = new Form { Text = T("Боты", "Bots"), ClientSize = new Size(530,395), BackColor = BackColor,
            ForeColor = ForeColor, Font = Font, StartPosition = FormStartPosition.CenterParent, FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false };
        ComboBox[] originals = [difficulty, workers, speed, pace];
        var copies = originals.Select(c => new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList }).ToArray();
        Label[] labels = [difficultyLabel, workersLabel, speedLabel, paceLabel];
        for (int i=0;i<4;i++)
        {
            form.Controls.Add(new Label { Text = labels[i].Text, Bounds = new(18,22+41*i,198,30) });
            var box = copies[i];
            box.Items.AddRange(originals[i].Items.Cast<object>().ToArray());
            box.SelectedIndex = originals[i].SelectedIndex;
            box.Bounds = new(220,18+41*i,285,32);
            form.Controls.Add(box);
        }
        var hint = new Label { Bounds = new(18,190,490,141) };
        form.Controls.Add(hint);
        var recommended = ResolveSearchWorkers(SearchWorkers.Automatic);
        void Estimate()
        {
            var count = WorkerModes[copies[1].SelectedIndex];
            if (count == SearchWorkers.Automatic) count = recommended;
            hint.ForeColor = count > recommended ? Color.Orange : Color.Cornsilk;
            var load = count > 2 ? T("высокая","high") : count > 1 ? T("средняя","medium") : T("низкая","low");
            hint.Text = T($"Рекомендация · Авто ({recommended}). Нагрузка на CPU · {load}.\n",
                          $"Suggested · Auto ({recommended}). CPU load · {load}.\n") +
                (count > recommended ? T("Выше рекомендации. Возможны задержки и нехватка памяти.\n","Above recommendation. Risk of delays and low memory.\n") : "") +
                T("Воркеры занимают память и ядра. Сложность меняет силу ИИ. Поиск задаёт время на решение, темп Practice регулирует скорость игры.",
                  "Workers use CPU and memory. Difficulty changes AI strength, search speed sets thinking time and Practice pace controls playback.");
        }
        copies[1].SelectedIndexChanged += (_,_) => Estimate();
        Estimate();
        Button Add(string text,int x, DialogResult result)
        {
            var button = new Button { Text = text, Bounds = new(x,338,157,39), FlatStyle = FlatStyle.Flat, DialogResult = result };
            form.Controls.Add(button);
            return button;
        }
        Add(T("По умолчанию","Defaults"),18,DialogResult.None).Click += (_,_) =>
        {
            for (int i=0;i<4;i++) copies[i].SelectedIndex = i==0 ? 1 : 0;
        };
        form.AcceptButton = Add(T("Сохранить","Save"),184,DialogResult.OK);
        form.CancelButton = Add(T("Отмена","Cancel"),350,DialogResult.Cancel);
        if (ShowTavernDialog(form) != DialogResult.OK) return;
        loading = true;
        try { for (int i=0;i<4;i++) originals[i].SelectedIndex = copies[i].SelectedIndex; }
        finally { loading = false; }
        SavePreferences(null,EventArgs.Empty);
    }
}
