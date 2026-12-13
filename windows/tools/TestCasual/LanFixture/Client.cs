namespace RebornLan;

public static class Client
{
    public static bool Confirmed;
    public static bool Busy;
    public static int Invites;

    public static bool CanInvite() => Confirmed && !Busy;
    public static System.Action BeforeInvite;
    public static void Invite()
    {
        if (!CanInvite()) return;
        BeforeInvite?.Invoke();
        Invites++;
    }
}
