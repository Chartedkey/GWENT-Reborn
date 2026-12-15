import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import launch_options as options


GAME_START = '''
def run():
        game = start(
            "game",
            [wine, str(CLIENT / "Gwent.exe"), *session.display_args(args)],
            env,
            CLIENT,
        )
run()
'''


class LaunchOptionsTests(unittest.TestCase):
    def test_pace_does_not_change_scaled_clock_or_enable_experiments(self):
        for speed, base in options.CLOCKS.items():
            stock = options.overrides(speed, "original", "windowed", 1200, 608)
            fast = options.overrides(speed, "fast", "fullscreen", 1200, 608)
            self.assertEqual(fast.pop("GWENT_REBORN_PRACTICE_PACE"), "fast")
            self.assertEqual(fast, stock)
            self.assertEqual(stock.get("GWENT_REBORN_CLOCK_MS"), str(base) if base else None)
            self.assertFalse(any("MULLIGAN" in key or "TURN" in key for key in stock))

    def test_game_display_uses_unmodified_unity_command(self):
        client = Path("/fixture/game")
        inherited = {"REBORN_MAC_WINDOW_HELPER": "RebornWindow.exe", "REBORN_WINDOW_WIDTH": "1280"}
        for renderer in ("dxmt", "dxvk"):
            with self.subTest(renderer=renderer):
                # If the game-owned path consults either legacy mechanism,
                # this fixture will pass an unexpected switch or helper.
                session = type("Session", (), {"display_args": lambda _, args: ["-screen-fullscreen", "1"]})()
                env = options.overrides("balanced", "fast", "game", 1280, 720, "work areas", 3840, 1600)
                self.assertEqual(env, {"GWENT_REBORN_CLOCK_MS": "3333", "GWENT_REBORN_PRACTICE_PACE": "fast"})
                start = Mock()
                with patch.dict(os.environ, inherited):
                    exec(options.configure_game(GAME_START, "game"), {
                        "wine": renderer + "-wine", "CLIENT": client, "session": session, "args": None,
                        "env": env, "start": start, "os": os,
                    })
                start.assert_called_once_with("game", [renderer + "-wine", str(client / "Gwent.exe")], env, client)

    def test_session_patch_and_recovery_only_touch_expected_copies(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            original = b"original AI"
            patched = b"patched AI"
            resources = root / "assets"
            resources.mkdir()
            (resources / "GwentAI.dll").write_bytes(patched)
            (resources / "RebornWindow.exe").write_bytes(b"fixture")
            (resources / "manifest.json").write_text(json.dumps({
                "ai_sha256": options.sha(patched), "window_sha256": options.sha(b"fixture")
            }))
            paths = [root / name for name in options.AI_PATHS]
            for path in paths:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(original)
            data = root / "matches.json"
            data.write_bytes(b"history")
            with patch.object(options, "ORIGINAL", options.sha(original)), patch.object(options, "RESOURCES", resources):
                with self.assertRaises(RuntimeError), options.patched_ai(root):
                    self.assertTrue(all(path.read_bytes() == patched for path in paths))
                    raise RuntimeError("session failed")
                self.assertTrue(all(path.read_bytes() == original for path in paths))
                (root / ".reborn-ai-session").write_text(json.dumps({
                    "original": original.hex(), "patched_sha256": options.sha(patched)
                }))
                paths[0].write_bytes(patched)
                options.recover(root)
                self.assertTrue(all(path.read_bytes() == original for path in paths))
                self.assertFalse((root / ".reborn-ai-session").exists())
                self.assertEqual(data.read_bytes(), b"history")
                areas = "-1600,-900,0,0,80,24,0,70"
                launch = options.overrides("stock", "original", "maximized", 1280, 720, areas)
                helper = (resources / "RebornWindow.exe").resolve(strict=True)
                self.assertEqual(launch["REBORN_MAC_WINDOW_HELPER"], str(helper))
                self.assertEqual(launch["REBORN_MAC_WORK_AREAS"], areas)
                for mode in ("windowed", "fullscreen"):
                    self.assertNotIn("REBORN_MAC_WORK_AREAS",
                                     options.overrides("stock", "original", mode, 1280, 720, areas))
                manual = options.overrides("stock", "original", "windowed", 1280, 720, areas, 2560, 1600)
                self.assertEqual(manual["REBORN_MAC_WORK_AREAS"], areas)
                self.assertEqual(manual["REBORN_MAC_DESKTOP_WIDTH"], "2560")
                self.assertEqual(manual["REBORN_MAC_WINDOW_CLIENT_WIDTH"], "1600")
                fullscreen = options.overrides("stock", "original", "fullscreen", 1280, 720, areas, 2560, 1600)
                self.assertNotIn("REBORN_MAC_WINDOW_HELPER", fullscreen)
                with self.assertRaises(ValueError):
                    options.manual_width("319")

    def test_does_not_apply_to_modified_ai(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for name in options.AI_PATHS:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"changed")
            with self.assertRaises(ValueError), options.patched_ai(root):
                self.fail("An unknown component was allowed")
            self.assertFalse((root / ".reborn-ai-session").exists())


class LoaderPathTests(unittest.TestCase):
    def test_alias_points_to_same_client_and_is_removed_on_failure(self):
        with tempfile.TemporaryDirectory(prefix="Игрок 日本 ") as root:
            client = Path(root) / "client"
            client.mkdir()
            exe = client / "Gwent.exe"
            exe.write_bytes(b"fixture")
            with self.assertRaises(InterruptedError):
                with options.loader_path(client, True) as win:
                    self.assertTrue(win.isascii())
                    self.assertTrue(exe.samefile(win))
                    self.assertEqual(Path(win).parent.parent.stat().st_mode & 0o777, 0o700)
                    raise InterruptedError()
            self.assertFalse(Path(win).parent.parent.exists())
            self.assertEqual(exe.read_bytes(), b"fixture")

    def test_native_stages_and_current_session_only(self):
        with tempfile.TemporaryDirectory() as root:
            client = Path(root)
            latest = client / "MelonLoader/Latest.log"
            latest.parent.mkdir()
            latest.write_text("[Casual] ui_hooks_ok")
            os.utime(latest, (1, 1))
            log = client / "game.log"
            log.write_text('01:trace:loaddll:build_module Loaded L"C:\\VERSION.dll" at 01: builtin\n'
                           '01:trace:loaddll:build_module Loaded L"Z:\\mono.dll" at 02: native\n')
            events, warning = options.loader_report(client, client, 2, True)
            self.assertEqual(events, ["wine_mono_native", "wine_no_bootstrap", "wine_no_loader_log"])
            self.assertEqual(warning, "REBORN_CASUAL_LOADER_MISSING")
            latest.write_text("[Casual] ui_hooks_failed")
            self.assertEqual(options.loader_report(client, client, 2, True)[1], "REBORN_CASUAL_HOOKS_FAILED")
            latest.write_text("[Casual] ui_hooks_ok")
            self.assertEqual(options.loader_report(client, client, 2, True)[1], "REBORN_CASUAL_LAN_MISSING")
            (client / "lan-client.log").write_text("[Casual] lan_hooks_ok\n[Casual] presence_ack\n")
            self.assertIsNone(options.loader_report(client, client, 2, True)[1])
