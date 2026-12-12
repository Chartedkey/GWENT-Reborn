using System;
using System.Linq;
using System.Threading.Tasks;
using Microsoft.AspNetCore.SignalR;
using System.Reflection;
using Alsein.Extensions;
using Alsein.Extensions.IO;
using Cynthia.Card;
using Cynthia.Card.Server;

class ScriptedPlayer : ClientPlayer
{
    private bool played;
    public ScriptedPlayer(string name, bool plays)
        : base(new User(name, name), () => HubStub.Make<IHubContext<GwentHub>>())
    {
        PlayerName = name;
        Deck = new DeckModel { Name = name, Leader = CardId.EredinBrAccGlas,
            Deck = Enumerable.Repeat(CardId.GeraltOfRivia, 25).ToList() };
        _downstream.Receive += args =>
        {
            var operation = (Operation<ServerOperationType>)args.Result;
            if (operation.OperationType == ServerOperationType.BigRoundShowClose) played = false;
            if (operation.OperationType == ServerOperationType.GetMulliganInfo)
                return _downstream.SendAsync(Operation.Create(UserOperationType.MulliganInfo, -1));
            if (operation.OperationType == ServerOperationType.GetDragOrPass)
            {
                var response = new RoundInfo { IsPass = !plays || played,
                    HandCardIndex = 0, CardLocation = new CardLocation { RowPosition = RowPosition.MyRow1, CardIndex = 0 } };
                played = true;
                return _downstream.SendAsync(Operation.Create(UserOperationType.RoundOperate, response));
            }
            return Task.CompletedTask;
        };
    }
}

public class HubStub : DispatchProxy
{
    public static T Make<T>() where T : class => Create<T, HubStub>();
    protected override object Invoke(MethodInfo method, object[] args)
    {
        if (method.ReturnType == typeof(Task)) return Task.CompletedTask;
        if (method.ReturnType == typeof(IHubClients)) return Make<IHubClients>();
        if (method.ReturnType == typeof(IClientProxy)) return Make<IClientProxy>();
        throw new NotSupportedException(method.Name);
    }
}

class Program
{
    static async Task Main(string[] args)
    {
        var registry = new GwentCardTypeService();
        if (args.Contains("registry"))
        {
            foreach (var entry in GwentMap.CardMap.OrderBy(pair => pair.Key))
            {
                var card = entry.Value;
                Console.WriteLine(string.Join("\t", entry.Key, card.CardId, card.CardArtsId, card.CardType, card.Faction,
                    card.Group, card.Strength, card.CardUseInfo, card.IsDerive, string.Join("|", card.Categories ?? Array.Empty<Categorie>()),
                    registry.GetType(entry.Key).Name));
            }
            return;
        }

        GameResult result = null;
        var game = new GwentServerGame(new ScriptedPlayer("play", true), new ScriptedPlayer("pass", false),
            registry, value => result = value);
        await game.PlayGame();
        if (result == null || Math.Max(result.RedWinCount, result.BlueWinCount) != 2)
            throw new Exception("Match did not reach two wins");
        Console.WriteLine($"AUDIT: blue={result.BluePlayerName} {result.BlueWinCount} [{string.Join(",", result.BlueScore)}]; red={result.RedPlayerName} {result.RedWinCount} [{string.Join(",", result.RedScore)}]; rounds={game.CurrentRoundCount}");

        foreach (var viewer in new[] { TwoPlayer.Player1, TwoPlayer.Player2 })
        {
            var enemy = game.AnotherPlayer(game.TwoPlayerToPlayerIndex(viewer));
            var card = game.PlayersHandCard[enemy].First();
            if (game.GetCardsInfo(viewer).EnemyHandCard.Any(status => !status.IsCardBack))
                throw new Exception("Hidden enemy card visible");
            card.Status.IsReveal = true;
            if (game.GetCardsInfo(viewer).EnemyHandCard.Count(status => !status.IsCardBack) != 1)
                throw new Exception("Reveal projection mismatch");
            card.Status.IsReveal = false;
        }
        Console.WriteLine("AUDIT: hand projection passed for both seats and explicit reveal");

        var weatherGame = new GwentServerGame(new ScriptedPlayer("left", false), new ScriptedPlayer("right", false),
            registry, _ => { });
        var player = weatherGame.Player1Index;
        var enemyView = TwoPlayer.Player2;
        var target = await weatherGame.CreateCard(CardId.GeraltOfRivia, player,
            new CardLocation { RowPosition = RowPosition.MyRow1, CardIndex = 0 });
        target.Status.Conceal = true;
        if (!weatherGame.GetCardsInfo(enemyView).EnemyPlace[0].Single().IsCardBack)
            throw new Exception("Concealed unit visible");
        target.Status.Conceal = false;
        int initialScore = weatherGame.GetPlayersPoint(player);
        await weatherGame.GameRowEffect[player][0].SetStatus<BitingFrostStatus>();
        await weatherGame.SendEvent(new AfterTurnStart(weatherGame.Player2Index));
        if (weatherGame.GetPlayersPoint(player) != initialScore)
            throw new Exception("Frost triggered on the opposite turn");
        await weatherGame.SendEvent(new AfterTurnStart(player));
        if (weatherGame.GetPlayersPoint(player) != initialScore - 2)
            throw new Exception("Frost damage mismatch");
        Console.WriteLine($"AUDIT: conceal and Frost passed, points {initialScore}->{weatherGame.GetPlayersPoint(player)}");
    }
}
