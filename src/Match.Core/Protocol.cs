namespace Reborn.Match;

public enum Seat { First, Second }
public enum Move { Invalid, Play, Lead, Pass }
public enum Outcome { InProgress, FirstWins, SecondWins, Draw }
public enum Card { Invalid, Lookout, Porter, Beacon, Surveyor, Relay }

public sealed record ActionChoice(Move Move, int? Hand = null, int? Row = null, int? Target = null);
public sealed record Command(int? Revision, ActionChoice? Action);
public sealed record Reply(bool Accepted, string? Error);
public sealed record JournalEntry(Seat Seat, Command Command);
public sealed record MatchJournal(string Rules, uint Seed, Card[][] Decks, JournalEntry[] Commands);
public sealed record Unit(Card Card, int Power);
public sealed record RowView(bool Lit, Unit[] Units, int Score);
public sealed record SideView(RowView[] Rows, Card[] Discard, int HandCount, int DeckCount,
    bool Passed, bool LeaderAvailable, int Wins);
public sealed record RoundResult(int FirstScore, int SecondScore);
public sealed record PlayerView(string Rules, Seat Seat, Seat Turn, int Revision, int Round,
    Outcome Outcome, Card[] Hand, SideView Own, SideView Opponent, RoundResult[] Rounds,
    ActionChoice[] LegalActions);

public sealed record CardInstance(int Slot, Card Definition);
public sealed record VisibleSide(CardInstance[][] Units, CardInstance[] Discard, CardInstance?[] RowMarkers);
public sealed record VisibleIdentities(CardInstance[] Hand, VisibleSide Own, VisibleSide Opponent);

internal struct MatchRandom(uint seed)
{
    private uint state = seed;

    // Fixed LCG, with high bits used for bounded choices.
    public int Next(int limit)
    {
        ArgumentOutOfRangeException.ThrowIfNegativeOrZero(limit);
        state = unchecked(state * 1664525u + 1013904223u);
        return (int)(((ulong)state * (uint)limit) >> 32);
    }
}

public static class FixtureBot
{
    public static ActionChoice? Choose(PlayerView view, uint seed)
    {
        var active = view.LegalActions.Where(choice => choice.Move != Move.Pass).ToArray();
        if (active.Length == 0)
            return view.LegalActions.SingleOrDefault();

        var random = new MatchRandom(unchecked(seed + (uint)view.Revision));
        return active[random.Next(active.Length)];
    }
}
