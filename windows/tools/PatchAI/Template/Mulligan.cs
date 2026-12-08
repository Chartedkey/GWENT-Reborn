using System.Diagnostics;
using GwentAI.Search;
using GwentGameplay;

namespace GwentAI.Practice;

// The patcher transfers only Reborn-prefixed members into the pinned coordinator.
// This source is never loaded by the game as a separate assembly.
internal partial class WorkerSearch
{
    internal const string RebornMulliganVariable = "GWENT_REBORN_MULLIGAN";
    private LiveGame? m_RebornGame;
    private int m_RebornRound;
    private long m_RebornP1Spent;
    private long m_RebornP2Spent;

    private SearchResult? RebornMulligan(GameController live, EPlayerId observer, ARequestAction request,
        List<GameAction> prefix, int seed, int iterations)
    {
        if (request is not RequestMulliganAction mulligan || mulligan.NumMulligans <= 0 ||
            m_Settings.WorkBudgetMs != 0 || Abort != null)
            return null;

        var mode = Environment.GetEnvironmentVariable(RebornMulliganVariable);
        if (mode != "phase" && mode != "phase-stop" && mode != "stock-shadow")
            return null;
        var game = LiveGame.Current;
        if (game == null)
            return null;

        System.Threading.Monitor.Enter(s_Searching);
        try
        {
            var round = live.RoundManager.CurrentRoundIndex;
            if (m_RebornGame != game || m_RebornRound != round)
            {
                m_RebornGame = game;
                m_RebornRound = round;
                m_RebornP1Spent = 0;
                m_RebornP2Spent = 0;
            }

            var plan = m_Settings.Clone();
            plan.EarlyStop = mode == "phase-stop";
            plan.EarlyStopShadow = !plan.EarlyStop;
            var spent = observer == EPlayerId.P1 ? m_RebornP1Spent : m_RebornP2Spent;
            if (mode != "stock-shadow" && !RebornAllocate(plan, spent, mulligan.NumMulligans))
                return RebornKeep(live, observer, request, "mulligan: budget exhausted");

            var clock = Stopwatch.StartNew();
            try
            {
                var answer = Remote(game, live, observer, request, prefix, seed, iterations, out var reason, plan, null);
                if (answer != null)
                    return answer;
                m_Log("Experimental Mulligan search unavailable: " + reason);
                if (mode == "stock-shadow")
                {
                    var fallback = m_Local.Search(live, observer, request, prefix, seed, iterations);
                    fallback.Source = "local: " + reason;
                    return fallback;
                }
                return RebornKeep(live, observer, request, "mulligan: workers unavailable");
            }
            finally
            {
                if (observer == EPlayerId.P1)
                    m_RebornP1Spent += clock.ElapsedMilliseconds;
                else
                    m_RebornP2Spent += clock.ElapsedMilliseconds;
            }
        }
        finally { System.Threading.Monitor.Exit(s_Searching); }
    }

    internal static bool RebornAllocate(SearchSettings plan, long spent, int remaining)
    {
        int goal = 7000, maximum = 8000;
        var tier = Environment.GetEnvironmentVariable("GWENT_AI_TIER");
        if (tier == "easy") { goal = 2000; maximum = 3000; }
        else if (tier == "normal") { goal = 4000; maximum = 5000; }
        else if (tier == "impossible") { goal = 12000; maximum = 15000; }

        if (spent >= maximum || plan.MulliganScale <= 0)
            return false;
        int slice = (maximum - (int)spent) / remaining;
        if (slice < 150)
            return false;

        // Reserve budget for later legal swaps. The adapter consumes elapsed
        // coordination/search time, so unused portions carry into the next hand.
        int goalSlice = (goal - (int)spent) / remaining;
        int baseMs = Math.Max((slice * 2 + 2) / 3, goalSlice);
        // Keep the original factor in both the coordinator and worker setup.
        // Convert the target slice back to a base before that factor is applied.
        plan.TimeBudgetMs = Math.Max(1, (int)(baseMs / plan.MulliganScale));
        plan.Extend = Math.Min(1.5, slice / (plan.TimeBudgetMs * plan.MulliganScale));
        return true;
    }

    private SearchResult RebornKeep(GameController live, EPlayerId observer, ARequestAction request, string source)
    {
        var seat = live.PlayerManager.GetPlayer(observer);
        var actions = Actions.Legal(request, seat, new List<string>(), m_Settings.GroupPlays, (EPlayerId)0,
            m_Settings.NeighbourSlots);
        for (int index = 0; index < actions.Count; index++)
        {
            var action = actions[index];
            if (action.Kind != OptionKind.Keep)
                continue;
            var result = new SearchResult { Action = action, Source = source };
            result.Root.Add(new RootStat { Key = action.Key });
            return result;
        }
        throw new InvalidOperationException("The Mulligan request has no legal finish action.");
    }
}
