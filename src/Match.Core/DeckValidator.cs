namespace Reborn.Match;

public enum DeckIssueKind { SizeOutOfRange, CardNotAllowed, CopyLimitExceeded, QuotaOutOfRange }

public sealed record DeckIssue<TCard>(DeckIssueKind Kind, int Actual, int Limit, TCard? Card = default,
    string? QuotaId = null);

public sealed record DeckQuota<TCard>(string Id, Func<TCard, bool> Includes, int Minimum, int Maximum);

public static class DeckValidator
{
    /// <summary>Returns the first violation, or null when the supplied composition is valid.</summary>
    public static DeckIssue<TCard>? Check<TCard>(IReadOnlyCollection<TCard> cards, int minimumSize, int maximumSize,
        Func<TCard, bool> isAllowed, Func<TCard, int?>? copyLimit = null,
        IReadOnlyList<DeckQuota<TCard>>? quotas = null) where TCard : notnull
    {
        ArgumentNullException.ThrowIfNull(cards);
        ArgumentNullException.ThrowIfNull(isAllowed);
        ArgumentOutOfRangeException.ThrowIfNegative(minimumSize);
        ArgumentOutOfRangeException.ThrowIfLessThan(maximumSize, minimumSize);

        if (cards.Count < minimumSize || cards.Count > maximumSize)
            return new(DeckIssueKind.SizeOutOfRange, cards.Count,
                cards.Count < minimumSize ? minimumSize : maximumSize);

        foreach (var group in cards.GroupBy(card => card))
        {
            var card = group.Key;
            var count = group.Count();
            if (!isAllowed(card))
                return new(DeckIssueKind.CardNotAllowed, count, 0, card);

            var limit = copyLimit?.Invoke(card);
            if (limit is int cap && count > cap)
                return new(DeckIssueKind.CopyLimitExceeded, count, cap, card);
        }

        foreach (var quota in quotas ?? [])
        {
            ArgumentException.ThrowIfNullOrWhiteSpace(quota.Id);
            ArgumentNullException.ThrowIfNull(quota.Includes);
            ArgumentOutOfRangeException.ThrowIfNegative(quota.Minimum);
            ArgumentOutOfRangeException.ThrowIfLessThan(quota.Maximum, quota.Minimum);

            // Count copies, so overlapping quotas can each count the same card.
            var count = cards.Count(quota.Includes);
            if (count < quota.Minimum || count > quota.Maximum)
                return new(DeckIssueKind.QuotaOutOfRange, count,
                    count < quota.Minimum ? quota.Minimum : quota.Maximum, QuotaId: quota.Id);
        }

        return null;
    }
}
