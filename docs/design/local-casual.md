# Local Casual

The first Casual action opens the original client's popup with three choices. Play vs AI invokes the same native Casual deck picker. Play with Friend is disabled in both mouse and controller input. Cancel only dismisses the modal. The game uses its installed popup backdrop, labels, button assets, and sound handling. When the popup has a horizontal button layout, the adapter temporarily stacks the original controls and restores the layout as the popup closes.

Both launchers enable the existing local search and battle flow in the hash-pinned Gwent AI build. A failed initialization or local battle start takes the native local cancellation branch and returns to deck selection. The network fallback for quick matches is blocked. Search cancellation still uses the client's own cancel action. Active profile selection, worker configuration, AI search, and the profile-scoped match history follow the existing session path.

## Verification

The CI fixture executes the hooks from the packaged DLL against a reduced model of the Unity UI contract. It covers mode selection, disabled input, cancellation, reopening, recovery to deck selection, a bounded search, and Practice isolation. Platform CI also exercises the normal profile and update tests.

On a prepared original client, check the following before publishing the test release.

1. Open Casual, check the modal layout and button sounds, then cancel. Confirm the Play screen remains available.
2. Open Casual again, confirm Play with Friend does nothing by mouse and controller, and choose Play vs AI. Pick a deck from the active profile.
3. Start the search and cancel it. Verify the deck picker returns and no match starts.
4. Play two complete Casual games with the current launcher difficulty and workers. Check the saved records are marked `casual` and appear under the active profile ID. Switch profiles and check that later records are isolated.
5. Play Practice and verify that it starts normally and records `practice`.
6. Rehearse a failed local start and check that it returns to the deck picker with an error. Capture the implemented modal on both platforms.
