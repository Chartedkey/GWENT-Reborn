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
                ClientSize = new Size(704,540), StartPosition = FormStartPosition.CenterParent,
                FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false,
                ForeColor = ForeColor, BackColor = BackColor, Font = new Font("Segoe UI", 10) };
            void LabelAt(string text,int x,int y,int w) =>
                form.Controls.Add(new Label { Text=text, Bounds=new(x,y,w,26), AutoEllipsis=true });
            ComboBox Picker(int x,int y,int w,string[] options,int index)
            {
                var box = new ComboBox { Bounds=new(x,y,w,30), DropDownStyle=ComboBoxStyle.DropDownList };
                box.Items.AddRange(options);
                box.SelectedIndex=index;
                form.Controls.Add(box);
                return box;
            }
            LabelAt(T("Следующая встреча","Next opponent"),18,19,183);
            string[] roles = [T("Север","North"),T("Скеллиге","Skellige"),T("Скоя’таэли","Scoia’tael"),
                T("Нильфгаард","Nilfgaard"),T("Чудовища","Monsters"),T("Стратег","Strategist"),T("Экспериментатор","Experimenter")];
            var pick = Picker(210,16,470,[T("Автоматически","Automatic"), ..roles.Select((s,i)=>s+" · "+club.Bots[i].Name)],
                1+Array.FindIndex(club.Bots,b=>b.Id==club.Pick));
            LabelAt(T("Предпочтение","Preference"),18,61,180);
            LabelAt(T("Имя","Name"),210,61,185);
            LabelAt(T("Оформление","Appearance"),418,61,118);
            LabelAt(T("Ваши В / Н / П","Your W / D / L"),553,61,135);
            var names = new List<TextBox>();
            var styles = new List<ComboBox>();
            for(int i=0;i<club.Bots.Length;i++)
            {
                int y = 90+i*36;
                var bot = club.Bots[i];
                LabelAt(roles[i],18,y+3,187);
                var name = new TextBox { Text=bot.Name, MaxLength=16, Bounds=new(210,y,190,28) };
                names.Add(name);
                form.Controls.Add(name);
                styles.Add(Picker(418,y,115,Enumerable.Range(1,8).Select(n=>T("Вариант ","Style ")+n).ToArray(),bot.Style));
                LabelAt(string.Join(" / ",new[]{"W","D","L"}.Select(r=>history.Count(h=>h[1]==bot.Id && h[2]==r))),553,y+3,135);
            }
            LabelAt(T("История встреч · время UTC","Encounters · UTC"),18,350,460);
            var list = new ListBox { Bounds=new(18,378,665,98), HorizontalScrollbar=true };
            void RefreshHistory()
            {
                list.Items.Clear();
                foreach(var h in history.Where(h=>pick.SelectedIndex==0 || h[1]==club.Bots[pick.SelectedIndex-1].Id))
                {
                    string outcome = h[2]=="W" ? T("Победа","Win") : h[2]=="D" ? T("Ничья","Draw") : T("Поражение","Loss");
                    list.Items.Add($"{h[0][6..8]}.{h[0][4..6]}.{h[0][..4]} {h[0][9..11]}:{h[0][11..13]}   {h[6]}   {outcome}   {h[5]}   {h[4]}");
                }
                if(list.Items.Count==0) list.Items.Add(T("Завершённых встреч пока нет","No completed encounters yet"));
            }
            pick.SelectedIndexChanged += (_,_)=>RefreshHistory();
            RefreshHistory();
            form.Controls.Add(list);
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
                club.Pick=pick.SelectedIndex==0 ? "auto" : club.Bots[pick.SelectedIndex-1].Id;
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
