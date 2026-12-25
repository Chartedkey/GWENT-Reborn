using GwentGameplay;

#pragma warning disable CS0649
namespace GwentAI.Sim;

internal enum EMoveKind { Play = 0 }
internal class Move
{
    internal EPlayerId Player;
    internal EMoveKind Kind;
}

internal class Replay
{
    private readonly GameController m_Game = null!;
    private readonly Queue<Move> m_Moves = null!;
    public static bool Settled(GameController game) => throw new NotSupportedException();
    public int Applied => throw new NotSupportedException();
    private int m_W51LastAttempt;

    // Called only by Replica.Reach, never by the live controller. Move.FromAction
    // records card selections but omits their cancellation. Preserve every move.
    internal bool W51RecoverTarget()
    {
        int position = Applied;
        if (position <= m_W51LastAttempt || m_Moves.Count == 0 || !Settled(m_Game)) return false;
        var next = m_Moves.Peek();
        if (next.Kind != EMoveKind.Play) return false;
        var open = m_Game.RequestManager.Requests.ToArray();
        if (open.Length != 2) return false;
        var target = open[0] as RequestCardTargetsAction ?? open[1] as RequestCardTargetsAction;
        var play = open[0] as RequestPlayCardAction ?? open[1] as RequestPlayCardAction;
        if (target == null || play == null || target.Expired || play.Expired ||
            !target.CanCancel || !play.CanCancel || play.CardIdToPlay == 0 ||
            target.PlayerId != next.Player || play.PlayerId != next.Player ||
            target.TargetPlayer != next.Player || play.TargetPlayer != next.Player ||
            target.SelectedTargets.Count != 0) return false;

        // Only one attempt per offset. Leave the engine and its normal validation in control.
        m_W51LastAttempt = position;
        m_Game.PlayerManager.GetPlayer(next.Player).AskCancelRequest(target);
        return true;
    }
}
