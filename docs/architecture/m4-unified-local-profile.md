# M4.1.B — Unified local profile

Practice, autonomous Casual and LAN Friend Match use the same local player database and selector. The LAN service receives the selected persistent ID when establishing the connection. If the selection changes before starting the game, the launcher requires reconnecting. The LAN receipt database stays at `Profiles/LAN/Matches.sqlite3`. The bridge, pairing, C1 authority and relay protocol are independent of profile storage. No central M4 connection is needed.

| Data | Live path |
| --- | --- |
| Profile, collection, resources, experience, level and decks | `Profiles/ServerData/gwent.db` |
| Profile selector | `Profiles/profile.json`, `Profiles/profiles.json` |
| Match history | `Profiles/History/ByProfile/<id>`; original legacy reports under `Profiles/History/Legacy` |
| LAN receipts | `Profiles/LAN/Matches.sqlite3` |
| Source snapshots, ID map and SHA-256 | `Backups/UnifiedProfiles/<transaction UUID>/` |
| Interruption marker | `Backups/Transactions/UnifiedProfiles.json` while a migration is pending |

## Candidate acceptance

1. Close the game and disconnect LAN on both computers. Keep the installation's existing backups. Use copies of the profile data for preliminary testing.
2. Open **Local profiles → Migrate Offline / LAN**. The first LAN connection also offers migration if the installation contains older LAN profiles. Exiting the dialog leaves the stores as they are and allows autonomous play.
3. Choose the primary profile by source and permanent ID. The complete primary store becomes active, including its other local profiles. If desired, choose a secondary profile from the other store and explicitly select compatible decks, history, or both. Review the selected primary ID before confirming.
4. After confirming, the launcher creates SQLite snapshots of the original stores via the SQLite backup API, including committed WAL changes, and records the checksums in `plan.json`. It keeps each profile's permanent ID in the primary store. The secondary store and its original reports remain available in the backup. The mapping records source plus prior ID, including any independently used ID with the same numeric value.
5. The copy of a secondary deck refers to owned cards with matching exact definition IDs. Decks that cannot be rebuilt from the primary collection are skipped and reported. The primary collection, balances and XP stay intact. The optional profile-scoped reports are copied with source provenance and their historical results. LAN receipt payloads and historical rewards are kept as recorded.
6. Reopen Local profiles and confirm the active ID and decks. In the actual client, exercise Practice, autonomous Casual and a Friend Match. Repeat with the other computer hosting and verify the profiles' resources and match history after restart.

Each launcher holds its existing game/session lock during profile maintenance. Both legacy databases are frozen before switching. The active database commit contains the migration marker. Once that commit succeeds, the launcher finishes publishing history and selector files before releasing the canonical database for writes. An interruption before commit leaves the original profiles active; an interruption after commit resumes on the next profile operation or launch. A single existing Offline store can be used in both modes without a data migration. The old LAN database is guarded against writes even in that case.

## Application rollback and archive recovery

The usual application rollback selects the old binaries while preserving current data. Their Offline mode shares the canonical database and therefore sees progress made after migration. Their LAN mode still targets the legacy schema and cannot save profiles there. Reapply the candidate to resume unified LAN operation. Do not remove the legacy guard or replace the live database with an old snapshot to undo an application update.

Storage E supports backups restored to the same migration. An archive from before migration or another completed migration cannot overwrite a live unified store. The separately checksummed snapshots are retained for deliberate data recovery. Review the source and current copies independently before handling any actual data recovery. There is no automated merge or balance reconciliation. Unscoped legacy reports from the secondary store are retained in the snapshot because there is no verified owner to assign.

A future M4 link can bind a central account to the selected permanent local identity plus source provenance. The local ID and the existing LAN receipt IDs do not change as part of this stage.

## Test boundaries

Candidate CI uses isolated stores and launcher probes. The packaged LAN role tests establish and retain private IPv4 sessions. The update tests consume artifacts locally and exercise the existing update or rollback path without an installed public release. Full native matches, deck display in the actual game, renderer behavior and migration of a real user's profiles require separate acceptance.
