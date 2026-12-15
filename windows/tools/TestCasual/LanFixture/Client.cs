namespace RebornLan;

public static class Client
{
    public static bool Installed;
    public static bool Confirmed;
    public static bool Room;
    public static string Peer = "offline";
    public static int Invites;
    public static string InviteStatus() => InviteGate.Reason(Installed, Confirmed, Peer, Room);
    public static bool CanInvite() => InviteStatus() == "ready";
    public static System.Action BeforeInvite;
    public static bool Invite()
    {
        if (!CanInvite()) return false;
        BeforeInvite?.Invoke();
        Invites++;
        return true;
    }
}
