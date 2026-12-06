namespace Reborn.Match;

public sealed class Match
{
    public const string Rules = "local-fixture-v1";
    private const int RowCount = 3;
    private const int RowCapacity = 3;
    private const int StartingHand = 3;
    private const int DeckSize = 6;
    private static readonly Reply Accepted = new(true, null);

    private sealed record PlayedUnit(CardInstance Card, int Power);
    private abstract record Effect;
    private sealed record EnterRow(Row Row, CardInstance Card) : Effect;
    private sealed record ChangePower(Row Row, int Target, int Delta) : Effect;
    private sealed record UseLeader(Player Player) : Effect;

    private sealed class Row
    {
        public CardInstance? Beacon;
        public List<PlayedUnit> Units { get; } = [];
        public bool Lit => Beacon is not null;
        public int Score => Units.Sum(unit => unit.Power) +
            (Beacon is { } marker ? FixtureCatalogue.Get(marker.Definition).ScorePerUnit * Units.Count : 0);

        public RowView View() => new(Lit, Units.Select(unit => new Unit(unit.Card.Definition, unit.Power)).ToArray(), Score);
    }

    private sealed class Player(CardInstance[] orderedDeck)
    {
        public Queue<CardInstance> Deck { get; } = new(orderedDeck);
        public List<CardInstance> Hand { get; } = [];
        public List<CardInstance> Discard { get; } = [];
        public Row[] Rows { get; } = [new(), new(), new()];
        public bool Passed;
        public bool LeaderAvailable = true;
        public int Wins;
        public int Score => Rows.Sum(row => row.Score);

        public void Draw(int count)
        {
            while (count-- > 0 && Deck.TryDequeue(out var card))
                Hand.Add(card);
        }

        public SideView View() => new(Rows.Select(row => row.View()).ToArray(),
            Discard.Select(card => card.Definition).ToArray(), Hand.Count, Deck.Count, Passed, LeaderAvailable, Wins);

        public VisibleSide Identities() => new(
            Rows.Select(row => row.Units.Select(unit => unit.Card).ToArray()).ToArray(),
            Discard.ToArray(), Rows.Select(row => row.Beacon).ToArray());
    }

    private readonly uint seed;
    private readonly Card[][] decks;
    private readonly Player[] players;
    private readonly List<JournalEntry> commands = [];
    private readonly List<RoundResult> rounds = [];
    private Seat turn;
    private readonly Seat opener;
    private Outcome outcome;

    public Match(uint seed, IEnumerable<Card> firstDeck, IEnumerable<Card> secondDeck)
    {
        this.seed = seed;
        decks = [ValidateDeck(firstDeck), ValidateDeck(secondDeck)];
        var random = new MatchRandom(seed);
        opener = (Seat)random.Next(2);
        turn = opener;
        players = new Player[decks.Length];
        for (var index = 0; index < players.Length; index++)
        {
            var shuffled = (Card[])decks[index].Clone();
            for (var card = shuffled.Length - 1; card > 0; card--)
            {
                var other = random.Next(card + 1);
                (shuffled[card], shuffled[other]) = (shuffled[other], shuffled[card]);
            }
            players[index] = new Player(shuffled.Select((card, slot) => new CardInstance(index * DeckSize + slot, card)).ToArray());
            players[index].Draw(StartingHand);
        }
    }

    public static string DefinitionId(Card card) => FixtureCatalogue.Get(card).Id;

    public static Match CreateFixture(uint seed) => new(seed,
        [Card.Lookout, Card.Porter, Card.Beacon, Card.Lookout, Card.Porter, Card.Beacon],
        [Card.Porter, Card.Beacon, Card.Lookout, Card.Porter, Card.Beacon, Card.Lookout]);

    private static Card[] ValidateDeck(IEnumerable<Card> cards)
    {
        var deck = cards.ToArray();
        if (deck.Length != DeckSize || deck.Any(card => !FixtureCatalogue.Contains(card)))
            throw new ArgumentException("Expected six fixture cards.", nameof(cards));
        return deck;
    }

    private static Seat Other(Seat seat) => seat == Seat.First ? Seat.Second : Seat.First;
    private Player At(Seat seat) => seat switch
    {
        Seat.First => players[0],
        Seat.Second => players[1],
        _ => throw new ArgumentOutOfRangeException(nameof(seat))
    };

    public PlayerView Observe(Seat seat)
    {
        var own = At(seat);
        return new(Rules, seat, turn, commands.Count, rounds.Count + (outcome == Outcome.InProgress ? 1 : 0),
            outcome, own.Hand.Select(card => card.Definition).ToArray(), own.View(), At(Other(seat)).View(),
            rounds.ToArray(), Legal(seat).ToArray());
    }

    public VisibleIdentities ObserveIdentities(Seat seat) =>
        new(At(seat).Hand.ToArray(), At(seat).Identities(), At(Other(seat)).Identities());

    private IEnumerable<ActionChoice> Legal(Seat seat)
    {
        if (outcome != Outcome.InProgress || seat != turn)
            yield break;

        var player = At(seat);
        if (player.Passed)
            yield break;

        yield return new(Move.Pass);
        for (var row = 0; row < RowCount; row++)
        {
            var lane = player.Rows[row];
            for (var hand = 0; hand < player.Hand.Count; hand++)
            {
                var definition = FixtureCatalogue.Get(player.Hand[hand].Definition);
                bool fits = definition.Entry == FixtureEntry.RowMarker ? !lane.Lit : lane.Units.Count < RowCapacity;
                if (fits)
                    yield return new(Move.Play, Hand: hand, Row: row);
            }

            if (player.LeaderAvailable)
                for (var unit = 0; unit < lane.Units.Count; unit++)
                    yield return new(Move.Lead, Row: row, Target: unit);
        }
    }

    public Reply Apply(Seat seat, Command command)
    {
        if (command.Revision != commands.Count)
            return new(false, "stale_revision");
        var action = command.Action;
        if (action is null || !Legal(seat).Contains(action))
            return new(false, "illegal_action");

        var player = At(seat);
        var pending = new Queue<Effect>();
        switch (action.Move)
        {
            case Move.Pass:
                player.Passed = true;
                break;
            case Move.Play:
                var hand = action.Hand!.Value;
                pending.Enqueue(new EnterRow(player.Rows[action.Row!.Value], player.Hand[hand]));
                player.Hand.RemoveAt(hand);
                break;
            case Move.Lead:
                pending.Enqueue(new ChangePower(player.Rows[action.Row!.Value], action.Target!.Value, Delta: 2));
                pending.Enqueue(new UseLeader(player));
                break;
        }
        while (pending.TryDequeue(out var effect))
            Resolve(effect);

        commands.Add(new(seat, command));
        if (players.All(side => side.Passed))
            FinishRound();
        else if (!At(Other(seat)).Passed)
            turn = Other(seat);

        return Accepted;
    }

    private static void Resolve(Effect effect)
    {
        switch (effect)
        {
            case EnterRow enter:
                var definition = FixtureCatalogue.Get(enter.Card.Definition);
                if (definition.Entry == FixtureEntry.RowMarker)
                    enter.Row.Beacon = enter.Card;
                else
                    enter.Row.Units.Add(new(enter.Card, definition.Power));
                break;
            case ChangePower change:
                var unit = change.Row.Units[change.Target];
                change.Row.Units[change.Target] = unit with { Power = unit.Power + change.Delta };
                break;
            case UseLeader use:
                use.Player.LeaderAvailable = false;
                break;
        }
    }

    private void FinishRound()
    {
        var score = new RoundResult(players[0].Score, players[1].Score);
        rounds.Add(score);
        if (score.FirstScore > score.SecondScore)
            players[0].Wins++;
        else if (score.SecondScore > score.FirstScore)
            players[1].Wins++;

        foreach (var player in players)
        {
            foreach (var row in player.Rows)
            {
                player.Discard.AddRange(row.Units.Select(unit => unit.Card));
                row.Units.Clear();
                if (row.Beacon is { } beacon)
                    player.Discard.Add(beacon);
                row.Beacon = null;
            }
        }

        if (players.Any(player => player.Wins == 2) || rounds.Count == 3)
        {
            outcome = players[0].Wins.CompareTo(players[1].Wins) switch
            {
                1 => Outcome.FirstWins,
                -1 => Outcome.SecondWins,
                _ => Outcome.Draw
            };
            return;
        }

        foreach (var player in players)
        {
            player.Passed = false;
            player.Draw(1);
        }
        turn = rounds.Count % 2 == 0 ? opener : Other(opener);
    }

    // Server-side only. It contains both deck lists and the shuffle seed.
    public MatchJournal GetJournal() => new(Rules, seed, decks.Select(deck => deck.ToArray()).ToArray(), commands.ToArray());

    public static Match Replay(MatchJournal journal)
    {
        if (journal.Rules != Rules || journal.Decks.Length != 2)
            throw new ArgumentException("Unsupported journal.", nameof(journal));
        var match = new Match(journal.Seed, journal.Decks[0], journal.Decks[1]);
        foreach (var entry in journal.Commands)
            if (!Enum.IsDefined(entry.Seat) || !match.Apply(entry.Seat, entry.Command).Accepted)
                throw new ArgumentException($"Replay rejected command at revision {match.commands.Count}.", nameof(journal));
        return match;
    }
}
