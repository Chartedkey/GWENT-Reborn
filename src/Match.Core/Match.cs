namespace Reborn.Match;

public sealed class Match
{
    public const string Rules = "local-fixture-v1";
    private const int RowCount = 3;
    private const int RowCapacity = 3;
    public const string OriginalRules = "original-expedition-v1";

    private sealed record Ruleset(string Id, int DeckSize, int OpeningHand, int SecondDraw, int ThirdDraw);
    private static readonly Ruleset Fixture = new(Rules, 6, 3, 1, 1);
    private static readonly Ruleset Original = new(OriginalRules, 8, 4, 2, 1);
    private static readonly Reply Accepted = new(true, null);

    private sealed record PlayedUnit(CardInstance Card, int Power);
    private abstract record Effect;
    private sealed record EnterRow(Player Player, int Lane, CardInstance Card) : Effect;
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

    private readonly Ruleset ruleset;
    private readonly uint seed;
    private readonly Card[][] decks;
    private readonly Player[] players;
    private readonly List<JournalEntry> commands = [];
    private readonly List<RoundResult> rounds = [];
    private Seat turn;
    private readonly Seat opener;
    private Outcome outcome;

    public Match(uint seed, IEnumerable<Card> firstDeck, IEnumerable<Card> secondDeck)
        : this(Fixture, seed, firstDeck, secondDeck) { }

    private Match(Ruleset ruleset, uint seed, IEnumerable<Card> firstDeck, IEnumerable<Card> secondDeck)
    {
        this.ruleset = ruleset;
        this.seed = seed;
        decks = [ValidateDeck(ruleset, Seat.First, firstDeck), ValidateDeck(ruleset, Seat.Second, secondDeck)];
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
            players[index] = new Player(shuffled.Select((card, slot) => new CardInstance(index * ruleset.DeckSize + slot, card)).ToArray());
            players[index].Draw(ruleset.OpeningHand);
        }
    }

    public static string DefinitionId(Card card) => FixtureCatalogue.Get(card).Id;

    public static Match CreateFixture(uint seed) => new(seed,
        [Card.Lookout, Card.Porter, Card.Beacon, Card.Lookout, Card.Porter, Card.Beacon],
        [Card.Porter, Card.Beacon, Card.Lookout, Card.Porter, Card.Beacon, Card.Lookout]);

    public static Match CreateOriginal(uint seed) => new(Original, seed,
        [Card.Surveyor, Card.Surveyor, Card.Lookout, Card.Lookout, Card.Porter, Card.Porter, Card.Beacon, Card.Beacon],
        [Card.Relay, Card.Relay, Card.Porter, Card.Porter, Card.Porter, Card.Lookout, Card.Beacon, Card.Beacon]);

    private static Card[] ValidateDeck(Ruleset ruleset, Seat seat, IEnumerable<Card> cards)
    {
        var deck = cards.ToArray();
        var group = ruleset == Fixture ? CardGroup.Shared : seat == Seat.First ? CardGroup.Expedition : CardGroup.Foundry;
        var issue = DeckValidator.Check(deck, ruleset.DeckSize, ruleset.DeckSize,
            card => FixtureCatalogue.Allows(card, group), ruleset == Original ? _ => 3 : null);
        if (issue is not null)
            throw new ArgumentException($"Invalid deck for {ruleset.Id} and {seat}: {issue.Kind}.", nameof(cards));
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
        return new(ruleset.Id, seat, turn, commands.Count, rounds.Count + (outcome == Outcome.InProgress ? 1 : 0),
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
                pending.Enqueue(new EnterRow(player, action.Row!.Value, player.Hand[hand]));
                player.Hand.RemoveAt(hand);
                break;
            case Move.Lead:
                pending.Enqueue(new ChangePower(player.Rows[action.Row!.Value], action.Target!.Value, Delta: 2));
                pending.Enqueue(new UseLeader(player));
                break;
        }
        while (pending.TryDequeue(out var effect))
            Resolve(effect, pending);

        commands.Add(new(seat, command));
        if (players.All(side => side.Passed))
            FinishRound();
        else if (!At(Other(seat)).Passed)
            turn = Other(seat);

        return Accepted;
    }

    private static void Resolve(Effect effect, Queue<Effect> pending)
    {
        switch (effect)
        {
            case EnterRow enter:
                var definition = FixtureCatalogue.Get(enter.Card.Definition);
                var rows = enter.Player.Rows;
                var row = rows[enter.Lane];
                if (definition.Entry == FixtureEntry.RowMarker)
                {
                    row.Beacon = enter.Card;
                    break;
                }
                row.Units.Add(new(enter.Card, definition.Power));
                switch (definition.OnDeploy)
                {
                    case DeployTrigger.SurveyRows:
                        var occupied = rows.Where(other => other != row).Count(other => other.Units.Count > 0);
                        if (occupied > 0)
                            pending.Enqueue(new ChangePower(row, row.Units.Count - 1, occupied));
                        break;
                    case DeployTrigger.ChargeNeighbor:
                        // Clockwise order wraps from the last lane to the first.
                        var next = rows[(enter.Lane + 1) % rows.Length];
                        if (next.Units.Count > 0)
                            pending.Enqueue(new ChangePower(next, 0, Delta: 2));
                        break;
                }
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
            player.Draw(rounds.Count == 1 ? ruleset.SecondDraw : ruleset.ThirdDraw);
        }
        turn = rounds.Count % 2 == 0 ? opener : Other(opener);
    }

    // Server-side only. It contains both deck lists and the shuffle seed.
    public MatchJournal GetJournal() => new(ruleset.Id, seed, decks.Select(deck => deck.ToArray()).ToArray(), commands.ToArray());

    public static Match Replay(MatchJournal journal)
    {
        var ruleset = journal.Rules switch
        {
            Rules => Fixture,
            OriginalRules => Original,
            _ => throw new ArgumentException("Unsupported journal rules.", nameof(journal))
        };
        if (journal.Decks.Length != 2)
            throw new ArgumentException("Expected two decks.", nameof(journal));
        var match = new Match(ruleset, journal.Seed, journal.Decks[0], journal.Decks[1]);
        foreach (var entry in journal.Commands)
            if (!Enum.IsDefined(entry.Seat) || !match.Apply(entry.Seat, entry.Command).Accepted)
                throw new ArgumentException($"Replay rejected command at revision {match.commands.Count}.", nameof(journal));
        return match;
    }
}
