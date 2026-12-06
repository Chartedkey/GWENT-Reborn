using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using Reborn.Match;

namespace Reborn.Local;

public sealed record RoomRequest(string? Op, string? Proof = null, string? ResumeSecret = null,
    int? Revision = null, string? ActionId = null)
{
    public override string ToString() => $"RoomRequest({Op})";
}

public sealed record RoomResponse(string Status, RoomView? View = null, string? Error = null);

public sealed record VisibleCard(string DefinitionId, string InstanceId);
public sealed record RoomAction(string Id, ActionChoice Choice);
public sealed record PublicMove(int Revision, Seat Seat, Move Move, int? Row,
    VisibleCard? Card, string? TargetId, RoundResult? FinishedRound);
public sealed record RoomView(int Protocol, PlayerView State, VisibleCard[] Hand,
    VisibleCard[][] OwnUnits, VisibleCard[][] OpponentUnits,
    VisibleCard[] OwnDiscard, VisibleCard[] OpponentDiscard,
    VisibleCard?[] OwnRowMarkers, VisibleCard?[] OpponentRowMarkers,
    RoomAction[] Actions, PublicMove[] History);

public sealed record RoomInvitation(string Fingerprint, string Code)
{
    public string Export() => $"{Fingerprint}:{Code}";

    public override string ToString() => nameof(RoomInvitation);

    public static bool TryParse(string text, out RoomInvitation? invitation)
    {
        invitation = null;
        var fields = text.Trim().Split(':');
        if (fields.Length != 2 || !RoomProof.IsHex(fields[0], 32) || !RoomProof.IsHex(fields[1], 16))
            return false;
        invitation = new(fields[0], fields[1]);
        return true;
    }
}

public static class RoomAddress
{
    public static bool IsLocal(IPAddress address)
    {
        if (address.AddressFamily != AddressFamily.InterNetwork)
            return false;
        var bytes = address.GetAddressBytes();
        return IPAddress.IsLoopback(address) || bytes[0] == 10 ||
            bytes[0] == 172 && bytes[1] is >= 16 and <= 31 ||
            bytes[0] == 192 && bytes[1] == 168;
    }
}

internal static class RoomProof
{
    public static string Generate() => Convert.ToHexString(RandomNumberGenerator.GetBytes(16));

    public static bool IsHex(string? value, int bytes) =>
        value?.Length == bytes * 2 && value.All(Uri.IsHexDigit);

    public static byte[]? Digest(string? value) =>
        IsHex(value, 16) ? SHA256.HashData(Convert.FromHexString(value!)) : null;

    public static bool Matches(byte[]? expected, byte[]? candidate) =>
        expected is not null && candidate is not null && CryptographicOperations.FixedTimeEquals(expected, candidate);
}
