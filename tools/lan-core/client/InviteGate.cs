namespace RebornLan
{
    // Pure part of the client adapter, also linked by the native menu fixture.
    internal static class InviteGate
    {
        internal static string Reason(bool installed, bool localMenu, string peerState, bool room)
        {
            if (!installed) return "adapter_not_installed";
            if (!localMenu) return "local_presence_missing";
            if (room) return "room_active";
            if (peerState == "busy") return "peer_busy";
            return peerState == "menu" ? "ready" : "peer_offline";
        }
    }
}
