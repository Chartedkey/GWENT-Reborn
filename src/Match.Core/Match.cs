namespace Reborn.Match;

public sealed class Match
{
    public const string Rules = "local-fixture-v1";
    private const int RowCount = 3;
    private const int RowCapacity = 3;
    private const int StartingHand = 3;
    private const int DeckSize = 6;
    private static readonly Reply Accepted = new(true, null);

    private sealed class Row
    {
        public bool Lit;
        public List<Unit> Units { get; } = [];
        public int Score => Units.Sum(unit => unit.Power) + (Lit ? Units.Count : 0);
    }

    private sealed class Player(Card[] orderedDeck)
    {
        public Queue<Card> Deck { get; } = new(orderedDeck);
        public List<Card> Hand { get; } = [];
        public List<Card> Discard { get; } = [];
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

        public SideView View() => new(Rows.Select(row => new RowView(row.Lit, row.Units.ToArray(), row.Score)).ToArray(),
            Discard.ToArray(), Hand.Count, Deck.Count, Passed, LeaderAvailable, Wins);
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
            players[index] = new Player(shuffled);
            players[index].Draw(StartingHand);
        }
    }

    public static Match CreateFixture(uint seed) => new(seed,
        [Card.Lookout, Card.Porter, Card.Beacon, Card.Lookout, Card.Porter, Card.Beacon],
        [Card.Porter, Card.Beacon, Card.Lookout, Card.Porter, Card.Beacon, Card.Lookout]);

    private static Card[] ValidateDeck(IEnumerable<Card> cards)
    {
        var deck = cards.ToArray();
        if (deck.Length != DeckSize || deck.Any(card => card is not (Card.Lookout or Card.Porter or Card.Beacon)))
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
            outcome, own.Hand.ToArray(), own.View(), At(Other(seat)).View(), rounds.ToArray(), Legal(seat).ToArray());
    }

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
                bool fits = player.Hand[hand] == Card.Beacon ? !lane.Lit : lane.Units.Count < RowCapacity;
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
        switch (action.Move)
        {
            case Move.Pass:
                player.Passed = true;
                break;
            case Move.Play:
                Play(player, action.Hand!.Value, action.Row!.Value);
                break;
            case Move.Lead:
                var units = player.Rows[action.Row!.Value].Units;
                int index = action.Target!.Value;
                units[index] = units[index] with { Power = units[index].Power + 2 };
                player.LeaderAvailable = false;
                break;
        }

        commands.Add(new(seat, command));
        if (players.All(side => side.Passed))
            FinishRound();
        else if (!At(Other(seat)).Passed)
            turn = Other(seat);

        return Accepted;
    }

    private static void Play(Player player, int hand, int row)
    {
        var card = player.Hand[hand];
        player.Hand.RemoveAt(hand);
        var lane = player.Rows[row];
        if (card == Card.Beacon)
            lane.Lit = true;
        else
            lane.Units.Add(new(card, card == Card.Lookout ? 2 : 3));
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
                if (row.Lit)
                    player.Discard.Add(Card.Beacon);
                row.Lit = false;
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
