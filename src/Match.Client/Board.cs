using Godot;
using Reborn.Local;
using Reborn.Match;
using System.Net;

namespace Reborn.Client;

public partial class Board : Control
{
    private readonly Color accent = new("#92e1cd");
    private VBoxContainer body = null!;
    private MatchSession? session;
    private PlayerView? view;
    private SpinBox? portInput;
    private LineEdit? addressInput;
    private LineEdit? inviteInput;
    private string roomAddress = "127.0.0.1";
    private RoomView? roomView;
    private bool original;
    private bool peerPaused;
    private bool reconnecting;
    private int port = 4242;
    private string? selectedCard;
    private bool selectedLeader;
    private bool russian;
    private bool busy;
    private bool waiting;
    private bool forceRefresh;
    private double pollDelay;
    private string? notice;

    public override void _Ready()
    {
        var args = OS.GetCmdlineUserArgs();
        bool twoClients = args.Contains("--smoke-two-client");
        if (twoClients || args.Contains("--smoke"))
        {
            var address = OS.GetEnvironment("REBORN_SMOKE_IPV4");
            RunSmoke(twoClients, address, args.Contains("--original"));
            return;
        }

        ShowMenu();
    }

    public override void _Process(double delta)
    {
        if (session is null || busy || view is { Outcome: not Outcome.InProgress })
            return;

        pollDelay -= delta;
        if (pollDelay <= 0)
        {
            pollDelay = 0.25;
            Refresh();
        }
    }

    public override void _ExitTree()
    {
        if (session is not null)
            _ = session.DisposeAsync().AsTask();
    }

    private void ResetLayout(string title)
    {
        foreach (var child in GetChildren())
        {
            RemoveChild(child);
            child.QueueFree();
        }

        var margin = new MarginContainer();
        margin.SetAnchorsAndOffsetsPreset(LayoutPreset.FullRect);
        foreach (var side in new[] { "top", "bottom", "left", "right" })
            margin.AddThemeConstantOverride($"margin_{side}", 24);
        AddChild(margin);
        var shell = new VBoxContainer();
        shell.AddThemeConstantOverride("separation", 10);
        margin.AddChild(shell);

        var header = new HBoxContainer();
        shell.AddChild(header);
        var heading = AddLabel(header, title, 26);
        heading.SizeFlagsHorizontal = SizeFlags.ExpandFill;
        AddButton(header, russian ? "EN" : "RU", () =>
        {
            if (!busy)
            {
                if (portInput is not null)
                    port = (int)portInput.Value;
                if (addressInput is not null)
                    roomAddress = addressInput.Text;
                var invitation = inviteInput?.Text;
                russian = !russian;
                Redraw();
                if (inviteInput is not null)
                    inviteInput.Text = invitation ?? "";
            }
        });
        if (session is not null)
            AddButton(header, T("Menu", "Меню"), Leave, !busy);

        body = new VBoxContainer { SizeFlagsVertical = SizeFlags.ExpandFill };
        body.AddThemeConstantOverride("separation", 8);
        shell.AddChild(body);
        portInput = null;
        addressInput = null;
        inviteInput = null;
    }

    private void Redraw()
    {
        if (session is null)
            ShowMenu();
        else if (view is not null)
            ShowMatch(reconnecting ? view with { LegalActions = [] } : view);
        else
            ShowWaiting();
    }

    private void ShowMenu()
    {
        ResetLayout(T("Reborn · Local Match", "Reborn · Локальный матч"));
        var scenario = new CheckButton
        {
            Text = T("Original scenario: Expedition and Foundry", "Авторский сценарий: Экспедиция и Литейная"),
            ButtonPressed = original
        };
        scenario.Toggled += enabled => original = enabled;
        body.AddChild(scenario);
        AddButton(body, T("Play against the bot", "Играть с ботом"), () => Start(true, true), !busy);
        var room = new HBoxContainer();
        body.AddChild(room);
        AddLabel(room, T("IPv4 address", "IPv4-адрес"));
        addressInput = new LineEdit { Text = roomAddress, CustomMinimumSize = new Vector2(150, 0) };
        room.AddChild(addressInput);
        AddLabel(room, T("Port", "Порт"));
        portInput = new SpinBox { MinValue = 1024, MaxValue = 65535, Value = port };
        room.AddChild(portInput);
        AddButton(room, T("Create room", "Создать комнату"), () => Start(true, false), !busy);

        var join = new HBoxContainer();
        body.AddChild(join);
        inviteInput = new LineEdit
        {
            PlaceholderText = T("Paste room invitation", "Вставьте приглашение в комнату"),
            MaxLength = 97,
            SizeFlagsHorizontal = SizeFlags.ExpandFill
        };
        join.AddChild(inviteInput);
        AddButton(join, T("Join room", "Подключиться"), () => Start(false, false), !busy);
        if (notice is not null)
            AddLabel(body, notice);
    }

    private void ShowWaiting()
    {
        ResetLayout(T("Local room", "Локальная комната"));
        var status = reconnecting ? T("Reconnecting…", "Восстановление соединения…")
            : waiting ? T($"Waiting for second player at {roomAddress}:{port}", $"Ожидание второго игрока на {roomAddress}:{port}")
            : T("Connecting…", "Подключение…");
        AddLabel(body, status, 22);
        if (session?.GuestInvitation is { } invitation)
        {
            AddButton(body, T("Copy invitation", "Скопировать приглашение"),
                () => DisplayServer.ClipboardSet(invitation.Export()));
        }
    }

    private async void Start(bool host, bool withBot)
    {
        if (busy || session is not null)
            return;

        port = (int)(portInput?.Value ?? port);
        roomAddress = addressInput?.Text.Trim() ?? roomAddress;
        IPAddress? address = IPAddress.Loopback;
        RoomInvitation? invitation = null;
        if (!withBot && (!IPAddress.TryParse(roomAddress, out address) || !RoomAddress.IsLocal(address)))
        {
            notice = T("Enter a loopback or private IPv4 address.", "Введите IPv4-адрес loopback или локальной сети.");
            ShowMenu();
            return;
        }
        if (!host && !RoomInvitation.TryParse(inviteInput?.Text ?? "", out invitation))
        {
            notice = T("Paste the invitation from the host.", "Вставьте приглашение от хоста.");
            ShowMenu();
            return;
        }
        busy = true;
        notice = null;
        session = new();
        ShowWaiting();
        try
        {
            await session.OpenAsync(port, host, withBot, address, invitation, original);
            pollDelay = 0;
        }
        catch (Exception error) when (MatchSession.IsConnectionError(error))
        {
            await CloseAsync(T("Could not open the local room.", "Не удалось открыть локальную комнату."));
        }
        finally
        {
            busy = false;
            Redraw();
        }
    }

    private async void Refresh()
    {
        busy = true;
        try
        {
            var response = await session!.ViewAsync();
            if (response.Status == "rejected" && response.View is null)
                await CloseAsync(T("The local room is unavailable.", "Локальная комната недоступна."));
            else
                Receive(response);
        }
        catch (Exception error) when (MatchSession.IsConnectionError(error))
        {
            ScheduleReconnect();
        }
        finally
        {
            busy = false;
            if (forceRefresh)
            {
                forceRefresh = false;
                Redraw();
            }
        }
    }

    private async void Act(int revision, ActionChoice action)
    {
        if (busy || reconnecting || revision != view?.Revision || !view.LegalActions.Contains(action))
            return;

        busy = true;
        notice = null;
        try
        {
            var response = await session!.ActAsync(revision, action);
            if (response.Error == "action_unconfirmed")
                notice = T("Connection restored. Check the refreshed board.", "Связь восстановлена. Проверьте обновлённое поле.");
            else if (response.Status == "rejected")
                notice = T("Move rejected. The board has been refreshed.", "Ход отклонён. Поле обновлено.");
            Receive(response);
        }
        catch (Exception error) when (MatchSession.IsConnectionError(error))
        {
            ScheduleReconnect();
        }
        finally
        {
            busy = false;
            forceRefresh = false;
            Redraw();
        }
    }

    private void ScheduleReconnect()
    {
        if (session is null)
            return;
        pollDelay = 2;
        if (!reconnecting)
        {
            reconnecting = true;
            forceRefresh = true;
        }
    }

    private void Receive(RoomResponse response)
    {
        if (reconnecting)
        {
            reconnecting = false;
            forceRefresh = true;
        }
        bool paused = response.Status == "paused";
        if (response.View is { } projection && (projection.State.Revision != view?.Revision || paused != peerPaused))
        {
            view = projection.State;
            roomView = projection;
            peerPaused = paused;
            selectedCard = null;
            selectedLeader = false;
            forceRefresh = true;
        }
        if (!waiting && response.Status == "waiting")
        {
            waiting = true;
            forceRefresh = true;
        }
    }

    private async void Leave()
    {
        if (busy)
            return;

        busy = true;
        try
        {
            await CloseAsync(null);
        }
        finally
        {
            busy = false;
            forceRefresh = false;
            Redraw();
        }
    }

    private async Task CloseAsync(string? message)
    {
        var current = session;
        session = null;
        view = null;
        waiting = false;
        peerPaused = false;
        reconnecting = false;
        roomView = null;
        selectedCard = null;
        selectedLeader = false;
        notice = message;
        forceRefresh = true;
        if (current is not null)
            await current.DisposeAsync();
    }

    private void ShowMatch(PlayerView snapshot)
    {
        ResetLayout(T($"Round {snapshot.Round}", $"Раунд {snapshot.Round}"));
        var status = snapshot.Outcome == Outcome.InProgress
            ? snapshot.Own.Passed ? T("You passed", "Вы спасовали")
            : snapshot.Turn == snapshot.Seat ? T("Your turn", "Ваш ход") : T("Opponent's turn", "Ход соперника")
            : ResultText(snapshot);
        if (reconnecting)
            status = T("Reconnecting…", "Восстановление соединения…");
        else if (peerPaused)
            status = T("Waiting for the other player to reconnect", "Ожидание переподключения второго игрока");
        AddLabel(body, status, 20).AddThemeColorOverride("font_color", accent);
        DrawSide(snapshot, false);
        DrawSide(snapshot, true);
        DrawHand(snapshot);
        if (roomView is { History: { Length: > 0 } history })
        {
            var log = AddLabel(body, MoveText(history[^1], snapshot.Seat));
            log.MouseFilter = MouseFilterEnum.Stop;
            log.TooltipText = string.Join("\n", history.Select(move => MoveText(move, snapshot.Seat)));
        }
        if (notice is not null)
            AddLabel(body, notice);
    }

    private void DrawSide(PlayerView snapshot, bool own)
    {
        var side = own ? snapshot.Own : snapshot.Opponent;
        var projection = roomView!;
        var discard = own ? projection.OwnDiscard : projection.OpponentDiscard;
        var units = own ? projection.OwnUnits : projection.OpponentUnits;
        var title = own ? T("You", "Вы") : T("Opponent", "Соперник");
        AddLabel(body, T(
            $"{title}   ·   Score {side.Rows.Sum(row => row.Score)}   ·   Wins {side.Wins}   ·   Deck {side.DeckCount}   ·   Discard {side.Discard.Length}",
            $"{title}   ·   Счёт {side.Rows.Sum(row => row.Score)}   ·   Победы {side.Wins}   ·   Колода {side.DeckCount}   ·   Сброс {side.Discard.Length}"), 17)
            .TooltipText = string.Join(", ", discard.Select(card => CardName(card.DefinitionId)));
        if (!own)
            AddLabel(body, T($"Hidden hand {side.HandCount}   ·   Leader {Availability(side)}",
                $"Скрытая рука {side.HandCount}   ·   Лидер {Availability(side)}"));

        for (var index = 0; index < side.Rows.Length; index++)
        {
            var row = side.Rows[index];
            var lane = new HBoxContainer();
            lane.CustomMinimumSize = new Vector2(0, 37);
            body.AddChild(lane);
            var play = own && selectedCard is not null
                ? snapshot.LegalActions.SingleOrDefault(action => action.Move == Move.Play
                    && action.Hand is { } hand && projection.Hand[hand].InstanceId == selectedCard
                    && action.Row == index) : null;
            var laneButton = AddButton(lane, $"{RowName(index)}    {row.Score}{(row.Lit ? "  ✦" : "")}",
                () => { if (play is not null) Act(snapshot.Revision, play); }, play is not null);
            laneButton.CustomMinimumSize = new Vector2(170, 0);
            for (var targetIndex = 0; targetIndex < row.Units.Length; targetIndex++)
            {
                var unit = row.Units[targetIndex];
                var definitionId = units[index][targetIndex].DefinitionId;
                var target = own && selectedLeader
                    ? snapshot.LegalActions.SingleOrDefault(action => action.Move == Move.Lead
                        && action.Row == index && action.Target == targetIndex) : null;
                AddButton(lane, $"{CardName(definitionId)}   {unit.Power}",
                    () => { if (target is not null) Act(snapshot.Revision, target); }, target is not null);
            }
        }
    }

    private void DrawHand(PlayerView snapshot)
    {
        var bar = new HBoxContainer();
        body.AddChild(bar);
        AddLabel(bar, T("Hand", "Рука"), 17);
        for (var index = 0; index < snapshot.Hand.Length; index++)
        {
            var handIndex = index;
            var card = roomView!.Hand[index];
            var button = AddButton(bar, CardName(card.DefinitionId), () =>
            {
                selectedCard = card.InstanceId;
                selectedLeader = false;
                Redraw();
            }, snapshot.LegalActions.Any(action => action.Move == Move.Play && action.Hand == handIndex));
            button.TooltipText = card.DefinitionId switch
            {
                "fixture/beacon" => T("Light a row", "Осветить ряд"),
                "original/surveyor" => T("Gains 1 per other occupied lane", "Получает 1 за каждый другой занятый ряд"),
                "original/relay" => T("Gives 2 to the first unit in the next lane", "Даёт 2 первому отряду в следующем ряду"),
                "fixture/lookout" or "fixture/porter" => T("Place a unit", "Поставить отряд"),
                _ => ""
            };
            if (selectedCard == card.InstanceId)
                button.AddThemeColorOverride("font_color", accent);
        }

        var leader = AddButton(bar, T($"Leader {Availability(snapshot.Own)}", $"Лидер {Availability(snapshot.Own)}"), () =>
        {
            selectedLeader = true;
            selectedCard = null;
            Redraw();
        }, snapshot.LegalActions.Any(action => action.Move == Move.Lead));
        if (selectedLeader)
            leader.AddThemeColorOverride("font_color", accent);
        var pass = snapshot.LegalActions.SingleOrDefault(action => action.Move == Move.Pass);
        AddButton(bar, T("Pass", "Пас"), () => { if (pass is not null) Act(snapshot.Revision, pass); }, pass is not null);
    }

    private string MoveText(PublicMove move, Seat seat)
    {
        var who = move.Seat == seat ? T("You", "Вы") : T("Opponent", "Соперник");
        var description = move.Move switch
        {
            Move.Play => T("played a card", "разыграл карту"),
            Move.Lead => T("used the leader", "активировал лидера"),
            Move.Pass => T("passed", "спасовал"),
            _ => move.Move.ToString()
        };
        return $"#{move.Revision}  {who}: {description}";
    }

    private string ResultText(PlayerView snapshot) => snapshot.Outcome switch
    {
        Outcome.Draw => T("Draw", "Ничья"),
        Outcome.FirstWins when snapshot.Seat == Seat.First => T("Victory", "Победа"),
        Outcome.SecondWins when snapshot.Seat == Seat.Second => T("Victory", "Победа"),
        _ => T("Defeat", "Поражение")
    };

    private string RowName(int index) => index switch
    {
        0 => T("Near lane", "Ближний ряд"),
        1 => T("Middle lane", "Средний ряд"),
        _ => T("Far lane", "Дальний ряд")
    };

    private string CardName(string definitionId) => definitionId switch
    {
        "original/surveyor" => T("Surveyor", "Землемер"),
        "original/relay" => T("Relay", "Ретранслятор"),
        "fixture/lookout" => T("Lookout", "Дозорный"),
        "fixture/porter" => T("Porter", "Носильщик"),
        "fixture/beacon" => T("Beacon", "Маяк"),
        _ => definitionId
    };

    private string Availability(SideView side) => side.LeaderAvailable ? T("ready", "готов") : T("spent", "использован");
    private string T(string english, string localized) => russian ? localized : english;

    private static Label AddLabel(Container parent, string text, int size = 15)
    {
        var label = new Label { Text = text };
        label.AddThemeFontSizeOverride("font_size", size);
        parent.AddChild(label);
        return label;
    }

    private static Button AddButton(Container parent, string text, Action action, bool enabled = true)
    {
        var button = new Button { Text = text, Disabled = !enabled };
        button.Pressed += action;
        parent.AddChild(button);
        return button;
    }

    private async void RunSmoke(bool twoClients, string addressText, bool originalScenario)
    {
        try
        {
            var address = string.IsNullOrEmpty(addressText) ? IPAddress.Loopback : IPAddress.Parse(addressText);
            await using var first = new MatchSession();
            await using var second = new MatchSession();
            await first.OpenAsync(0, host: true, withBot: !twoClients, address, original: originalScenario);
            if (twoClients)
                await second.OpenAsync(first.LocalEndpoint.Port, host: false, withBot: false,
                    first.LocalEndpoint.Address, first.GuestInvitation);

            for (int attempt = 0; attempt < 180; attempt++)
            {
                var response = await first.ViewAsync();
                PlayerView? own = response.View?.State;
                if (own is not null)
                {
                    string expectedRules = originalScenario ? Reborn.Match.Match.OriginalRules : Reborn.Match.Match.Rules;
                    if (own.Rules != expectedRules)
                        throw new InvalidOperationException("The room is using the wrong ruleset.");
                    roomView = response.View;
                    ShowMatch(own);
                    if (own.Outcome != Outcome.InProgress)
                    {
                        if (twoClients)
                        {
                            var opponent = (await second.ViewAsync()).View?.State;
                            if (opponent is null || opponent.Revision != own.Revision || opponent.Outcome != own.Outcome)
                                throw new InvalidOperationException("Seats did not observe the same result.");
                        }
                        GD.Print($"Fixture UI smoke finished at revision {own.Revision}: {own.Outcome}");
                        GetTree().Quit();
                        return;
                    }

                    if (twoClients && own.Turn != own.Seat)
                        await SmokePlayAsync(second, (await second.ViewAsync()).View?.State);
                    else
                        await SmokePlayAsync(first, own);
                }
                await Task.Delay(60);
            }
            throw new TimeoutException("Fixture did not finish in time.");
        }
        catch (Exception error)
        {
            GD.PushError(error.ToString());
            GetTree().Quit(1);
        }
    }

    private static async Task SmokePlayAsync(MatchSession client, PlayerView? snapshot)
    {
        if (snapshot is null || FixtureBot.Choose(snapshot, 17) is not { } choice)
            return;
        var reply = await client.ActAsync(snapshot.Revision, choice);
        if (reply.Status != "ok")
            throw new InvalidOperationException($"Fixture action rejected: {reply.Error}");
    }
}
