using System.Buffers.Binary;
using System.Security.Cryptography;
using Reborn.Match;
using FixtureMatch = Reborn.Match.Match;

namespace Reborn.Local;

internal sealed class RoomProjection(FixtureMatch match)
{
    public const int Version = 2;
    private readonly byte[] key = RandomNumberGenerator.GetBytes(32);
    private readonly List<PublicMove> history = [];

    public RoomView Observe(Seat seat)
    {
        var state = match.Observe(seat);
        var visible = match.ObserveIdentities(seat);
        return new(Version, state, Cards(visible.Hand),
            visible.Own.Units.Select(Cards).ToArray(), visible.Opponent.Units.Select(Cards).ToArray(),
            Cards(visible.Own.Discard), Cards(visible.Opponent.Discard),
            visible.Own.RowMarkers.Select(CardOrNull).ToArray(), visible.Opponent.RowMarkers.Select(CardOrNull).ToArray(),
            Actions(state), history.ToArray());
    }

    public Reply Apply(Seat seat, int revision, string actionId)
    {
        var before = match.Observe(seat);
        if (revision != before.Revision)
            return new(false, "stale_revision");
        var action = Actions(before).SingleOrDefault(action => action.Id == actionId)?.Choice;
        if (action is null)
            return new(false, "illegal_action");

        var identities = match.ObserveIdentities(seat);
        var card = action.Hand is { } hand ? CardOf(identities.Hand[hand]) : null;
        var target = action.Row is { } row && action.Target is { } unit
            ? InstanceId(identities.Own.Units[row][unit]) : null;
        var reply = match.Apply(seat, new(revision, action));
        if (reply.Accepted)
        {
            var after = match.Observe(seat);
            var finished = after.Rounds.Length > before.Rounds.Length ? after.Rounds[^1] : null;
            history.Add(new(after.Revision, seat, action.Move, action.Row, card, target, finished));
        }
        return reply;
    }

    private RoomAction[] Actions(PlayerView state) => state.LegalActions.Select((choice, index) =>
        new RoomAction(Id(1, state.Revision, (int)state.Seat, index), choice)).ToArray();

    private VisibleCard[] Cards(CardInstance[] cards) => cards.Select(CardOf).ToArray();
    private VisibleCard? CardOrNull(CardInstance? card) => card is null ? null : CardOf(card);

    private VisibleCard CardOf(CardInstance card) =>
        new(FixtureMatch.DefinitionId(card.Definition), InstanceId(card));

    private string InstanceId(CardInstance card) => Id(2, 0, 0, card.Slot);

    private string Id(byte domain, int revision, int seat, int index)
    {
        Span<byte> data = stackalloc byte[13];
        data[0] = domain;
        BinaryPrimitives.WriteInt32LittleEndian(data[1..], revision);
        BinaryPrimitives.WriteInt32LittleEndian(data[5..], seat);
        BinaryPrimitives.WriteInt32LittleEndian(data[9..], index);
        return Convert.ToHexString(HMACSHA256.HashData(key, data).AsSpan(0, 16));
    }
}
