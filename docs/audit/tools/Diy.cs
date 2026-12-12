using System;
using System.Threading.Tasks;
using System.Linq;
using Cynthia.Card;
using Cynthia.Card.AI;
using Cynthia.Card.Server;

class Program
{
    static async Task Main(string[] args)
    {
        if (args.Contains("registry"))
        {
            var registry = new GwentCardDataService();
            foreach (var entry in GwentMap.CardMap.OrderBy(pair => pair.Key))
            {
                var card = entry.Value;
                Console.WriteLine(string.Join("\t", entry.Key, card.CardId, card.CardArtsId, card.CardType, card.Faction,
                    card.Group, card.Strength, card.CardUseInfo, card.IsDerive, string.Join("|", card.Categories ?? Array.Empty<Categorie>()),
                    registry.GetType(entry.Key).Name));
            }
            return;
        }

        var privacy = new GwentServerGame(new GeraltNovaAI(), new ReaverHunterAI());
        await privacy.LogicDrawCard(privacy.Player1Index, 1);
        await privacy.LogicDrawCard(privacy.Player2Index, 1);
        foreach (var viewer in new[] { TwoPlayer.Player1, TwoPlayer.Player2 })
            if (!privacy.GetCardsInfo(viewer).EnemyHandCard.Single().IsCardBack)
                throw new Exception("Hidden enemy card visible in player projection");
        var spectator = privacy.GetCardsInfoForSpectator();
        if (spectator.MyHandCard.Single().IsCardBack || spectator.EnemyHandCard.Single().IsCardBack)
            throw new Exception("Spectator projection did not expose both hands as expected");
        Console.WriteLine("AUDIT: player projections hid both hands; spectator projection exposed both hands");

        var blue = new GeraltNovaAI();
        var red = new ReaverHunterAI();
        foreach (var bot in new AIPlayer[] { blue, red })
            Console.WriteLine($"DECK: {bot.GetType().Name} {bot.Deck.Leader} {string.Join(",", bot.Deck.Deck.Distinct().OrderBy(id => id))}");
        var result = await new GwentServerGame(blue, red).Play();
        Console.WriteLine($"AUDIT: blue={result.BlueWinCount} [{string.Join(",", result.BlueScore)}]; red={result.RedWinCount} [{string.Join(",", result.RedScore)}]; rounds={result.ValidCount}");
        if (result.BlueWinCount < 2 && result.RedWinCount < 2) throw new Exception("No completed match");
    }
}
