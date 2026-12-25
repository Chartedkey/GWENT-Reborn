// Compile-time signatures for the members used by the transplanted methods.
// The patcher resolves each one against the pinned assembly before writing.
// No types in this file are shipped or instantiated in the game.
#pragma warning disable CS0649
namespace GwentGameplay
{
    internal enum EPlayerId { P1 = 1 }
    internal class ARequestAction
    {
        public bool Expired => throw new NotSupportedException();
        public bool CanCancel => throw new NotSupportedException();
        public EPlayerId TargetPlayer => throw new NotSupportedException();
        public EPlayerId PlayerId => throw new NotSupportedException();
    }
    internal class RequestCardTargetsAction : ARequestAction
    {
        public List<ushort> SelectedTargets => throw new NotSupportedException();
    }
    internal class RequestManager
    {
        public List<ARequestAction> Requests => throw new NotSupportedException();
    }
    internal class RequestPlayCardAction : ARequestAction
    {
        public ushort CardIdToPlay { get; set; }
    }
    internal class RequestMulliganAction : ARequestAction
    {
        public int NumMulligans => throw new NotSupportedException();
    }

    internal class GameController
    {
        public RequestManager RequestManager => throw new NotSupportedException();
        public RoundManager RoundManager => throw new NotSupportedException();
        public PlayerManager PlayerManager => throw new NotSupportedException();
    }

    internal class RoundManager
    {
        public int CurrentRoundIndex => throw new NotSupportedException();
        public RoundInfo? CurrentRound => throw new NotSupportedException();
    }

    internal class RoundInfo
    {
        public int TurnIndex => throw new NotSupportedException();
    }

    internal class PlayerManager
    {
        public EPlayerId CurrentPlayerId => throw new NotSupportedException();
        public Player GetPlayer(EPlayerId id) => throw new NotSupportedException();
    }

    internal class Player
    {
        public void AskCancelRequest(ARequestAction request) => throw new NotSupportedException();
        public EPlayerId Id => throw new NotSupportedException();
    }
}

namespace GwentAI.Search
{
    internal class SearchSettings
    {
        public int WorkBudgetMs, TimeBudgetMs;
        public double MulliganScale, Extend;
        public bool EarlyStop, EarlyStopShadow, GroupPlays, NeighbourSlots;
        public SearchSettings Clone() => throw new NotSupportedException();
    }

    internal class SearchResult
    {
        public GameAction Action = null!;
        public string Source = null!;
        public List<RootStat> Root = null!;
    }

    internal class RootStat { public string Key = null!; }
    internal enum OptionKind { Keep = 7 }
    internal class GameAction { public OptionKind Kind; public string Key = null!; }
    internal class Ismcts
    {
        public SearchResult Search(GwentGameplay.GameController live, GwentGameplay.EPlayerId observer,
            GwentGameplay.ARequestAction request, List<GameAction> prefix, int seed, int iterations) => throw new NotSupportedException();
    }

    internal static class Actions
    {
        public static List<GameAction> Legal(GwentGameplay.ARequestAction request, GwentGameplay.Player player,
            ICollection<string> taken, bool groupPlays, GwentGameplay.EPlayerId observer, bool neighbourSlots)
            => throw new NotSupportedException();
    }
}

namespace GwentAI.Practice
{
    using GwentAI.Search;
    using GwentGameplay;

    internal interface IPracticeSeat;
    internal class FairSeat : IPracticeSeat;

    internal class LiveGame
    {
        public static LiveGame? Current => throw new NotSupportedException();
        public readonly string Id = null!;
    }

    internal partial class WorkerSearch
    {
        private static readonly object s_Searching = new();
        private readonly SearchSettings m_Settings = null!;
        private readonly Ismcts m_Local = null!;
        private readonly Action<string> m_Log = null!;
        public Func<bool>? Abort;

        private SearchResult? Remote(LiveGame game, GameController live, EPlayerId observer,
            ARequestAction request, List<GameAction> prefix, int seed, int iterations, out string reason,
            SearchSettings plan, ICollection<string>? rootKeys) => throw new NotSupportedException();
    }
}
