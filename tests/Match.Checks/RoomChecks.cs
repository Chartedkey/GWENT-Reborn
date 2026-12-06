using System.Net;
using System.Net.Security;
using System.Net.Sockets;
using System.Security.Authentication;
using System.Security.Cryptography;
using Reborn.Local;
using Reborn.Match;
using FixtureMatch = Reborn.Match.Match;

internal static class RoomChecks
{
    public static async Task PlayAndResumeAsync()
    {
        using var lifetime = new CancellationTokenSource(TimeSpan.FromSeconds(30));
        var token = lifetime.Token;
        using var room = new RoomServer(FixtureMatch.CreateFixture(0), IPAddress.Loopback, 0);
        var serve = room.ServeAsync(token);
        var hostInvite = room.Invitation(Seat.First);
        var guestInvite = room.Invitation(Seat.Second);
        string firstSecret = RoomClient.CreateResumeSecret();
        string secondSecret = RoomClient.CreateResumeSecret();
        try
        {
            using var first = await ConnectAsync(room, hostInvite, token);
            Require((await first.ExchangeAsync(new("join", hostInvite.Code, firstSecret), token)).Status == "joined", "Host failed to join");
            Require((await first.ExchangeAsync(new("view"), token)).Status == "waiting", "Host should wait for guest");

            using (var anonymous = await ConnectAsync(room, guestInvite, token))
                Require(await anonymous.ExchangeAsync(new("view"), token) is { Status: "rejected", View: null },
                    "Anonymous connection received a projection");

            using var second = await ConnectAsync(room, guestInvite, token);
            Require((await second.ExchangeAsync(new("join", guestInvite.Code, secondSecret), token)).Status == "joined", "Guest failed to join");
            using (var duplicate = await ConnectAsync(room, guestInvite, token))
                Require(await duplicate.ExchangeAsync(new("join", guestInvite.Code, RoomClient.CreateResumeSecret()), token)
                    is { Error: "invalid_credential", View: null }, "Invitation was reusable");
            using (var duplicate = await ConnectAsync(room, guestInvite, token))
                Require(await duplicate.ExchangeAsync(new("resume", secondSecret), token)
                    is { Error: "seat_active", View: null }, "A second connection took an active seat");

            var opening = await ViewAsync(first, token);
            var opponent = await ViewAsync(second, token);
            Require(opening.Protocol == 2 && opening.State.Seat == Seat.First && opponent.State.Seat == Seat.Second,
                "Unexpected room protocol or assigned seat");
            Require(opening.Hand.Length == 3 && opening.Hand.Select(card => card.InstanceId).Distinct().Count() == 3,
                "Hand instances should each have an ID");
            Require(!Wire.Write(opening).Contains(secondSecret, StringComparison.Ordinal) &&
                !Wire.Write(opening).Contains(guestInvite.Code, StringComparison.Ordinal) &&
                opponent.Hand.All(card => !Wire.Write(opening).Contains(card.InstanceId, StringComparison.Ordinal)),
                "Projection includes private room or opponent data");

            var play = opening.Actions.First(action => action.Choice is { Move: Move.Play, Hand: { } index } &&
                opening.Hand[index].DefinitionId != "fixture/beacon");
            var playing = opening.Hand[play.Choice.Hand!.Value];
            var repeated = await ViewAsync(first, token);
            Require(repeated.Actions.Contains(play), "Action IDs changed within the same revision");
            Require(await first.ExchangeAsync(new("act", Revision: 0, ActionId: "unknown"), token)
                is { Error: "illegal_action", View.State.Revision: 0 }, "Unknown action changed match");
            Require(await second.ExchangeAsync(new("act", Revision: 0, ActionId: play.Id), token)
                is { Error: "illegal_action", View.State.Revision: 0 }, "Opposing seat could act with another seat's ID");

            var played = await first.ExchangeAsync(new("act", Revision: opening.State.Revision, ActionId: play.Id), token);
            var own = played.View ?? throw new InvalidOperationException("Move returned no projection");
            Require(played.Status == "ok" && own.OwnUnits.SelectMany(row => row).Contains(playing) &&
                own.Hand.All(card => card != playing) && own.History.Single().Card == playing,
                "Playing a card did not preserve its ID across zones and the public log");
            Require(await first.ExchangeAsync(new("act", Revision: 0, ActionId: play.Id), token)
                is { Error: "stale_revision", View.State.Revision: 1 }, "Old action could run again");

            second.Dispose();
            var paused = await WaitForPauseAsync(first, token);
            Require(paused.View is { Actions.Length: 0, State.Revision: 1 }, "Room advanced or exposed actions while paused");
            using (var stranger = await ConnectAsync(room, guestInvite, token))
                Require(await stranger.ExchangeAsync(new("resume", RoomClient.CreateResumeSecret()), token)
                    is { Error: "invalid_credential", View: null }, "Wrong credential recovered the seat");

            using var reconnected = await ConnectAsync(room, guestInvite, token);
            Require((await reconnected.ExchangeAsync(new("resume", secondSecret), token)).Status == "joined", "Reconnection rejected");
            var restored = await ViewAsync(reconnected, token);
            Require(restored.State is { Seat: Seat.Second, Revision: 1 } &&
                restored.Hand.SequenceEqual(opponent.Hand) && restored.History.SequenceEqual(own.History) &&
                restored.OpponentUnits.SelectMany(row => row).Contains(playing), "Reconnection restored the wrong seat or state");

            for (var turn = 0; turn < 8; turn++)
            {
                var state = await ViewAsync(first, token);
                if (state.State.Outcome != Outcome.InProgress)
                    break;
                var active = state.State.Turn == Seat.First ? first : reconnected;
                var snapshot = await ViewAsync(active, token);
                var pass = snapshot.Actions.Single(action => action.Choice.Move == Move.Pass);
                Require((await active.ExchangeAsync(new("act", Revision: snapshot.State.Revision, ActionId: pass.Id), token)).Status == "ok",
                    "Restored match could not advance");
            }

            var final = await ViewAsync(first, token);
            var journal = await room.Completed.WaitAsync(token);
            Require(final.State.Outcome != Outcome.InProgress &&
                final.OwnDiscard.Contains(playing) &&
                Wire.Write(final.State) == Wire.Write(FixtureMatch.Replay(journal).Observe(Seat.First)),
                "The resumed match, stable discard ID or replay diverged");
        }
        finally
        {
            await lifetime.CancelAsync();
            await serve;
        }
    }

    public static async Task TransportAsync()
    {
        using var lifetime = new CancellationTokenSource(TimeSpan.FromSeconds(30));
        var token = lifetime.Token;
        using var room = new RoomServer(FixtureMatch.CreateFixture(1), IPAddress.Loopback, 0);
        var serve = room.ServeAsync(token);
        var invite = room.Invitation(Seat.First);
        try
        {
            var wrongFingerprint = new string('0', 64);
            try
            {
                using var badPin = await RoomClient.ConnectAsync(room.Endpoint.Address, room.Endpoint.Port, wrongFingerprint, token);
                throw new InvalidOperationException("Connection accepted an incorrect certificate fingerprint");
            }
            catch (AuthenticationException)
            {
            }

            using var socket = new TcpClient();
            await socket.ConnectAsync(room.Endpoint, token);
            using var tls = new SslStream(socket.GetStream(), false, (_, cert, _, _) =>
                cert?.GetCertHashString(HashAlgorithmName.SHA256) == invite.Fingerprint);
            await tls.AuthenticateAsClientAsync(new SslClientAuthenticationOptions { TargetHost = "reborn-room" }, token);
            using var reader = new StreamReader(tls);
            await tls.WriteAsync(new byte[16 * 1024 + 1], token);
            var error = Wire.Read<RoomResponse>(await reader.ReadLineAsync(token) ?? throw new EndOfStreamException());
            Require(error is { Error: "frame_too_large", View: null }, "Frame limit was not enforced");
            Require(await reader.ReadLineAsync(token) is null, "Oversized frame did not close the connection");
            using var first = await ConnectAsync(room, invite, token);
            Require((await first.ExchangeAsync(new("join", invite.Code, RoomClient.CreateResumeSecret()), token)).Status == "joined",
                "Rejected connection consumed the valid invitation");
        }
        finally
        {
            await lifetime.CancelAsync();
            await serve;
        }
    }

    private static Task<RoomClient> ConnectAsync(RoomServer room, RoomInvitation invitation, CancellationToken token) =>
        RoomClient.ConnectAsync(room.Endpoint.Address, room.Endpoint.Port, invitation.Fingerprint, token);

    private static async Task<RoomView> ViewAsync(RoomClient client, CancellationToken token)
    {
        var response = await client.ExchangeAsync(new("view"), token);
        return response is { Status: "ok", View: { } view } ? view : throw new InvalidOperationException("Room view was unavailable");
    }

    private static async Task<RoomResponse> WaitForPauseAsync(RoomClient client, CancellationToken token)
    {
        while (true)
        {
            var response = await client.ExchangeAsync(new("view"), token);
            if (response.Status == "paused")
                return response;
            await Task.Delay(20, token);
        }
    }

    private static void Require(bool condition, string message)
    {
        if (!condition)
            throw new InvalidOperationException(message);
    }
}
