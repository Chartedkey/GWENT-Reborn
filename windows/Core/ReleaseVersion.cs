namespace Reborn;

public readonly record struct ReleaseVersion(Version Base, int? TestBuild = null) : IComparable<ReleaseVersion>
{
    public bool IsTest => TestBuild.HasValue;

    public static bool TryParse(string value, out ReleaseVersion version)
    {
        version = default;
        var parts = value.Split("-test.", StringSplitOptions.None);
        if (parts.Length > 2 || !Version.TryParse(parts[0], out var baseline) ||
            baseline.Build < 0 || baseline.Revision >= 0 || baseline.ToString() != parts[0])
            return false;
        int? test = null;
        if (parts.Length == 2)
        {
            if (!int.TryParse(parts[1], System.Globalization.NumberStyles.None,
                    System.Globalization.CultureInfo.InvariantCulture, out var number) ||
                number <= 0 || number.ToString(System.Globalization.CultureInfo.InvariantCulture) != parts[1])
                return false;
            test = number;
        }
        version = new(baseline, test);
        return true;
    }

    public static ReleaseVersion Parse(string value) =>
        TryParse(value, out var version) ? version : throw new InvalidDataException("Invalid launcher release version.");

    public int CompareTo(ReleaseVersion other)
    {
        var baseline = Base.CompareTo(other.Base);
        if (baseline != 0) return baseline;
        if (!IsTest) return other.IsTest ? 1 : 0;
        return other.IsTest ? TestBuild.GetValueOrDefault().CompareTo(other.TestBuild.GetValueOrDefault()) : -1;
    }

    public override string ToString() => TestBuild is int test
        ? Base + "-test." + test.ToString(System.Globalization.CultureInfo.InvariantCulture) : Base.ToString();
}
