    private sealed record Outbox(int Matches, int Commands, int Conflicts, string Result);
    private string outboxLabel = "";
    private int outboxTicket;
    private async void CheckOutbox(bool send = false, int attempt = 0)
    {
        if (!storageB2 || !packageVerified || lanProbe != null || IsDisposed) return;
        int ticket = ++outboxTicket;
        var link = lanConnection;
        long? target = send && link != null && preferences.LinkedPlayer == lanPlayer ? lanPlayer : null;
        await Task.Delay(350);
        while (!IsDisposed && ticket == outboxTicket && (busy || !Enabled)) await Task.Delay(1000);
        if (IsDisposed || ticket != outboxTicket || send && (!target.HasValue || target != lanPlayer || link != lanConnection)) return;
        busy = true;
        table.Enabled = false;
        bool retry = false;
        try {
            using var timeout = new CancellationTokenSource(TimeSpan.FromMinutes(2));
            string[] cmd = target is long uid ? ["w44","outbox",uid.ToString(System.Globalization.CultureInfo.InvariantCulture)] : ["w44","outbox"];
            var json = await offline.UnifiedProfilesAsync(AppContext.BaseDirectory,cmd,timeout.Token);
            if (IsDisposed || ticket != outboxTicket) return;
            var q = JsonSerializer.Deserialize<Outbox>(json, new JsonSerializerOptions{PropertyNameCaseInsensitive=true})
                ?? throw new InvalidDataException();
            outboxLabel = q.Conflicts > 0 ? T(" · Конфликт синхронизации"," · Sync conflict") :
                q.Matches > 0 ? T($" · Матчей в очереди {q.Matches}",$" · Matches queued {q.Matches}") :
                q.Result == "retry" ? T(" · Проверьте синхронизацию"," · Check sync") : "";
            if (q.Result == "sent") status.Text=T("Прогресс синхронизирован.","Progress synced.");
            retry = q.Result is "retry" or "pending";
        } catch (Exception) {
            if (!IsDisposed) outboxLabel = T(" · Проверьте синхронизацию"," · Check sync");
            retry = true;
        } finally {
            busy=false;
            if (!IsDisposed) { table.Enabled=true; RefreshPlay(); }
        }
        if (send && retry && attempt < 3) {
            await Task.Delay(10000 << attempt);
            if (!IsDisposed && ticket == outboxTicket && link == lanConnection && target == lanPlayer)
                CheckOutbox(true,attempt+1);
        }
    }
