using GwentAI.Search;

#pragma warning disable CS0649
namespace GwentAI.Practice;

// Signatures only. The patch resolves them against the target, never ships these types.
internal sealed class WorkerMessage
{
    internal string? Message;
    internal int Id;
}

internal partial class WorkerSearch
{
    private sealed class Worker
    {
        internal int Id;
        internal bool Failed;
        internal WorkerMessage? Ready, Error;
    }

    private readonly List<Worker> m_Workers = null!;

    // Only touched in RemoteLocked under s_Searching. Never cache a position or a result.
    private string? m_W51Game;
    private List<string>? m_W51History;
    private int m_W51Remaining;

    private bool W51Skip(LiveGame game, List<string> moves, SearchSettings plan)
    {
        if (m_W51History == null) return false;
        if (m_W51Game != game.Id || m_W51Remaining <= 0)
        {
            m_W51History = null;
            m_W51Game = null;
            return false;
        }
        if (Abort != null || plan.WorkBudgetMs != 0 || plan.TimeBudgetMs <= 0) return false;
        // A shorter snapshot or a changed record must go through normal replay.
        if (moves.Count < m_W51History.Count) return false;
        for (int i = 0; i < m_W51History.Count; i++)
            if (moves[i] != m_W51History[i]) return false;
        m_W51Remaining--;
        return true;
    }

    private string W51Failure(LiveGame game, List<string> moves, SearchSettings plan, List<Worker> sent, int id)
    {
        const string ordinary = "no worker reached the position";
        if (Abort != null || plan.WorkBudgetMs != 0 || plan.TimeBudgetMs <= 0 ||
            sent.Count == 0 || sent.Count != m_Workers.Count) return ordinary;

        string? common = null;
        for (int i = 0; i < sent.Count; i++)
        {
            var worker = sent[i];
            var error = worker.Error;
            if (worker.Failed || worker.Id != id || worker.Ready != null ||
                error == null || error.Id != id || error.Message == null) return ordinary;
            if (i > 0 && common != error.Message) return ordinary;
            common = error.Message;
        }

        // Accept only the exact Replica.Reach stall for an actual entry in this snapshot.
        // Never put move contents, player IDs or worker-provided free text in diagnostics.
        for (int i = 0; i < moves.Count; i++)
        {
            if (common != "replay failed: no request for replayed move " + i.ToString()) continue;
            m_W51Game = game.Id;
            m_W51History = moves;
            m_W51Remaining = 4;
            return "W5.1 replay stall, applied=" + i.ToString() + ", workers=" + sent.Count.ToString();
        }
        return ordinary;
    }
}
