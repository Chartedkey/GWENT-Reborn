using System.Drawing.Drawing2D;

internal sealed partial class LauncherForm
{
    // Keep an ordinary menu for keyboard and screen-reader navigation. A native
    // ComboBox would paint a second, system-coloured arrow over the border.
    private sealed class GalleryPicker : Button
    {
        internal readonly List<object> Items = [];
        internal int SelectedIndex { get; private set; } = -1;
        internal object? SelectedItem => SelectedIndex >= 0 && SelectedIndex < Items.Count ? Items[SelectedIndex] : null;
        internal event EventHandler? SelectionChanged;
        private readonly ContextMenuStrip menu = new() { ShowImageMargin = false, BackColor = Ink, ForeColor = Paper };
        internal bool DroppedDown => menu.Visible;
        internal GalleryPicker(string caption)
        {
            AccessibleName = caption;
            AccessibleRole = AccessibleRole.ButtonDropDown;
            FlatStyle = FlatStyle.Flat;
            BackColor = Ink;
            ForeColor = Paper;
            DoubleBuffered = true;
            UseMnemonic = false;
            menu.Renderer = new GoldMenu();
        }
        private sealed class GoldMenu : ToolStripProfessionalRenderer
        {
            protected override void OnRenderMenuItemBackground(ToolStripItemRenderEventArgs e)
            {
                using var brush = new SolidBrush(e.Item.Selected ? Amber : Ink);
                e.Graphics.FillRectangle(brush,new Rectangle(Point.Empty,e.Item.Size));
            }
            protected override void OnRenderToolStripBorder(ToolStripRenderEventArgs e)
            {
                using var border = new Pen(Brass);
                e.Graphics.DrawRectangle(border,0,0,e.ToolStrip.Width-1,e.ToolStrip.Height-1);
            }
        }
        protected override void Dispose(bool disposing)
        {
            if (disposing) menu.Dispose();
            base.Dispose(disposing);
        }
        private static string Caption(object? value) => value is HistoricalDeck deck ? deck.Name : value?.ToString() ?? "";
        internal void ResetChoices(string empty = "")
        {
            Items.Clear();
            SelectedIndex = -1;
            AccessibleDescription = Text = empty;
        }
        internal void Choose(int index)
        {
            if (index < 0 || index >= Items.Count) return;
            SelectedIndex = index;
            Text = Caption(SelectedItem);
            AccessibleDescription = Text;
            SelectionChanged?.Invoke(this,EventArgs.Empty);
        }
        protected override bool ProcessCmdKey(ref Message msg, Keys keyData)
        {
            if (keyData is Keys.F4 or (Keys.Alt | Keys.Down)) { PerformClick(); return true; }
            if (keyData is Keys.Up or Keys.Down)
            {
                Choose(SelectedIndex+(keyData == Keys.Down ? 1 : -1));
                return true;
            }
            return base.ProcessCmdKey(ref msg,keyData);
        }
        protected override void OnClick(EventArgs e)
        {
            base.OnClick(e);
            foreach (var entry in menu.Items.Cast<ToolStripItem>().ToArray()) entry.Dispose();
            menu.Items.Clear();
            menu.Font = Font;
            menu.MinimumSize = new(Width,0);
            for (int i=0; i<Items.Count; i++)
            {
                int index = i;
                var entry = menu.Items.Add(Caption(Items[i]));
                entry.ForeColor = Paper;
                entry.Click += (_,_) => Choose(index);
            }
            menu.Show(this,new Point(0,Height));
            if (SelectedIndex >= 0) menu.Items[SelectedIndex].Select();
        }
        protected override void OnPaint(PaintEventArgs e)
        {
            var g = e.Graphics;
            g.Clear(Ink);
            if (Width < 50 || Height < 8) return;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            using var pen = new Pen(Focused ? Paper : Brass,1);
            g.DrawRoundedRectangle(pen,new Rectangle(1,1,Width-3,Height-3),new Size(4,4));
            var x = Width-18;
            var y = Height/2;
            pen.Width = 2;
            g.DrawLines(pen, new Point[]{new(x-5,y-2), new(x,y+3), new(x+5,y-2)});
            TextRenderer.DrawText(g,Text,Font,new Rectangle(10,0,Width-40,Height),Paper,DeckGallery.Line);
        }
    }

    private sealed class DeckGallery : Form
    {
        internal const TextFormatFlags Line = TextFormatFlags.VerticalCenter | TextFormatFlags.SingleLine |
            TextFormatFlags.NoPrefix | TextFormatFlags.EndEllipsis;
        internal readonly GalleryPicker Factions = new("Фракция"), Categories = new("Категория"),
            Decks = new("Колода"), Variants = new("Вариант");
        internal readonly ListBox Cards = new() { IntegralHeight = false, BorderStyle = BorderStyle.None,
            BackColor = Ink, ForeColor = Paper, DrawMode = DrawMode.OwnerDrawFixed, AccessibleName = "Карты" };
        internal readonly List<string> Counts = [];
        internal int? Pinned;
        internal string Header = "", Tip = "", Change = "";
        internal int Faction;
        private string name = "", effect = "", metal = "Gold";
        internal bool Fits { get; private set; }
        private Bitmap? portrait;
        private readonly Dictionary<string,Bitmap> images = new();
        private readonly Dictionary<int,Font> fonts = new();
        private float Unit => Math.Clamp(Math.Min(ClientSize.Width/1152f,ClientSize.Height/728f),0.65f,1.6f);
        private int U(int n) => (int)Math.Round(n*Unit);
        private Font Face(int size)
        {
            size = Math.Max(size,12);
            if (!fonts.TryGetValue(size,out var f)) fonts.Add(size,f = new Font("Georgia",size,GraphicsUnit.Pixel));
            return f;
        }
        internal DeckGallery(LauncherForm owner)
        {
            DoubleBuffered = ResizeRedraw = true;
            AutoScaleMode = AutoScaleMode.None;
            StartPosition = FormStartPosition.CenterParent;
            Icon = owner.Icon;
            BackColor = Ink;
            ForeColor = Paper;
            Text = owner.T("Стартовые колоды · Только просмотр", "Starter decks · Preview only");
            HandleCreated += (_,_) => DarkTitle(this);
            foreach (var asset in new[] {"Gold","Silver","Bronze","Clasp","Wood","Leather"})
            {
                using var stream = typeof(LauncherForm).Assembly.GetManifestResourceStream("Gallery."+asset+".png")!;
                using var source = Image.FromStream(stream);
                images.Add(asset,new Bitmap(source));
            }
            Factions.Items.AddRange(["Все фракции","Нильфгаард","Скоя’таэли","Чудовища","Север","Скеллиге"]);
            Cards.DrawItem += DrawRow;
            Controls.AddRange([Factions,Categories,Decks,Variants,Cards]);
            MinimumSize = SizeFromClientSize(new(720,500));
            var area = Screen.FromControl(owner).WorkingArea;
            int width = Math.Max(720,Math.Min(1152,Math.Min(area.Width-48,(area.Height-70)*1152/728)));
            ClientSize = new(width,Math.Max(500,width*728/1152));
            ClientSizeChanged += (_,_) => LayoutPage();
            KeyPreview = true;
            KeyDown += (_,e) =>
            {
                if (e.KeyCode == Keys.Escape && !Factions.DroppedDown && !Categories.DroppedDown && !Decks.DroppedDown && !Variants.DroppedDown)
                {
                    e.SuppressKeyPress = true;
                    Close();
                }
            };
            LayoutPage();
        }

        protected override void Dispose(bool disposing)
        {
            base.Dispose(disposing);
            if (!disposing) return;
            portrait?.Dispose();
            portrait = null;
            foreach (var image in images.Values) image.Dispose();
            foreach (var f in fonts.Values) f.Dispose();
            images.Clear();
            fonts.Clear();
        }

        internal void LayoutPage()
        {
            int w = ClientSize.Width, h = ClientSize.Height, m = U(34);
            if (w < 500 || h < 360 || Disposing || IsDisposed) return;
            int gap = U(12), width = w-2*m;
            int first = width*24/100, second = width*26/100, end = m+first+second+gap*2;
            foreach (var picker in new[] { Factions, Categories, Decks, Variants })
                picker.Font = Face(U(19));
            Factions.Bounds = new(m,U(19),first,U(40));
            Categories.Bounds = new(m+first+gap,U(19),second,U(40));
            Decks.Bounds = new(end,U(19),w-end-m,U(40));
            Variants.Bounds = new(end,U(66),Decks.Width,U(34));
            int top = U(Change.Length == 0 ? 165 : 192);
            Cards.Bounds = new(m,top,w/2-m-U(12),h-top-m);
            Cards.ItemHeight = Math.Max(21,Math.Min(U(31),Cards.Height/Math.Clamp(Cards.Items.Count,1,17)));
            Cards.Font = Face(Math.Min(U(20),Cards.ItemHeight*68/100));
            Invalidate(true);
        }

        private void DrawRow(object? sender, DrawItemEventArgs e)
        {
            if (e.Index < 0 || e.Index >= Counts.Count || e.Index >= Cards.Items.Count) return;
            var r = e.Bounds;
            bool active = e.State.HasFlag(DrawItemState.Selected);
            using var bg = new LinearGradientBrush(r,active ? Amber : Ink,Ink,0f);
            using var pen = new Pen(active ? Brass : Color.FromArgb(65,Brass));
            e.Graphics.FillRectangle(bg,r);
            e.Graphics.DrawLine(pen,r.Left,r.Top,r.Right,r.Top);
            if (active) e.Graphics.DrawLine(pen,r.Left,r.Bottom-1,r.Right,r.Bottom-1);
            int pad = U(14);
            TextRenderer.DrawText(e.Graphics,Cards.Items[e.Index]?.ToString(),Cards.Font,
                new Rectangle(r.Left+pad,r.Y,r.Width-pad*2-U(58),r.Height),Paper,Line);
            bool pinned = Pinned == e.Index;
            TextRenderer.DrawText(e.Graphics,(pinned ? "◆ " : "")+Counts[e.Index],Face(U(18)),
                Rectangle.Inflate(r,-pad,0),pinned ? Brass : Paper,Line|TextFormatFlags.Right);
        }

        internal void ShowCard(string title, CardInfo? card, string? png)
        {
            portrait?.Dispose();
            portrait = null;
            if (png != null)
            {
                using var input = new MemoryStream(Convert.FromBase64String(png));
                using var decoded = Image.FromStream(input);
                portrait = new Bitmap(decoded);
            }
            name = title.ToUpperInvariant();
            effect = card?.Text ?? "Для описаний и иллюстраций подготовьте клиент Open Beta 0.9.24.3.432.";
            metal = card?.Info.StartsWith("Бронза") == true ? "Bronze" : card?.Info.StartsWith("Серебро") == true ? "Silver" : "Gold";
            Cards.AccessibleDescription = title + ". " + effect;
            Invalidate();
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            var g = e.Graphics;
            var w = ClientSize.Width;
            if (w < 500 || ClientSize.Height < 360) return;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.InterpolationMode = InterpolationMode.HighQualityBicubic;
            using var wood = new TextureBrush(images["Wood"]);
            using var ink = new SolidBrush(Ink);
            using var pen = new Pen(Brass);
            g.FillRectangle(wood, ClientRectangle);
            var inner = Rectangle.Inflate(ClientRectangle,-7,-7);
            g.FillRectangle(ink,inner);
            g.DrawRectangle(pen,inner);
            int m = U(34);
            int line = Cards.Top-U(12);
            int headerWidth = Variants.Visible ? Variants.Left-m-U(8) : w-2*m;
            TextRenderer.DrawText(g,Header,Face(U(18)),new Rectangle(m,U(66),headerWidth,U(34)),Paper,Line);
            TextRenderer.DrawText(g,Tip,Face(U(16)),new Rectangle(m,U(105),w-2*m,U(47)),Paper,
                TextFormatFlags.WordBreak | TextFormatFlags.NoPrefix | TextFormatFlags.EndEllipsis);
            if (Change.Length > 0)
                TextRenderer.DrawText(g,Change,Face(U(16)),new Rectangle(m,U(150),w-2*m,U(25)),Brass,Line);
            g.DrawLine(pen,m,line,w-m,line);
            TextRenderer.DrawText(g,"◆",Face(U(14)),new Rectangle(0,line-U(12),w,U(24)),Brass,Line|TextFormatFlags.HorizontalCenter);
            if (!Decks.Enabled) return;
            g.DrawRoundedRectangle(pen, Rectangle.Inflate(Cards.Bounds,2,2),new Size(6,6));
            DrawPortrait(g,new Rectangle(w/2+U(12),Cards.Top,Cards.Width,Cards.Height));
        }

        private void DrawPortrait(Graphics g, Rectangle area)
        {
            const TextFormatFlags prose = TextFormatFlags.WordBreak | TextFormatFlags.NoPrefix | TextFormatFlags.HorizontalCenter;
            Fits = false;
            int width = Math.Min(area.Width-U(34),Math.Max(U(340),area.Height*67/100));
            if (width <= U(36)) return;
            var body = Face(Math.Max(13,U(19)));
            var bodyH = TextRenderer.MeasureText(g,effect,body,new Size(width-U(32),int.MaxValue),prose).Height+3;
            int labelH = U(64)+bodyH;
            int artW = Math.Min(width,(area.Height-labelH)*400/510);
            if (artW < 12) return;
            int cx = area.Left+area.Width/2;
            var art = new Rectangle(cx-artW/2,area.Top,artW,artW*510/400);
            var plaque = new Rectangle(cx-width/2,art.Bottom,width,labelH);
            Fits = area.Contains(plaque) && area.Contains(art) && area.Top > U(139);
            var inside = Rectangle.Inflate(art,-artW/50,-artW/50);
            using var leather = new TextureBrush(images["Leather"]);
            g.FillRectangle(leather,plaque);
            g.FillRectangle(leather,inside);
            if (portrait != null)
            {
                float crop = portrait.Width*inside.Height/(float)inside.Width;
                g.DrawImage(portrait,inside,0,(portrait.Height-crop)/2,portrait.Width,crop,GraphicsUnit.Pixel);
            }
            else if (Icon != null)
            {
                int side = Math.Min(96,art.Width/2);
                g.DrawIcon(Icon,new Rectangle(cx-side/2,art.Top+(art.Height-side)/2,side,side));
            }
            g.DrawImage(images[metal],art);
            var tint = Faction switch { 2 => Color.SeaGreen, 3 => Color.Firebrick, 4 => Color.SteelBlue,
                5 => Color.MediumPurple, _ => Color.FromArgb(159,112,58) };
            var flag = new Rectangle(art.X-artW/40,art.Y+artW*30/400,artW*51/400,artW*252/400);
            var (x,y) = (flag.Left,flag.Top);
            Point[] banner = [new(x,y),new(flag.Right,y),new(flag.Right,flag.Bottom),
                              new(x+flag.Width/2,flag.Bottom-artW/10),new(x,flag.Bottom)];
            using var silk = new LinearGradientBrush(flag,ControlPaint.DarkDark(tint),tint,0f);
            silk.SetSigmaBellShape(0.52f);
            using var brass = new Pen(Brass);
            g.FillPolygon(silk,banner);
            g.DrawPolygon(brass,banner);
            g.DrawImage(images["Clasp"],new Rectangle(art.X-19*artW/400,art.Y-7*artW/400,88*artW/400,103*artW/400));
            using var shadow = new LinearGradientBrush(plaque,Color.Transparent,Color.FromArgb(166,Color.Black),90f);
            g.FillRectangle(shadow,plaque);
            g.DrawRoundedRectangle(brass,plaque,new Size(5,5));
            int size = U(25);
            while (size > 12 && TextRenderer.MeasureText(g,name,Face(size)).Width > width-U(20)) size--;
            TextRenderer.DrawText(g,name,Face(size),new Rectangle(plaque.X+U(8),plaque.Y+U(6),width-U(16),U(39)),
                Paper,Line|TextFormatFlags.HorizontalCenter);
            TextRenderer.DrawText(g,effect,body,new Rectangle(plaque.X+U(16),plaque.Y+U(48),width-U(32),bodyH),Paper,prose);
        }
    }
}
