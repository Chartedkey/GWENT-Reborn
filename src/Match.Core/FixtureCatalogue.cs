namespace Reborn.Match;

internal enum FixtureEntry { Unit, RowMarker }

internal enum DeployTrigger { None, SurveyRows, ChargeNeighbor }
internal enum CardGroup { Shared, Expedition, Foundry }

internal sealed record FixtureDefinition(string Id, FixtureEntry Entry, int Power = 0, int ScorePerUnit = 0,
    CardGroup Group = CardGroup.Shared, DeployTrigger OnDeploy = DeployTrigger.None);

internal static class FixtureCatalogue
{
    private static readonly IReadOnlyDictionary<Card, FixtureDefinition> Definitions =
        new Dictionary<Card, FixtureDefinition>
        {
            [Card.Lookout] = new("fixture/lookout", FixtureEntry.Unit, Power: 2),
            [Card.Porter] = new("fixture/porter", FixtureEntry.Unit, Power: 3),
            [Card.Beacon] = new("fixture/beacon", FixtureEntry.RowMarker, ScorePerUnit: 1),
            [Card.Surveyor] = new("original/surveyor", FixtureEntry.Unit, Power: 2,
                Group: CardGroup.Expedition, OnDeploy: DeployTrigger.SurveyRows),
            [Card.Relay] = new("original/relay", FixtureEntry.Unit, Power: 2,
                Group: CardGroup.Foundry, OnDeploy: DeployTrigger.ChargeNeighbor)
        };

    public static bool Allows(Card card, CardGroup group) =>
        Definitions.TryGetValue(card, out var definition) && (definition.Group == CardGroup.Shared || definition.Group == group);

    public static FixtureDefinition Get(Card card) => Definitions[card];
}
