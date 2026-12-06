using Reborn.Local;
using Reborn.Match;
using ScenarioMatch = Reborn.Match.Match;

internal static class OriginalChecks
{
    public static void Run()
    {
        var match = Enumerable.Range(0, 2048).Select(seed => ScenarioMatch.CreateOriginal((uint)seed))
            .First(candidate =>
            {
                var expedition = candidate.Observe(Seat.First);
                var foundry = candidate.Observe(Seat.Second);
                return expedition.Turn == Seat.First && expedition.Hand.Contains(Card.Surveyor) &&
                    expedition.Hand.Count(IsPlainUnit) >= 2 &&
                    foundry.Hand.Count(card => card == Card.Relay) == 2 && foundry.Hand.Any(IsPlainUnit);
            });

        var opening = match.Observe(Seat.First);
        Require(opening.Rules == ScenarioMatch.OriginalRules && opening.Hand.Length == 4 && opening.Own.DeckCount == 4,
            "Original rules or starting draw");
        Play(match, Seat.First, 1, IsPlainUnit);
        Play(match, Seat.Second, 1, card => card == Card.Relay);
        Require(match.Observe(Seat.Second).Own.Rows[1].Units.Single().Power == 2, "Empty neighboring lane");
        Play(match, Seat.First, 2, IsPlainUnit);
        Play(match, Seat.Second, 0, IsPlainUnit);
        var target = match.Observe(Seat.Second).Own.Rows[0].Units.Single();
        Play(match, Seat.First, 0, card => card == Card.Surveyor);
        Require(match.Observe(Seat.First).Own.Rows[0].Units.Single().Power == 4, "Surveyor counts other occupied rows");
        Play(match, Seat.Second, 2, card => card == Card.Relay);
        Require(match.Observe(Seat.Second).Own.Rows[0].Units.Single().Power == target.Power + 2,
            "Relay wraps to the first lane and boosts its first unit");

        PassCurrent(match);
        PassCurrent(match);
        var secondRound = match.Observe(Seat.First);
        Require(secondRound.Round == 2 && secondRound.Own.DeckCount == 2 && secondRound.Hand.Length == 3 &&
            secondRound.Own.Rows.All(row => row.Units.Length == 0) && secondRound.Own.Discard.Contains(Card.Surveyor),
            "Original second-round draw and cleanup");
        PassCurrent(match);
        PassCurrent(match);
        var thirdRound = match.Observe(Seat.First);
        Require(thirdRound.Round == 3 && thirdRound.Own.DeckCount == 1 && thirdRound.Hand.Length == 4,
            "Original third-round draw");
        PassCurrent(match);
        PassCurrent(match);

        var journal = Wire.Read<MatchJournal>(Wire.Write(match.GetJournal()));
        var replay = ScenarioMatch.Replay(journal);
        Require(match.Observe(Seat.First).Outcome != Outcome.InProgress &&
            Enum.GetValues<Seat>().All(seat => Wire.Write(match.Observe(seat)) == Wire.Write(replay.Observe(seat))),
            "Original replay reproduces both projections");

        var wrongFaction = journal.Decks.Select(deck => deck.ToArray()).ToArray();
        wrongFaction[0][0] = Card.Relay;
        Reject(journal with { Decks = wrongFaction });
        var tooMany = journal.Decks.Select(deck => deck.ToArray()).ToArray();
        Array.Fill(tooMany[0], Card.Lookout);
        Reject(journal with { Decks = tooMany });
        Reject(journal with { Rules = ScenarioMatch.Rules });
    }

    private static bool IsPlainUnit(Card card) => card is Card.Lookout or Card.Porter;

    private static void Play(ScenarioMatch match, Seat seat, int row, Func<Card, bool> pick)
    {
        var view = match.Observe(seat);
        var hand = Array.FindIndex(view.Hand, card => pick(card));
        Require(hand >= 0 && match.Apply(seat, new(view.Revision, new(Move.Play, Hand: hand, Row: row))).Accepted,
            "Expected a legal test play");
    }

    private static void PassCurrent(ScenarioMatch match)
    {
        var view = match.Observe(Seat.First);
        Require(match.Apply(view.Turn, new(view.Revision, new(Move.Pass))).Accepted, "Expected a legal pass");
    }

    private static void Reject(MatchJournal journal)
    {
        try
        {
            ScenarioMatch.Replay(journal);
        }
        catch (ArgumentException)
        {
            return;
        }
        throw new InvalidOperationException("Replay accepted an invalid deck or version");
    }

    private static void Require(bool condition, string message)
    {
        if (!condition)
            throw new InvalidOperationException(message);
    }
}
