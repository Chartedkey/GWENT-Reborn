namespace RebornLan;

public static class Client
{
    public static bool Confirmed;
    public static bool Busy;
    public static int Invites;

    public static bool CanInvite() => Confirmed && !Busy;
    public static string InviteStatus() => Busy ? "Friend is busy" : "Play with Friend";
    public static void Invite()
    {
        if (CanInvite()) Invites++;
    }
}
