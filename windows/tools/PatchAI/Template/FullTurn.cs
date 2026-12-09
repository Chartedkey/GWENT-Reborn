using System.Diagnostics;
using GwentAI.Search;
using GwentGameplay;

namespace GwentAI.Practice;

internal partial class WorkerSearch
{
    internal const string RebornTurnVariable = "GWENT_REBORN_FULL_TURN";
    internal const string RebornPaceVariable = "GWENT_REBORN_PRACTICE_PACE";
    private static string? s_RebornTurnGame;
    private static Stopwatch? s_RebornTurnClock;
    private static EPlayerId s_RebornTurnSeat;
    private static int s_RebornTurnRound, s_RebornTurnIndex;

    internal static void RebornBeginTurn(GameController game, Player seat, ARequestAction request)
    {
        if (Environment.GetEnvironmentVariable(RebornTurnVariable) != "shared" ||
            request is not RequestPlayCardAction play || play.CardIdToPlay != 0 ||
            game.PlayerManager.CurrentPlayerId != seat.Id)
            return;

        var gameId = LiveGame.Current?.Id;
        var round = game.RoundManager.CurrentRound;
        if (gameId == null || round == null)
            return;

        System.Threading.Monitor.Enter(s_Searching);
        try
        {
            if (s_RebornTurnGame == gameId && s_RebornTurnSeat == seat.Id &&
                s_RebornTurnRound == game.RoundManager.CurrentRoundIndex && s_RebornTurnIndex == round.TurnIndex)
                return; // A retry shares the same turn.
            s_RebornTurnGame = gameId;
            s_RebornTurnSeat = seat.Id;
            s_RebornTurnRound = game.RoundManager.CurrentRoundIndex;
            s_RebornTurnIndex = round.TurnIndex;
            s_RebornTurnClock = Stopwatch.StartNew();
        }
        finally { System.Threading.Monitor.Exit(s_Searching); }
    }

    private SearchSettings? RebornTurnPlan(GameController game, EPlayerId seat, ARequestAction request,
        List<GameAction> prefix, int iterations)
    {
        if (Environment.GetEnvironmentVariable(RebornTurnVariable) != "shared" ||
            request is RequestMulliganAction || m_Settings.TimeBudgetMs <= 0 ||
            m_Settings.WorkBudgetMs != 0 || iterations != 0 || Abort != null ||
            request is RequestPlayCardAction play && play.CardIdToPlay == 0 && prefix.Count == 0)
            return null;

        var round = game.RoundManager.CurrentRound;
        System.Threading.Monitor.Enter(s_Searching);
        try
        {
            if (round == null || s_RebornTurnClock == null || s_RebornTurnGame != LiveGame.Current?.Id ||
                s_RebornTurnSeat != seat || game.PlayerManager.CurrentPlayerId != seat ||
                s_RebornTurnRound != game.RoundManager.CurrentRoundIndex || s_RebornTurnIndex != round.TurnIndex)
                return null;

            var plan = m_Settings.Clone();
            plan.TimeBudgetMs = RebornSecondaryBudget(plan.TimeBudgetMs, plan.Extend,
                s_RebornTurnClock.ElapsedMilliseconds, request is RequestPlayCardAction);
            // The allowance already includes the extension. Never multiply it again.
            plan.Extend = 1;
            return plan;
        }
        finally { System.Threading.Monitor.Exit(s_Searching); }
    }

    internal static int RebornSecondaryBudget(int baseMs, double extend, long elapsedMs, bool placement)
    {
        // Preserve the main search's normal extension and leave some room for
        // follow-ups. Meaningful target/choice searches may use all spare time.
        int ceiling = (int)(baseMs * Math.Max(1, extend));
        int turn = ceiling + Math.Min(baseMs / 4, 1000);
        int remaining = elapsedMs >= turn ? 0 : turn - (int)elapsedMs;
        int maximum = placement ? Math.Max(100, baseMs / 3) : ceiling;
        int minimum = placement ? Math.Max(75, baseMs / 10) : Math.Max(150, baseMs / 4);
        // Keep calculating legal mandatory answers after the soft budget expires.
        return Math.Min(ceiling, Math.Max(Math.Min(remaining, maximum), minimum));
    }

    internal static TimeSpan RebornPace(TimeSpan stock, ARequestAction request, IPracticeSeat answerer)
    {
        if (Environment.GetEnvironmentVariable(RebornPaceVariable) != "fast" ||
            request is RequestMulliganAction || answerer is not FairSeat)
            return stock;

        double maximumSeconds = request is RequestPlayCardAction play && play.CardIdToPlay == 0 ? 0.4 : 0.15;
        return TimeSpan.FromSeconds(Math.Min(stock.TotalSeconds, maximumSeconds));
    }
}
