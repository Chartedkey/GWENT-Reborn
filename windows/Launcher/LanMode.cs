using System.Diagnostics;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Text.Json;
using Reborn;

internal sealed partial class LauncherForm
{
    private readonly Label lanStatus = new() { AutoSize = true, ForeColor = Color.Gainsboro };
    private readonly LinkLabel lanAddress = new() { AutoSize = true, LinkColor = Color.LightSkyBlue, Visible = false };
    private readonly LinkLabel lanCode = new() { AutoSize = true, LinkColor = Color.LightSkyBlue, Visible = false };
    private readonly LinkLabel lanTrust = new() { AutoSize = true, LinkColor = Color.LightSkyBlue, Visible = false };
    private Process? lanProcess;
    private bool lanDesired;
    private LanConnection? lanConnection;
    private long? lanPlayer;
    private string? lanInvitation;
    private string? lanServerCard;
    private string? enteredLanAddress;
    private LanStabilityProbe? lanProbe;

    private static bool IsLanAddress(string input)
    {
        if (!IPAddress.TryParse(input, out var address) || address.AddressFamily != AddressFamily.InterNetwork ||
            address.ToString() != input) return false;
        var bytes = address.GetAddressBytes();
        return bytes[0] == 10 || bytes[0] == 172 && bytes[1] is >= 16 and <= 31 || bytes[0] == 192 && bytes[1] == 168;
    }

    private static bool IsLanCode(string value) =>
        Regex.IsMatch(value, @"\A[A-Za-z0-9]{6,12}\z");

    private async void ChooseLanMode()
    {
        if (busy) return;
        using var dialog = new Form { Text = T("Режим игры", "Play mode"), ClientSize = new(440, 290),
            FormBorderStyle = FormBorderStyle.FixedDialog, StartPosition = FormStartPosition.CenterParent,
            MinimizeBox = false, MaximizeBox = false };
        var controls = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.TopDown,
            WrapContents = false, Padding = new(12) };
        dialog.Controls.Add(controls);
        var modes = Picker(T("Автономная игра", "Offline play"), T("Создать LAN-сервер", "Host LAN server"),
            T("Подключиться к LAN-серверу", "Join LAN server"), "Reborn Server");
        modes.Width = 385;
        modes.SelectedIndex = 0;
        var interfaces = Picker();
        interfaces.Width = 385;
        foreach (var address in NetworkInterface.GetAllNetworkInterfaces()
            .Where(item => item.OperationalStatus == OperationalStatus.Up)
            .SelectMany(item => item.GetIPProperties().UnicastAddresses)
            .Select(item => item.Address.ToString()).Where(IsLanAddress).Distinct())
            interfaces.Items.Add(address);
        if (interfaces.Items.Count > 0) interfaces.SelectedIndex = 0;
        var host = new TextBox { Width = 385, MaxLength = 15, Text = preferences.LastLanAddress,
            PlaceholderText = T("IPv4 хоста", "Host IPv4") };
        var invitation = new TextBox { Width = 385, MaxLength = 100,
            PlaceholderText = T("Короткий код или длинное приглашение", "Short code or long invitation") };
        var hostCode = new TextBox { Width = 385, MaxLength = 12,
            PlaceholderText = T("6–12 латинских букв или цифр. Можно оставить пустым.", "6–12 Latin letters or digits. Optional.") };
        var generate = new Button { AutoSize = true, Text = T("Сгенерировать код", "Generate code") };
        generate.Click += (_, _) =>
        {
            const string alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
            hostCode.Text = new string(Enumerable.Range(0, 8)
                .Select(_ => alphabet[RandomNumberGenerator.GetInt32(alphabet.Length)]).ToArray());
        };
        var replaceTrust = new CheckBox { AutoSize = true,
            Text = T("Подтвердить сервер заново", "Verify the server again") };
        var linkHint = new Label { AutoSize = true, MaximumSize = new Size(390,0),
            Text = T("Вставьте карточку из раздела «Компьютеры». Для повторного входа оставьте поле пустым. Для отключения выберите «Автономная игра».",
                     "Paste the card from Computers. Leave it blank to reconnect. Select Offline play to disconnect.") };
        var card = new TextBox { Width = 385, MaxLength = 170, PlaceholderText = "RS1 …", UseSystemPasswordChar = true };
        controls.Controls.AddRange([modes, interfaces, hostCode, generate, host, invitation, replaceTrust, linkHint, card]);
        var confirm = new Button { AutoSize = true, Text = T("Продолжить", "Continue"), DialogResult = DialogResult.OK };
        var cancel = new Button { AutoSize = true, Text = T("Отмена", "Cancel"), DialogResult = DialogResult.Cancel };
        controls.Controls.AddRange([confirm, cancel]);
        dialog.AcceptButton = confirm;
        dialog.CancelButton = cancel;
        void RefreshMode()
        {
            linkHint.Visible = card.Visible = modes.SelectedIndex == 3;
            interfaces.Visible = hostCode.Visible = generate.Visible = modes.SelectedIndex == 1;
            host.Visible = invitation.Visible = replaceTrust.Visible = modes.SelectedIndex == 2;
            confirm.Enabled = modes.SelectedIndex switch
            {
                1 => interfaces.SelectedItem is string && (hostCode.Text.Trim().Length == 0 || IsLanCode(hostCode.Text.Trim())),
                2 => IsLanAddress(host.Text.Trim()) && (IsLanCode(invitation.Text.Trim()) ||
                    Regex.IsMatch(invitation.Text.Trim(), @"\AR1-[0-9a-f]{64}-[0-9a-f]{32}\z")),
                3 => card.Text.Trim().Length == 0 ? File.Exists(storage.PathFor("Settings/LAN/Device.v1")) :
                    Regex.IsMatch(card.Text.Trim(), @"\A(?:RS1|RS2 [1-9][0-9]{0,18}) [0-9.]{7,15} [a-f0-9]{64} [a-f0-9]{64}\z"),
                _ => true,
            };
        }
        modes.SelectedIndexChanged += (_, _) => RefreshMode();
        host.TextChanged += (_, _) => RefreshMode();
        hostCode.TextChanged += (_, _) => RefreshMode();
        invitation.TextChanged += (_, _) => RefreshMode();
        card.TextChanged += (_, _) => RefreshMode();
        RefreshMode();
        if (ShowTavernDialog(dialog) != DialogResult.OK) return;
        var linked = modes.SelectedIndex == 3;
        if (!linked && preferences.LinkedPlayer != null)
        {
            preferences = preferences with { LinkedPlayer = null };
            WritePreferences();
        }
        lanDesired = modes.SelectedIndex != 0;
        StopLan();
        if (!lanDesired)
        {
            lanStatus.Text = T("Автономная игра", "Offline play");
            return;
        }
        if (!packageVerified || offline.LaunchBlocker() is not null)
        {
            lanStatus.Text = T("Сначала подготовьте игровое окружение.", "Prepare the game environment first.");
            return;
        }
        if (!await EnsureUnifiedProfilesAsync(interactive: false))
        {
            lanDesired = false;
            lanStatus.Text = T("Автономная игра", "Offline play");
            RefreshPlay();
            return;
        }
        var runtime = new OfflineRuntime(storage.Root, storage, lanProfile: true);
        var catalog = await ReadProfileCatalogAsync(runtime);
        if (catalog is null || IsDisposed) return;
        var addressToUse = modes.SelectedIndex == 1 ? (string)interfaces.SelectedItem! : host.Text.Trim();
        var action = modes.SelectedIndex == 1 ? "host" : "join";
        var invite = invitation.Text.Trim();
        try
        {
            if (linked)
            {
                if(card.Text.Trim().StartsWith("RS2 ",StringComparison.Ordinal))
                {
                    var fields=card.Text.Trim().Split(' ');
                    if(catalog.Profiles.Length!=0 || !long.TryParse(fields[1],out var restoring))
                    {
                        MessageBox.Show(this,T("Для восстановления требуется пустая установка без профилей.","Restoration requires an empty installation."));
                        return;
                    }
                    if(MessageBox.Show(this,T($"Восстановить ID {restoring}? После одобрения прежний компьютер потеряет доступ. Затем нажмите «Синхронизация».",
                        $"Recover ID {restoring}? Approval revokes the old computer. Then select Sync profile."),"Reborn Server",
                        MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)==DialogResult.Yes)
                        StartLan("linked","","RS1 "+string.Join(" ",fields.Skip(2)),"",false,restoring,"Restore");
                    return;
                }
                var profile = catalog.Profiles.FirstOrDefault(p => p.Id == catalog.ActiveId);
                if (profile == null)
                {
                    lanStatus.Text = T("Сначала выберите локальный профиль.", "Select a local profile first.");
                    return;
                }
                if (card.Text.Trim().Length > 0 && MessageBox.Show(this,
                    T($"Привязать {profile.Username} (ID {profile.Id})? Сервер получит никнейм, ID, статус, фракции и итоги Friend Match. Используйте только карточку своего сервера.",
                      $"Link {profile.Username} (ID {profile.Id})? Your server will receive the name, ID, status, factions and Friend Match results. Only use a trusted card."),
                    "Reborn Server", MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
                StartLan("linked", "", card.Text.Trim(), "", false, profile.Id, profile.Username);
                return;
            }
            if (catalog.Profiles.Length == 0)
            {
                var username = AskForFirstProfile();
                if (username is null) return;
                busy = true;
                table.Enabled = false;
                using var timeout = new CancellationTokenSource(TimeSpan.FromMinutes(2));
                await runtime.CreateProfileAsync(AppContext.BaseDirectory, username, timeout.Token);
                catalog = await runtime.ProfilesAsync(AppContext.BaseDirectory, null, timeout.Token);
            }
            if (catalog.ActiveId is not long id) throw new InvalidDataException(T("Выберите LAN-профиль.", "Select a LAN profile."));
            StartLan(action, addressToUse, invite, hostCode.Text.Trim(), replaceTrust.Checked, id);
        }
        catch (Exception error)
        {
            Log(error);
            lanStatus.Text = T("Не удалось запустить режим LAN.", "Could not start LAN mode.");
        }
        finally
        {
            if (linked && lanProcess is null) lanDesired = false;
            busy = false;
            table.Enabled = true;
            RefreshPlay();
        }
    }

    private void StartLan(string action, string address, string invitation, string code, bool replaceTrust, long player, string nickname = "")
    {
        var package = AppContext.BaseDirectory;
        PackageIntegrity.Verify(package);
        var runtime = Path.Combine(package, "runtime");
        var cache = Directory.CreateDirectory(storage.PathFor("Cache/Sessions")).FullName;
        var db = storage.PathFor("Profiles/LAN/Matches.sqlite3");
        var info = new ProcessStartInfo(Path.Combine(runtime, "python", "python.exe")) {
            WorkingDirectory = package, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false), StandardOutputEncoding = Encoding.UTF8
        };
        foreach (var key in info.Environment.Keys.Where(key => key.EndsWith("_PROXY", StringComparison.OrdinalIgnoreCase)).ToArray())
            info.Environment.Remove(key);
        foreach (var arg in new[] { "-E", "-s", "-B", Path.Combine(package, "tools", "lan", "launcher_service.py"),
            "--source", Path.Combine(runtime, "ai"), "--database", db, "--cache", cache,
            "--state", storage.PathFor("Settings/LAN"), "--diagnostics", storage.PathFor("Logs/Windows/lan-service.log") })
            info.ArgumentList.Add(arg);
        var process = Process.Start(info) ?? throw new IOException("LAN service could not start.");
        lanDesired = true;
        lanProcess = process;
        lanPlayer = player;
        lanConnection = null;
        enteredLanAddress = action == "join" ? address : null;
        _ = process.StandardError.BaseStream.CopyToAsync(Stream.Null);
        lanStatus.Text = T("Подключение LAN…", "Connecting to LAN…");
        RefreshPlay();
        SendLan(process, new { command = action, address, invitation, nickname, code, replace_trust = replaceTrust, player = player.ToString(System.Globalization.CultureInfo.InvariantCulture) });
        _ = ReadLan(process);
    }

    private static void SendLan(Process process, object data) =>
        process.StandardInput.WriteLine(JsonSerializer.Serialize(data));

    private async Task ReadLan(Process process)
    {
        try
        {
            while (await process.StandardOutput.ReadLineAsync() is { } line)
            {
                if (process != lanProcess || IsDisposed) break;
                using var document = JsonDocument.Parse(line);
                var value = document.RootElement;
                switch (value.GetProperty("event").GetString())
                {
                    case "approval":
                        lanStatus.Text = T("Подтвердите в «Компьютеры» · ", "Confirm in Computers · ") + value.GetProperty("fingerprint").GetString();
                        break;
                    case "link_failed":
                        lanStatus.Text = T("Проверьте карточку, выбранный профиль и доступ к серверу.", "Check the card, active profile and server access.");
                        break;
                    case "link_state":
                        lanStatus.Text = "Reborn Server · " + (value.GetProperty("state").GetString() switch
                        {
                            "connected" => T("второй игрок подключён", "peer connected"),
                            "waiting" => T("ожидание второго игрока", "waiting for peer"),
                            "pin" => T("сертификат изменился", "certificate changed"),
                            "revoked" => T("доступ отозван", "access revoked"),
                            _ => T("повтор подключения…", "reconnecting…")
                        });
                        break;
                    case "invitation":
                        lanInvitation = value.GetProperty("code").GetString();
                        lanServerCard = value.GetProperty("card").GetString();
                        if (lanProbe is not null) Console.WriteLine(JsonSerializer.Serialize(new { card = lanServerCard }));
                        var address = value.GetProperty("address").GetString()!;
                        lanAddress.Text = address + "  ·  " + T("Копировать IP", "Copy IP");
                        lanAddress.Click += CopyLanAddress;
                        lanAddress.Tag = address;
                        lanAddress.Visible = true;
                        lanCode.Text = lanInvitation + "  ·  " + T("Копировать код", "Copy code");
                        lanTrust.Text = T("Копировать карточку сервера", "Copy server card");
                        lanTrust.Click += CopyLanTrust;
                        lanTrust.Visible = true;
                        lanCode.Click += CopyLanCode;
                        lanCode.Visible = true;
                        lanStatus.Text = T("Код действует 3 минуты. Для первого подключения передайте карточку сервера.",
                            "The code lasts 3 minutes. Share the server card for the first connection.");
                        break;
                    case "trust_required":
                        if ((lanProbe?.Card ?? AskForServerCard()) is { } card) SendLan(process, new { command = "trust", card });
                        else { StopLan(); lanStatus.Text = T("Подключение отменено.", "Connection canceled."); }
                        break;
                    case "confirm_guest":
                        var accepted = lanProbe is not null || MessageBox.Show(this, T("Разрешить подключение гостя с кодом приглашения?",
                            "Allow the guest who presented the invitation code to connect?"), Text,
                            MessageBoxButtons.YesNo, MessageBoxIcon.Question) == DialogResult.Yes;
                        SendLan(process, new { command = "decision", accept = accepted,
                            request_id = value.GetProperty("request_id").GetString() });
                        break;
                    case "ready":
                        if (value.TryGetProperty("linked", out var flag) && flag.GetBoolean())
                        {
                            preferences = preferences with { LinkedPlayer = lanPlayer };
                            WritePreferences();
                        }
                        lanConnection = new LanConnection(value.GetProperty("port").GetInt32(), value.GetProperty("token").GetString()!, lanPlayer);
                        lanInvitation = null;
                        lanCode.Visible = false;
                        if (enteredLanAddress is { } last)
                        {
                            preferences = preferences with { LastLanAddress = last };
                            WritePreferences();
                        }
                        RefreshPlay();
                        break;
                    case "reconnecting":
                        if (lanProbe is not null) lanProbe.SawRetry = true;
                        lanStatus.Text = T("Восстановление связи LAN…", "Reconnecting to LAN…");
                        break;
                    case "presence":
                        if (lanProbe is not null)
                        {
                            lanProbe.Connected = value.GetProperty("connected").GetBoolean();
                            lanProbe.Presence++;
                        }
                        lanStatus.Text = value.GetProperty("connected").GetBoolean()
                            ? T("LAN · второй игрок подключён", "LAN · second player connected")
                            : T("LAN · ожидание второго игрока", "LAN · waiting for peer");
                        break;
                    case "rejected":
                    case "expired":
                    case "attempts_exhausted":
                        lanStatus.Text = T("Код аннулирован. Создайте новый LAN-сеанс.", "Code expired or locked. Start a new LAN session.");
                        break;
                    case "error" when value.GetProperty("reason").GetString() == "certificate_mismatch":
                        lanStatus.Text = T("Сертификат изменился. Получите карточку у хоста и подтвердите сервер заново.",
                            "Certificate changed. Get the server card from the host and verify again.");
                        break;
                    case "error":
                    case "disconnected":
                        lanStatus.Text = T("LAN-сеанс завершён или не подтверждён.", "LAN session ended or was not confirmed.");
                        break;
                }
            }
        }
        catch (Exception error) when (error is IOException or InvalidOperationException or JsonException or System.Runtime.InteropServices.ExternalException)
        {
            if (process == lanProcess) lanStatus.Text = T("Связь с LAN-службой потеряна.", "Lost contact with the LAN service.");
        }
        finally { if (process == lanProcess) { lanDesired = false; StopLan(); } }
    }

    private sealed class LanStabilityProbe(string? card)
    {
        public string? Card { get; } = card;
        public bool Connected { get; set; }
        public bool SawRetry { get; set; }
        public int Presence { get; set; }
    }

    internal int VerifyLanStability(string action, string address, string? card)
    {
        var temporary = Environment.GetEnvironmentVariable("RUNNER_TEMP");
        if (Environment.GetEnvironmentVariable("CI") != "true" || string.IsNullOrEmpty(temporary) ||
            !storage.Root.StartsWith(Path.TrimEndingDirectorySeparator(temporary) + Path.DirectorySeparatorChar,
                StringComparison.OrdinalIgnoreCase) || !IsLanAddress(address) ||
            action is not ("host" or "join") || action == "join" && card is null)
            return 2;

        const string invitation = "H5YX9D";
        var probe = new LanStabilityProbe(card);
        lanProbe = probe;
        using var timer = new System.Windows.Forms.Timer { Interval = 200 };
        var clock = Stopwatch.StartNew();
        var result = 1;
        LanConnection? bridge = null;
        Process? service = null;
        TimeSpan ready = default;
        Shown += (_, _) =>
        {
            StartLan(action, address, invitation, invitation, true,
                action == "host" ? 1000000000101 : 1000000000102);
            service = lanProcess;
            timer.Start();
        };
        timer.Tick += (_, _) =>
        {
            if (bridge is null && lanConnection is not null && probe.Connected)
            {
                bridge = lanConnection;
                ready = clock.Elapsed;
                Console.WriteLine("{\"phase\":\"ready\"}");
            }
            if (service != lanProcess || clock.Elapsed > TimeSpan.FromSeconds(155))
            {
                Console.Error.WriteLine("The packaged Windows LAN service stopped or timed out.");
                Close();
            }
            else if (bridge is not null && clock.Elapsed - ready >= TimeSpan.FromSeconds(120))
            {
                if (ReferenceEquals(bridge, lanConnection) && probe.Connected && probe.Presence >= 35 &&
                    (action != "join" || probe.SawRetry))
                {
                    Console.WriteLine("PASS: packaged WinForms LAN " + action + ", 120s on private IPv4.");
                    result = 0;
                }
                Close();
            }
        };
        Application.Run(this);
        return result;
    }

    private string? AskForServerCard()
    {
        using var dialog = new Form { Text = T("Подтверждение сервера", "Verify server"),
            ClientSize = new(470, 160), StartPosition = FormStartPosition.CenterParent,
            FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false, MinimizeBox = false };
        var panel = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.TopDown, Padding = new(12) };
        dialog.Controls.Add(panel);
        panel.Controls.Add(new Label { AutoSize = true, MaximumSize = new(430, 0), Text = T(
            "Вставьте карточку, полученную от хоста через доверенный канал.", "Paste the server card shared by the host through a trusted channel.") });
        var field = new TextBox { Width = 430, MaxLength = 100 };
        var confirm = new Button { AutoSize = true, Text = T("Сверить и подключиться", "Verify and connect"), DialogResult = DialogResult.OK };
        var cancel = new Button { AutoSize = true, Text = T("Отмена", "Cancel"), DialogResult = DialogResult.Cancel };
        confirm.Enabled = false;
        field.TextChanged += (_, _) => confirm.Enabled = field.Text.Trim().Length > 0;
        panel.Controls.AddRange([field, confirm, cancel]);
        dialog.AcceptButton = confirm;
        dialog.CancelButton = cancel;
        return ShowTavernDialog(dialog) == DialogResult.OK ? field.Text.Trim() : null;
    }

    private void CopyLanTrust(object? sender, EventArgs args)
    {
        if (lanServerCard is { } card) Clipboard.SetText(card);
    }

    private void CopyLanCode(object? sender, EventArgs args)
    {
        if (lanInvitation is { } invitation) Clipboard.SetText(invitation);
    }

    private void CopyLanAddress(object? sender, EventArgs args)
    {
        if (lanAddress.Tag is string address) Clipboard.SetText(address);
    }

    private void StopLan()
    {
        var process = lanProcess;
        lanProcess = null;
        lanConnection = null;
        lanInvitation = null;
        enteredLanAddress = null;
        lanServerCard = null;
        lanTrust.Click -= CopyLanTrust;
        lanTrust.Visible = false;
        lanAddress.Click -= CopyLanAddress;
        lanAddress.Visible = false;
        lanCode.Click -= CopyLanCode;
        lanCode.Visible = false;
        if (process is not null)
        {
            try { process.StandardInput.Close(); } catch (IOException) { }
            Task.Run(() =>
            {
                using (process)
                {
                    if (!process.WaitForExit(6000)) process.Kill(entireProcessTree: true);
                }
            });
        }
        RefreshPlay();
    }
}
