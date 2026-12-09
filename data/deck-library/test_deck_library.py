import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import deck_library as library


class DeckLibraryTests(unittest.TestCase):
    def setUp(self):
        self.decks, self.cards = library.read_library()
        self.entry = self.decks["open7-53714"]
        self.deck = library.read_deck(library.ROOT, self.entry)

    def test_control_files_match_the_pinned_roster_and_engine_counts(self):
        expected = {
            "open7-53714": ("a748d479caa483568db3b2757a8947b274ad3fdd11aa2f99ed63d688ae844863", 200164, 26, 16),
            "open7-53726": ("d59816ff71fc7777ff99c26fe11b60fdd70e672c6094a2f0e26f8976064feb2d", 200167, 25, 15),
            "open7-53718": ("3390859b398e167e6511ac37ec66c3c7730520e532c364daee94632547d9b902", 200164, 25, 15),
        }
        self.assertEqual(self.decks.keys(), expected.keys())
        for deck_id, (checksum, leader, size, bronze) in expected.items():
            with self.subTest(deck_id=deck_id):
                entry = self.decks[deck_id]
                raw = (library.ROOT / entry["source_file"]).read_bytes()
                self.assertEqual(library.sha256(raw), checksum)
                deck = library.read_deck(library.ROOT, entry)
                self.assertEqual(deck["leader"]["id"], leader)
                self.assertEqual(library.validate_history(entry, deck)["status"], "archive_matched")
                verdict = library.validate_legality(deck, self.cards)
                self.assertEqual(verdict["status"], "valid")
                self.assertEqual(verdict["counts"], dict(size=size, bronze=bronze, silver=6, gold=4))

    def test_catalogs_reference_one_composition_and_all_19_archetypes_exist(self):
        data = library.read_json((library.ROOT / "library.json").read_bytes())
        self.assertEqual(len(data["archetypes"]), 19)
        self.assertEqual(len({entry["source_file"] for entry in self.decks.values()}), 3)
        for catalog in data["catalogs"].values():
            self.assertEqual(set(catalog), set(self.decks))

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
