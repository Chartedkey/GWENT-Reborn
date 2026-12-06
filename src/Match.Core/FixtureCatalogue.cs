namespace Reborn.Match;

internal enum FixtureEntry { Unit, RowMarker }

internal sealed record FixtureDefinition(string Id, FixtureEntry Entry, int Power = 0, int ScorePerUnit = 0);

internal static class FixtureCatalogue
{
    private static readonly IReadOnlyDictionary<Card, FixtureDefinition> Definitions =
        new Dictionary<Card, FixtureDefinition>
        {
            [Card.Lookout] = new("fixture/lookout", FixtureEntry.Unit, Power: 2),
            [Card.Porter] = new("fixture/porter", FixtureEntry.Unit, Power: 3),
            [Card.Beacon] = new("fixture/beacon", FixtureEntry.RowMarker, ScorePerUnit: 1)
        };

    public static bool Contains(Card card) => Definitions.ContainsKey(card);

    public static FixtureDefinition Get(Card card) => Definitions[card];
}
