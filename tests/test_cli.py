import contextlib
import io
import os
import sqlite3
import stat
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from test_mapfile import META, make_file, text_table
from test_translate import USAGE_96
from wwmit.__main__ import _make_console_safe, main
from wwmit.db import SCHEMA
from wwmit.install import TARGETS
from wwmit.mapfile import read_strings
from wwmit.translate import Usage

REL1, REL2, REL3 = TARGETS


def settings_table() -> bytes:
    return text_table([(16, b"Settings"), (17, "Esci".encode("utf-8"))])


class CliTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.game = root / "game"
        self.work = root / "work"
        self.originals_bytes = {
            REL1: make_file([META, settings_table(), text_table([(32, b"Settings")])], [False, True, True]),
            REL2: make_file([META, settings_table()], [False, True]),
            REL3: make_file([META, text_table([(16, b"Other")])], [False, True]),
        }
        for rel, data in self.originals_bytes.items():
            path = self.game / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    def cli(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([*args, "--game", str(self.game), "--work", str(self.work)])
        return code, out.getvalue(), err.getvalue()

    def _game_snapshot(self) -> dict[str, tuple[bytes, int]]:
        return {
            str(p): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in self.game.rglob("*")
            if p.is_file()
        }

    def _assert_game_original(self) -> None:
        for rel, data in self.originals_bytes.items():
            with self.subTest(rel=rel):
                self.assertEqual((self.game / rel).read_bytes(), data)

    def test_probe_changes_all_ids_with_that_text(self) -> None:
        code, _out, _err = self.cli("probe", "Settings", "Impostazioni ITA")
        self.assertEqual(code, 0)
        expected = {16: "Impostazioni ITA", 17: "Esci", 32: "Impostazioni ITA"}
        self.assertEqual(read_strings((self.game / REL1).read_bytes()), expected)
        self.assertEqual(read_strings((self.game / REL2).read_bytes()), {16: "Impostazioni ITA", 17: "Esci"})
        self.assertEqual((self.game / REL3).read_bytes(), self.originals_bytes[REL3])

    def test_probe_unknown_text_exits_nonzero(self) -> None:
        code, _out, err = self.cli("probe", "Nessuna corrispondenza", "x")
        self.assertEqual(code, 1)
        self.assertIn("non trovato", err)
        self._assert_game_original()
        self.assertFalse((self.work / "built").exists())

    def test_probe_dry_run_leaves_game_untouched(self) -> None:
        before = self._game_snapshot()
        code, _out, _err = self.cli("probe", "Settings", "Impostazioni ITA", "--dry-run")
        self.assertEqual(code, 0)
        self.assertEqual(self._game_snapshot(), before)
        self.assertFalse((self.work / "state.json").exists())

    def test_probe_twice_reads_original_not_patched_file(self) -> None:
        self.assertEqual(self.cli("probe", "Settings", "Impostazioni")[0], 0)
        code, _out, err = self.cli("probe", "Settings", "Opzioni")
        self.assertEqual(code, 0, err)
        self.assertEqual(
            read_strings((self.game / REL1).read_bytes()),
            {16: "Opzioni", 17: "Esci", 32: "Opzioni"},
        )
        self.assertEqual(self.cli("find", "Settings")[0], 0)

    def test_restore_undoes_probe(self) -> None:
        self.assertEqual(self.cli("probe", "Settings", "Impostazioni")[0], 0)
        code, _out, _err = self.cli("restore")
        self.assertEqual(code, 0)
        self._assert_game_original()

    def test_find_lists_files_and_ids(self) -> None:
        code, out, _err = self.cli("find", "Settings")
        self.assertEqual(code, 0)
        self.assertIn(f"{REL1}: 2 id: 16, 32", out)
        self.assertIn(f"{REL2}: 1 id: 16", out)
        self.assertNotIn(REL3, out)

    def test_find_unknown_exits_nonzero(self) -> None:
        code, _out, err = self.cli("find", "Nessuna corrispondenza")
        self.assertEqual(code, 1)
        self.assertIn("non trovato", err)

    def test_parallel_outside_1_to_3_is_refused(self) -> None:
        for value in ("0", "4"):
            with self.subTest(parallel=value):
                with mock.patch("wwmit.__main__.ClaudeCli") as cli_class:
                    code, _out, err = self.cli("translate", "--parallel", value)
                self.assertEqual(code, 1)
                self.assertIn("3", err)
                cli_class.assert_not_called()

    def test_max_usage_above_96_is_refused(self) -> None:
        with mock.patch("wwmit.__main__.ClaudeCli") as cli_class:
            code, _out, err = self.cli("translate", "--max-usage", "97")
        self.assertEqual(code, 1)
        self.assertIn("96", err)
        cli_class.assert_not_called()

    def test_guard_stop_exits_zero_with_window_and_reset(self) -> None:
        glossary = Path(self._tmp.name) / "glossary.csv"
        glossary.write_text("term,italian,source\n", encoding="utf-8")
        self.work.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.work / "wwmit.db", isolation_level=None)) as conn:
            for statement in SCHEMA:
                conn.execute(statement)
            conn.execute("INSERT INTO lines VALUES ('F', '1', 'Hello there friend')")
        with mock.patch("wwmit.__main__.ClaudeCli") as cli_class:
            instance = cli_class.return_value
            instance.usage = Usage()
            instance.usage_report.return_value = USAGE_96
            code, out, _err = self.cli("translate", "--glossary", str(glossary))
            instance.assert_not_called()
        self.assertEqual(code, 0)
        self.assertIn("week (all models)", out)
        self.assertIn("Dec 2, 1am (Europe/Rome)", out)

    def test_extract_prints_counts(self) -> None:
        code, out, _err = self.cli("extract")
        self.assertEqual(code, 0)
        self.assertIn("Sorgenti distinte: 3 (nuove: 3, già tradotte: 0)", out)

    def test_status_prints_counts(self) -> None:
        self.cli("extract")
        code, out, _err = self.cli("status")
        self.assertEqual(code, 0)
        self.assertIn("Tradotte: 0, fallite: 0, in attesa: 3", out)

    def test_build_prints_counts_per_file(self) -> None:
        self.cli("extract")
        with closing(sqlite3.connect(self.work / "wwmit.db", isolation_level=None)) as conn:
            conn.execute("INSERT INTO translations VALUES ('Settings', 'Impostazioni', 'm', 'ok')")
        code, out, _err = self.cli("build")
        self.assertEqual(code, 0)
        # id 16 nel file a priorità più alta è "Other": per la build vale quel testo, non "Settings".
        self.assertIn(f"{REL1}: 1 id sostituiti", out)
        self.assertIn(f"{REL3}: 0 id sostituiti", out)

    def test_install_without_build_is_one_line_error(self) -> None:
        self.cli("extract")
        code, _out, err = self.cli("install")
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("Errore: "))
        self.assertIn("eseguire prima 'build'", err)
        self.assertNotIn("Traceback", err)

    def test_empty_translation_is_refused(self) -> None:
        code, _out, err = self.cli("probe", "Settings", "")
        self.assertEqual(code, 1)
        self.assertIn("vuota", err)
        self._assert_game_original()

    def test_install_error_is_one_line_without_traceback(self) -> None:
        path = self.game / REL1
        os.chmod(path, stat.S_IREAD)
        self.addCleanup(os.chmod, path, stat.S_IREAD | stat.S_IWRITE)
        code, _out, err = self.cli("probe", "Settings", "Impostazioni")
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("Errore: "))
        self.assertEqual(err.count("\n"), 1)
        self.assertNotIn("Traceback", err)
        self._assert_game_original()

    def test_malformed_game_file_is_one_line_error(self) -> None:
        (self.game / REL1).write_bytes(b"non e' un file di mappa")
        code, _out, err = self.cli("find", "Settings")
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("Errore: "))
        self.assertNotIn("Traceback", err)

    def test_console_output_is_utf8_and_never_crashes(self) -> None:
        stream = io.TextIOWrapper(io.BytesIO(), encoding="ascii")
        _make_console_safe(stream)
        stream.write("è ✓")
        stream.flush()
        self.assertEqual(stream.buffer.getvalue(), "è ✓".encode("utf-8"))


if __name__ == "__main__":
    unittest.main()
