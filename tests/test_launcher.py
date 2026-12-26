import contextlib
import hashlib
import json
import sqlite3
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_mapfile import META, make_file, text_table
from wwmit.apply import GameState
from wwmit.db import SCHEMA
from wwmit.install import TARGETS
from wwmit import launcher as launcher_module
from wwmit.launcher import STEAM_URI, Launcher, LauncherError
from wwmit.mapfile import read_strings
from wwmit.pack import write_pack

REL1, REL2, REL3 = TARGETS


def rel1_original_with_new_line() -> bytes:
    return make_file(
        [META, text_table([(16, b"Settings"), (17, b"Esci"), (18, b"Ready"), (19, b"New label")]), text_table([(32, b"Esci")])],
        [False, True, True],
    )


def make_pack(path: Path, game_build: str | None = None) -> None:
    db = path.parent / "traduzioni.db"
    db.unlink(missing_ok=True)
    with contextlib.closing(sqlite3.connect(db)) as conn:
        for statement in SCHEMA:
            conn.execute(statement)
        conn.executemany(
            "INSERT INTO translations VALUES (?, ?, 'm', 'ok')",
            [("Settings", "Impostazioni"), ("Esci", "Uscita")],
        )
        conn.commit()
    write_pack(db, path, "2026-12-01", game_build=game_build)


class LauncherTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.game = self.root / "steamapps" / "common" / "Where Winds Meet"
        self.data = self.root / "data"
        self.pack_path = self.root / "traduzione-it.wwmit"
        self.originals_bytes = {
            REL1: make_file(
                [META, text_table([(16, b"Settings"), (17, b"Esci"), (18, b"Ready")]), text_table([(32, b"Esci")])],
                [False, True, True],
            ),
            REL2: make_file([META, text_table([(16, b"Settings"), (40, b"Esci")])], [False, True]),
            REL3: make_file([META, text_table([(7, b"\xff\x00")])], [False, True]),
        }
        self._write_game(self.originals_bytes)
        make_pack(self.pack_path)

    def _write_game(self, files: dict[str, bytes]) -> None:
        for rel, data in files.items():
            path = self.game.joinpath(*rel.split("/"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    def new_launcher(self, running=lambda game: False, finder=lambda: None, searcher=lambda: None) -> Launcher:
        return Launcher(self.data, self.pack_path, running, finder=finder, searcher=searcher)

    def test_install_requires_accepted_warning(self) -> None:
        launcher = self.new_launcher()
        launcher.choose(self.game)
        with self.assertRaisesRegex(LauncherError, "avviso"):
            launcher.install()
        launcher.accept_warning()
        self.assertEqual(launcher.install(), "Traduzione installata.")
        self.assertEqual(read_strings((self.game / REL1).read_bytes())[16], "Impostazioni")

    def test_install_and_uninstall_refused_while_game_runs(self) -> None:
        flag = {"running": False}
        launcher = self.new_launcher(running=lambda game: flag["running"])
        launcher.choose(self.game)
        launcher.accept_warning()
        launcher.install()
        flag["running"] = True
        with self.assertRaisesRegex(LauncherError, "Chiudi"):
            launcher.install()
        with self.assertRaisesRegex(LauncherError, "Chiudi"):
            launcher.uninstall()
        self.assertEqual(read_strings((self.game / REL1).read_bytes())[16], "Impostazioni")

    def test_chosen_folder_is_remembered_and_validated(self) -> None:
        launcher = self.new_launcher()
        launcher.choose(self.game)
        self.assertEqual(self.new_launcher().game(), self.game)
        empty = self.root / "vuota"
        empty.mkdir()
        with self.assertRaises(LauncherError):
            launcher.choose(empty)
        self.assertEqual(launcher.game(), self.game)

    def test_choose_resolves_subfolder_and_remembers_game(self) -> None:
        launcher = self.new_launcher()
        launcher.choose(self.game / "Package" / "HD")
        self.assertEqual(launcher.game(), self.game)
        saved = json.loads((self.data / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["game"], str(self.game))

    def _manifest(self, build: str) -> None:
        steamapps = self.root / "steamapps"
        steamapps.mkdir(exist_ok=True)
        (steamapps / "appmanifest_3564740.acf").write_text(f'"buildid"\t\t"{build}"\n', encoding="utf-8")

    def test_report_version_texts(self) -> None:
        different = "Il gioco ha una versione diversa dalla traduzione: i testi nuovi restano in inglese"
        cases = [
            ("111", "222", different, False),
            ("111", "111", "Versione compatibile", True),
        ]
        for pack_build, game_build, expected_text, expected_ok in cases:
            with self.subTest(pack=pack_build, game=game_build):
                make_pack(self.pack_path, game_build=pack_build)
                self._manifest(game_build)
                launcher = self.new_launcher()
                launcher.choose(self.game)
                report = launcher.report()
                self.assertEqual(report.version_text, expected_text)
                self.assertIs(report.version_ok, expected_ok)
                self.assertFalse(any(char.isdigit() or char == "%" for char in report.version_text))
        with self.subTest(case="senza build del pacchetto"):
            make_pack(self.pack_path)
            report = self.new_launcher(finder=lambda: self.game).report()
            self.assertEqual(report.version_text, "Versione non verificabile")
            self.assertIsNone(report.version_ok)
        with self.subTest(case="senza manifest del gioco"):
            make_pack(self.pack_path, game_build="111")
            (self.root / "steamapps" / "appmanifest_3564740.acf").unlink()
            report = self.new_launcher(finder=lambda: self.game).report()
            self.assertEqual(report.version_text, "Versione non verificabile")
            self.assertIsNone(report.version_ok)

    def test_report_patch_text(self) -> None:
        launcher = self.new_launcher()
        launcher.choose(self.game)
        report = launcher.report()
        self.assertEqual(report.patch_text, "Patch non applicata")
        self.assertFalse(report.patch_applied)
        launcher.accept_warning()
        launcher.install()
        report = launcher.report()
        self.assertEqual(report.patch_text, "Patch applicata")
        self.assertTrue(report.patch_applied)
        self._write_game({REL1: rel1_original_with_new_line()})
        self.assertEqual(launcher.report().patch_text, "Patch ripristinata dal gioco o gioco aggiornato: riapplica")

    def test_launcher_installs_and_removes_file_pack(self) -> None:
        from wwmit.pack import write_file_pack
        files = {REL1: b"file uno", REL2: b"file due", REL3: b"file tre"}
        originals = {
            rel: hashlib.sha256(data).hexdigest() for rel, data in self.originals_bytes.items()
        }
        write_file_pack(self.pack_path, "2026-12-14", files, originals, game_build="27220841")
        launcher = self.new_launcher()
        launcher.choose(self.game)
        launcher.accept_warning()
        self.assertEqual(launcher.install(), "Traduzione installata.")
        for rel, data in files.items():
            self.assertEqual((self.game / rel).read_bytes(), data)
        self.assertEqual(launcher.report().patch_text, "Patch applicata")
        self.assertIn("Gioco ripristinato", launcher.uninstall())
        for rel, data in self.originals_bytes.items():
            self.assertEqual((self.game / rel).read_bytes(), data)

    def test_search_finds_and_remembers_game(self) -> None:
        launcher = self.new_launcher(searcher=lambda: self.game)
        self.assertEqual(launcher.search(), self.game)
        self.assertEqual(launcher.game(), self.game)
        self.assertEqual(launcher.report().patch_text, "Patch non applicata")

    def test_search_returns_none_and_keeps_settings_when_not_found(self) -> None:
        launcher = self.new_launcher(searcher=lambda: None)
        self.assertIsNone(launcher.search())
        self.assertIsNone(launcher.game())

    def test_report_without_game(self) -> None:
        report = self.new_launcher().report()
        self.assertEqual(report.patch_text, "Gioco non trovato")
        self.assertIsNone(report.version_ok)
        self.assertFalse(report.patch_applied)

    def test_report_with_missing_pack_is_launcher_error(self) -> None:
        launcher = Launcher(self.data, self.root / "manca.wwmit", lambda game: False, finder=lambda: self.game)
        with self.assertRaises(LauncherError) as context:
            launcher.report()
        self.assertNotIn("\n", str(context.exception))

    def test_install_allowed_with_different_version(self) -> None:
        make_pack(self.pack_path, game_build="111")
        self._manifest("222")
        launcher = self.new_launcher()
        launcher.choose(self.game)
        launcher.accept_warning()
        self.assertEqual(launcher.install(), "Traduzione installata.")

    def test_launch_watcher_reapplies_localdata_after_game_restore(self) -> None:
        import time
        from wwmit.pack import write_file_pack
        files = {REL1: b"u1", REL2: b"u2", REL3: b"u3"}
        originals = {rel: hashlib.sha256(data).hexdigest() for rel, data in self.originals_bytes.items()}
        write_file_pack(self.pack_path, "2026-12-14", files, originals)
        launcher = self.new_launcher(finder=lambda: self.game)
        launcher.choose(self.game)
        with mock.patch.object(launcher_module, "RESET_WATCH_SECONDS", 1.0), \
                mock.patch.object(launcher_module, "RESET_WATCH_INTERVAL", 0.01):
            launcher.launch(opener=lambda uri: None)
            self._write_game({REL3: self.originals_bytes[REL3]})
            deadline = time.monotonic() + 2
            while (self.game / REL3).read_bytes() != b"u3":
                if time.monotonic() > deadline:
                    self.fail("watcher non ha riapplicato LocalData")
                time.sleep(0.01)

    def test_launch_opens_steam_and_reports_failure(self) -> None:
        opened: list[str] = []
        self.new_launcher().launch(opener=opened.append)
        self.assertEqual(opened, [STEAM_URI])
        self.assertEqual(STEAM_URI, "steam://rungameid/3564740")

        def refuse(uri: str) -> None:
            raise OSError("no")

        with self.assertRaisesRegex(LauncherError, "^Impossibile avviare Steam.$"):
            self.new_launcher().launch(opener=refuse)

    def test_corrupt_settings_are_ignored(self) -> None:
        self.data.mkdir()
        for content in ("{rotto", "[1, 2]", "[" * 200000 + "]" * 200000, json.dumps({"game": 5, "warning_accepted": "si"})):
            with self.subTest(content=content):
                (self.data / "settings.json").write_text(content, encoding="utf-8")
                launcher = self.new_launcher()
                self.assertIsNone(launcher.game())
                self.assertFalse(launcher.warning_accepted())
                launcher.choose(self.game)
                self.assertEqual(launcher.game(), self.game)

    def test_errors_become_launcher_error_one_line(self) -> None:
        launcher = self.new_launcher()
        launcher.choose(self.game)
        launcher.accept_warning()

        def check(action) -> None:
            with self.assertRaises(LauncherError) as context:
                action()
            message = str(context.exception)
            self.assertNotIn("\n", message)
            self.assertNotIn("Traceback", message)

        with self.subTest(case="pacchetto mancante"):
            missing = Launcher(self.data, self.root / "manca.wwmit", lambda game: False, finder=lambda: None)
            missing.choose(self.game)
            check(missing.pack_date)
        with self.subTest(case="gioco non leggibile"):
            self._write_game({REL1: b"non e' una mappa"})
            check(launcher.install)
            self._write_game({REL1: self.originals_bytes[REL1]})
        with self.subTest(case="file di sola lettura"):
            target = self.game / REL2
            target.chmod(stat.S_IREAD)
            self.addCleanup(target.chmod, stat.S_IREAD | stat.S_IWRITE)
            check(launcher.install)

    def test_uninstall_says_files_left_alone(self) -> None:
        launcher = self.new_launcher()
        launcher.choose(self.game)
        launcher.accept_warning()
        launcher.install()
        self._write_game({REL2: b"modificato a mano"})
        message = launcher.uninstall()
        self.assertIn("Lasciati come sono", message)
        self.assertIn("translate_words_map_en_diff", message)

    def test_state_pack_date_and_uninstall_when_not_installed(self) -> None:
        launcher = self.new_launcher()
        self.assertEqual(launcher.state(), GameState.NOT_FOUND)
        launcher.choose(self.game)
        self.assertEqual(launcher.state(), GameState.NOT_INSTALLED)
        self.assertEqual(launcher.pack_date(), "01/12/2026")
        self.assertIn("niente da togliere", launcher.uninstall())
        launcher.accept_warning()
        self.assertEqual(launcher.install(), "Traduzione installata.")
        self.assertEqual(launcher.state(), GameState.INSTALLED)

    def test_malformed_state_is_launcher_error_with_steam_hint(self) -> None:
        launcher = self.new_launcher()
        launcher.choose(self.game)
        launcher.accept_warning()
        self.data.mkdir(parents=True, exist_ok=True)
        (self.data / "state.json").write_text(
            json.dumps({"targets": {REL1: {"original": "x"}}}), encoding="utf-8",
        )
        for action in (launcher.state, launcher.report, launcher.install, launcher.uninstall):
            with self.subTest(action=action.__name__):
                with self.assertRaisesRegex(LauncherError, "Steam"):
                    action()


if __name__ == "__main__":
    unittest.main()
