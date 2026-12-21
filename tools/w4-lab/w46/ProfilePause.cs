    private sealed record ResumeTarget(long Id, string Name, string Mode);
    private bool linkedSession;
    private Task lanStopped = Task.CompletedTask;

    private async void ManageProfiles()
    {
        if (busy) return;
        var title = T("Локальные профили", "Local profiles");
        if (!packageVerified || offline.LaunchBlocker() is not null)
        {
            MessageBox.Show(this, T("Сначала подготовьте игровое окружение.", "Prepare the game environment first."), title);
            return;
        }
        bool resume = lanProcess != null;
        if (resume)
        {
            var previous = lanProcess;
            if (!linkedSession || lanConnection is null)
            {
                MessageBox.Show(this, T("Дождитесь подключения или выберите «Режим игры → Автономная игра».",
                    "Wait for the connection or choose Play mode → Offline play."), title);
                return;
            }
            if (MessageBox.Show(this, T("Временно отключиться от Reborn Server? После закрытия списка лаунчер вернётся на сервер с выбранным привязанным профилем.",
                    "Disconnect temporarily from Reborn Server? Closing the list will reconnect the selected linked profile."),
                    title, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes ||
                    previous != lanProcess || busy) return;
        }
        try
        {
            if (resume)
            {
                busy = true;
                table.Enabled = false;
                lanDesired = false;
                StopLan();
                lanStatus.Text = T("Соединение приостановлено", "Connection paused");
                await lanStopped;
            }
            var catalog = await ReadProfileCatalogAsync();
            if (catalog != null && !IsDisposed) await ShowProfiles(catalog);
            if (!resume || IsDisposed || lanProcess != null) return;
            busy = true;
            table.Enabled = false;
            lanStatus.Text = T("Автономная игра", "Offline play");
            async Task<R> Command<R>(params string[] args)
            {
                using var timeout = new CancellationTokenSource(TimeSpan.FromMinutes(2));
                var json = await offline.UnifiedProfilesAsync(AppContext.BaseDirectory, ["w44", ..args], timeout.Token);
                return JsonSerializer.Deserialize<R>(json, new JsonSerializerOptions { PropertyNameCaseInsensitive = true })
                       ?? throw new InvalidDataException("Profile response unavailable.");
            }
            var target = await Command<ResumeTarget>("resume");
            profileName = target.Name;
            if (target.Mode == "starter")
            {
                if (MessageBox.Show(this,
                    T($"Подключить профиль «{target.Name}» к прогрессии W4 на Reborn Server? Сделайте это до первой игры.",
                      $"Connect “{target.Name}” to W4 progression on Reborn Server? Do this before the first game."),
                    title, MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
                var summary = await Command<W45Summary>("sync", target.Id.ToString(System.Globalization.CultureInfo.InvariantCulture));
                if (summary.Conflicts != 0) throw new InvalidDataException("W4 conflict");
                status.Text = T($"{summary.Name} · Ур. {summary.Level} · Опыт {summary.Xp}", $"{summary.Name} · Level {summary.Level} · XP {summary.Xp}");
            }
            else if (target.Mode != "ready")
            {
                lanStatus.Text = T("Локальный профиль · автономная игра", "Local profile · offline play");
                return;
            }
            StartLan("linked", "", "", "", false, target.Id, target.Name);
        }
        catch (Exception error)
        {
            Log(error);
            if (IsDisposed) return;
            lanDesired = false;
            StopLan();
            lanStatus.Text = T("Автономная игра", "Offline play");
            MessageBox.Show(this, T("Не удалось восстановить связь. Проверьте активный профиль и доступ к Reborn Server. Для нового профиля повторите подключение W4 до первой игры.",
                "Could not reconnect. Check the active profile and server access. Retry W4 for a new profile before playing."), title);
        }
        finally
        {
            if (!IsDisposed) { busy = false; table.Enabled = true; RefreshPlay(); }
        }
    }
