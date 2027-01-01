using Reborn.Casual;

internal sealed partial class LauncherForm
{
    private async void EditOpponents(IWin32Window owner)
    {
        var catalog = await ReadProfileCatalogAsync();
        if (catalog?.ActiveId is not long id || !catalog.Profiles.Any(p => p.Id == id))
        {
            MessageBox.Show(owner,T("Сначала выберите профиль игрока.","Choose a player profile first."));
            return;
        }
        try
        {
            string relative = $"Profiles/History/ByProfile/{id}/Opponents";
            storage.PathFor(relative + "/settings.tsv");
            var club = new Club(storage.PathFor(relative));
            var history = club.History().ToArray();
            using var form = new Form { Text = T("Соперники в Casual","Casual opponents") + " · " + profileName,
                ClientSize = new Size(776,540), StartPosition = FormStartPosition.CenterParent,
                FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false,
                ForeColor = ForeColor, BackColor = BackColor, Font = new Font("Segoe UI", 10) };
            void LabelAt(string text,int x,int y,int w,Control? parent=null) =>
                (parent ?? form).Controls.Add(new Label { Text=text, Bounds=new(x,y,w,26), AutoEllipsis=true });
            ComboBox Picker(int x,int y,int w,string[] options,int index,Control? parent=null)
            {
                var box = new ComboBox { Bounds=new(x,y,w,30), DropDownStyle=ComboBoxStyle.DropDownList };
                box.Items.AddRange(options);
                box.SelectedIndex=index;
                (parent ?? form).Controls.Add(box);
                return box;
            }
            LabelAt(T("Следующая встреча","Next opponent"),18,19,183);
            string Role(Bot b) => b.Faction switch
            {
                "NorthernKingdom" => T("Север","North"), "Skellige" => T("Скеллиге","Skellige"),
                "Scoiatael" => T("Скоя’таэли","Scoia’tael"), "Nilfgaard" => T("Нильфгаард","Nilfgaard"),
                "Monster" => T("Чудовища","Monsters"), _ => b.Id=="strategist" ? T("Стратег","Strategist") : T("Экспериментатор","Experimenter")
            };
            var eligible = club.Bots.Where(b=>b.Enabled).ToArray();
            var pick = Picker(200,16,553,[T("Автоматически","Automatic"), ..eligible.Select(b=>b.Name+" · "+Role(b)+" · "+b.Tier)],
                1+Array.FindIndex(eligible,b=>b.Id==club.Pick));
            int initialPick=pick.SelectedIndex;
            bool touched=false;
            pick.SelectionChangeCommitted+=(_,_)=>touched=true;
            LabelAt(T("Предпочтение","Preference"),18,61,170);
            LabelAt(T("Имя","Name"),200,61,150);
            LabelAt(T("Свой уровень","Own tier"),365,61,115);
            LabelAt(T("Оформление","Appearance"),484,61,118);
            LabelAt(T("Ваши В / Н / П","Your W / D / L"),612,61,132);
            var rows = new Panel { Bounds=new(18,89,740,251), AutoScroll=true };
            form.Controls.Add(rows);
            var names = new List<TextBox>();
            var styles = new List<ComboBox>();
            for(int i=0;i<club.Bots.Length;i++)
            {
                int y = i*36;
                var bot = club.Bots[i];
                LabelAt(Role(bot),0,y+3,178,rows);
                LabelAt(bot.Enabled ? bot.Tier : T("Вне подбора","Disabled"),347,y+3,113,rows);
                var name = new TextBox { ReadOnly=club.Shared, Text=bot.Name, MaxLength=16, Bounds=new(182,y,155,28) };
                names.Add(name);
                rows.Controls.Add(name);
                styles.Add(Picker(466,y,115,Enumerable.Range(1,8).Select(n=>T("Вариант ","Style ")+n).ToArray(),bot.Style,rows));
                styles.Last().Enabled=!club.Shared;
                LabelAt(string.Join(" / ",new[]{"W","D","L"}.Select(r=>history.Count(h=>h[1]==bot.Id && h[2]==r))),594,y+3,122,rows);
            }
            LabelAt(T("История встреч · время UTC","Encounters · UTC"),18,350,460);
            var list = new ListBox { Bounds=new(18,378,739,98), HorizontalScrollbar=true };
            void RefreshHistory()
            {
                list.Items.Clear();
                foreach(var h in history.Where(h=>pick.SelectedIndex==0 || h[1]==eligible[pick.SelectedIndex-1].Id))
                {
                    string outcome = h[2]=="W" ? T("Победа","Win") : h[2]=="D" ? T("Ничья","Draw") : T("Поражение","Loss");
                    list.Items.Add($"{h[0][6..8]}.{h[0][4..6]}.{h[0][..4]} {h[0][9..11]}:{h[0][11..13]}   {h[6]}   {outcome}   {h[5]}   {h[4]}");
                }
                if(list.Items.Count==0) list.Items.Add(T("Завершённых встреч пока нет","No completed encounters yet"));
            }
            pick.SelectedIndexChanged += (_,_)=>RefreshHistory();
            RefreshHistory();
            form.Controls.Add(list);
            LabelAt(club.Shared ? "Reborn Server · "+T("список №","roster #")+club.Revision+"\n"+T("Изменения в панели сервера","Edit in server panel") : T("Свой уровень действует в режиме «Индивидуальная сложность».","Own tier applies in Individual mode."),18,482,325);
            form.Controls[form.Controls.Count-1].Height = 52;
            var save = new Button { Text=T("Сохранить","Save"), Bounds=new(357,490,156,34), FlatStyle=FlatStyle.Flat };
            var cancel = new Button { Text=T("Отмена","Cancel"), Bounds=new(526,490,156,34), FlatStyle=FlatStyle.Flat, DialogResult=DialogResult.Cancel };
            form.Controls.AddRange([save,cancel]);
            form.CancelButton=cancel;
            save.Click += (_,_) =>
            {
                var values = names.Select(n=>n.Text.Trim()).ToArray();
                if (!values.All(Club.ValidName) || values.Distinct(StringComparer.OrdinalIgnoreCase).Count()!=values.Length)
                {
                    MessageBox.Show(form,T("Нужны разные имена до 16 символов. Начните с буквы или цифры. Допустимы пробел, дефис и подчёркивание.",
                        "Use different names of 1–16 characters. Start with a letter or digit. Spaces, hyphens and underscores are allowed."));
                    return;
                }
                for(int i=0;i<values.Length;i++)
                {
                    club.Bots[i].Name=values[i];
                    club.Bots[i].Style=styles[i].SelectedIndex;
                }
                if(touched || pick.SelectedIndex!=initialPick)
                    club.Pick=pick.SelectedIndex==0 ? "auto" : eligible[pick.SelectedIndex-1].Id;
                form.DialogResult=DialogResult.OK;
            };
            if(form.ShowDialog(owner)!=DialogResult.OK) return;
            Directory.CreateDirectory(club.Home);
            var temp = storage.PathFor(relative + "/" + Guid.NewGuid().ToString("N") + ".tmp");
            try
            {
                File.WriteAllText(temp,club.Serialize(),new System.Text.UTF8Encoding(false));
                File.Move(temp,club.Settings,true);
            }
            finally { File.Delete(temp); }
        }
        catch(Exception e)
        {
            Log(e);
            MessageBox.Show(owner,T("Не удалось прочитать или сохранить профили соперников.","Unable to read or save opponent profiles."));
        }
    }
}
