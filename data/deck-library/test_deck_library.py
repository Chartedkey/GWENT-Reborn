import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import deck_library as library

CONTROL_DECKS = {
    "open7-53714": ("a748d479caa483568db3b2757a8947b274ad3fdd11aa2f99ed63d688ae844863", 200164, 26, 16),
    "open7-53726": ("d59816ff71fc7777ff99c26fe11b60fdd70e672c6094a2f0e26f8976064feb2d", 200167, 25, 15),
    "open7-53718": ("3390859b398e167e6511ac37ec66c3c7730520e532c364daee94632547d9b902", 200164, 25, 15),
}


class DeckLibraryTests(unittest.TestCase):
    def setUp(self):
        self.decks, self.cards = library.read_library()
        self.entry = self.decks["open7-53714"]
        self.deck = library.read_deck(library.ROOT, self.entry)

    def test_control_files_match_the_pinned_roster_and_engine_counts(self):
        for deck_id, (checksum, leader, size, bronze) in CONTROL_DECKS.items():
            with self.subTest(deck_id=deck_id):
                self.assert_verified_deck(deck_id, checksum, leader, size, bronze)

    def test_added_decks_match_the_pinned_roster_and_engine_counts(self):
        expected = {
            "open7-53725": ("8e5c92cf16db742be40a69d2c57484357bd28a9f80b4fb42288200dd4ed9acb4", 200164, 27, 17),
            "snapshot3-monsters-nekker-consume": (
                "245ee2222ea3872102e7abc0e89a8e03ef736102873c9f59f60706d14b109a89", 201743, 25, 15),
            "snapshot3-nilfgaard-spies": (
                "cfd439964389bd8f9e36ccb8242a9f5dd135572a22b97548f56c2b9279a9c834", 200162, 25, 15),
            "snapshot3-northernrealms-foltest-40": (
                "ae9049a273943148a08278522fb13302c260f0a7b91663d4f076fb51750306db", 200168, 40, 30),
            "snapshot3-scoiatael-dwarfs": (
                "4252bdc4ddbfe08b6f87da0ff9bcec8407acd051e45f9b13e70df8bd039e4185", 200166, 25, 15),
            "snapshot3-skellige-veterans": (
                "a01afb6c552d17ff33ae16bbaa878f61a41ffa4faa40433e1c777608ecd9ba49", 200160, 25, 15),
        }
        self.assertEqual(self.decks.keys() - CONTROL_DECKS.keys(), expected.keys())
        factions = set()
        for deck_id, (checksum, leader, size, bronze) in expected.items():
            with self.subTest(deck_id=deck_id):
                deck = self.assert_verified_deck(deck_id, checksum, leader, size, bronze)
                factions.add(deck["faction"])
        self.assertEqual(factions, library.FACTIONS)

    def assert_verified_deck(self, deck_id, checksum, leader, size, bronze):
        entry = self.decks[deck_id]
        raw = (library.ROOT / entry["source_file"]).read_bytes()
        self.assertEqual(library.sha256(raw), checksum)
        deck = library.read_deck(library.ROOT, entry)
        self.assertEqual(deck["leader"]["id"], leader)
        self.assertEqual(library.validate_history(entry, deck)["status"], "archive_matched")
        verdict = library.validate_legality(deck, self.cards)
        self.assertEqual(verdict["status"], "valid")
        self.assertEqual(verdict["counts"], dict(size=size, bronze=bronze, silver=6, gold=4))
        self.assertEqual(entry["engine_check"], dict(verdict["counts"], status="valid"))
        return deck

    def test_catalogs_reference_one_composition_and_all_19_archetypes_exist(self):
        data = library.read_json((library.ROOT / "library.json").read_bytes())
        self.assertEqual(len(data["archetypes"]), 19)
        self.assertEqual(len({entry["source_file"] for entry in self.decks.values()}), len(self.decks))
        catalogs = data["catalogs"]
        self.assertEqual(set(catalogs["MetaDeckPresets"]), set(self.decks))
        self.assertEqual(set(catalogs["HistoricalMetaDecks"]), set(self.decks))
        self.assertEqual(catalogs["AIStressTestDecks"], list(CONTROL_DECKS))

    def test_deckspec_export_preserves_original_order_without_roster_metadata(self):
        for deck_id, entry in self.decks.items():
            with self.subTest(deck_id=deck_id):
                deck = library.read_deck(library.ROOT, entry)
                command = [sys.executable, "-B", str(library.ROOT / "deck_library.py"), "export", deck_id]
                exported = json.loads(subprocess.check_output(command))
                self.assertEqual(set(exported), {"name", "faction", "leader", "cards"})
                self.assertEqual(exported["leader"], deck["leader"])
                self.assertEqual(exported["cards"], deck["cards"])
                self.assertEqual(library.ordered_digest(exported), entry["ordered_sha256"])

    def test_order_mismatch_is_detected_even_if_source_file_hash_is_updated(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            entry, changed = copy.deepcopy(self.entry), copy.deepcopy(self.deck)
            changed["cards"].reverse()
            raw = json.dumps(changed).encode()
            path = folder / entry["source_file"]
            path.parent.mkdir(parents=True)
            path.write_bytes(raw)
            with self.assertRaisesRegex(ValueError, "Source file checksum mismatch"):
                library.read_deck(folder, entry)
            entry["source"]["sha256"] = library.sha256(raw)
            with self.assertRaisesRegex(ValueError, "Ordered composition mismatch"):
                library.read_deck(folder, entry)
            self.assertEqual(library.validate_history(entry, changed)["status"], "mismatch")
            self.assertEqual(library.validate_legality(changed, self.cards)["status"], "valid")

    def test_archive_status_does_not_depend_on_technical_index(self):
        incomplete = self.cards.copy()
        del incomplete[113310]
        self.assertEqual(library.validate_history(self.entry, self.deck)["status"], "archive_matched")
        legal = library.validate_legality(self.deck, incomplete)
        self.assertEqual(legal["status"], "unverified")
        self.assertEqual(legal["unknown_template_ids"], [113310])

    def test_local_snapshot_verification_is_separate_from_technical_validity(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            self.assertEqual(library.validate_history(self.entry, self.deck, root)["status"], "unverified")
            snapshot = root / Path(self.entry["source_file"]).with_suffix(".html").name
            snapshot.write_text("changed archive", encoding="utf-8")
            self.assertEqual(library.validate_history(self.entry, self.deck, root)["status"], "mismatch")
            self.assertEqual(library.validate_legality(self.deck, self.cards)["status"], "valid")

    def test_deck_constraints_report_invalid_deck(self):
        deck = copy.deepcopy(self.deck)
        deck["faction"] = "Scoiatael"
        deck["cards"][0]["id"] = 201708  # Same display name, tutorial-only template.
        deck["cards"][1]["count"] = 16
        deck["cards"] += [{"id": 162104, "count": 2}, {"id": 112210, "count": 1}, {"id": 200164, "count": 1}]
        result = library.validate_legality(deck, self.cards)
        self.assertEqual(result["status"], "invalid")
        for reason in ("outside 25–40", "invalid leader", "card 201708", "card 200164",
                       "belongs to Nilfgaard", "maximum 3", "maximum 1", "maximum 4", "maximum 6"):
            self.assertTrue(any(reason in issue for issue in result["problems"]), reason)

    def test_snapshot3_requires_the_pinned_patch_and_uses_shared_archive(self):
        entry = copy.deepcopy(self.decks["snapshot3-northernrealms-foltest-40"])
        deck = library.read_deck(library.ROOT, entry)
        entry["history"]["patch_label"] = "Swap Update"
        self.assertEqual(library.validate_history(entry, deck)["status"], "mismatch")
        entry["history"]["patch_label"] = library.VERSION
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            self.assertEqual(library.validate_history(entry, deck, root)["status"], "unverified")
            snapshot = root / "aretuza.html"
            snapshot.write_bytes(b"changed archive")
            self.assertEqual(library.validate_history(entry, deck, root)["status"], "mismatch")
            entry["history"]["snapshot_sha256"] = library.sha256(snapshot.read_bytes())
            self.assertEqual(library.validate_history(entry, deck, root)["status"], "archive_matched")

    def test_reject_unknown_catalog_reference(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            shutil.copyfile(library.ROOT / "card-index.json", root / "card-index.json")
            data = library.read_json((library.ROOT / "library.json").read_bytes())
            data["catalogs"]["AIStressTestDecks"].append("missing-deck")
            (root / "library.json").write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Unknown deck reference"):
                library.read_library(root)


if __name__ == "__main__":
    unittest.main()
