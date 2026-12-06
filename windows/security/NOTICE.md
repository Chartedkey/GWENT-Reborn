# Third-party notices

Required Notice: Copyright brittain9 (https://github.com/brittain9)

The Gwent AI Windows patch targets tag v0.5.0 under the
[PolyForm Noncommercial License 1.0.0](https://github.com/brittain9/gwent-ai/blob/v0.5.0/LICENSE).
The launcher package contains no Gwent AI runtime or original game content.
The Windows build includes the .NET runtime licenses and notices alongside
the runtime binaries.

Somnia-derived code in Gwent AI is upstream MIT licensed. The patch changes
Windows scripts maintained in Gwent AI and does not include that server code.

The Windows Python runtime bundle retains license notices from the pinned
distributions. The FMOD binary from the fmod-toolkit wheel is excluded.
Its MIT Python wrapper remains importable. Audio conversion with UnityPy
is outside the preparation flow. The original game's audio runtime is
never copied to a public artifact.
