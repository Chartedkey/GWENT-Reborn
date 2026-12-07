namespace Reborn;

public enum PreparationStage
{
    Package, Archive, Import, ClientFiles, RuntimeFiles, Unity, Setup, Smoke, Manifest
}

public readonly record struct PreparationProgress(PreparationStage Stage, int? Percent = null);
