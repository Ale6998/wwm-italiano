import hashlib
import sqlite3
import tempfile
from contextlib import closing
import unittest
from pathlib import Path
from unittest import mock

from test_mapfile import META, make_file, text_table
from wwmit import db
from wwmit.db import Counts, ExtractError, extract, original_hashes, translatable
from wwmit.install import TARGETS, install, restore
from wwmit.mapfile import FormatError, patch, read_strings

REL1, REL2, REL3 = TARGETS


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class TranslatableTest(unittest.TestCase):
    def test_translatable(self) -> None:
        self.assertFalse(translatable("12 %"))
        self.assertFalse(translatable(""))
        self.assertFalse(translatable("中文"))
        self.assertTrue(translatable("OK"))
        self.assertTrue(translatable("è sera"))

    def test_single_internal_identifier_is_not_translatable(self) -> None:
        self.assertFalse(translatable("func_id"))
        self.assertFalse(translatable("Art_Battlefield"))
        self.assertFalse(translatable("tag_text"))
        self.assertTrue(translatable("snake_case in a sentence"))


class ExtractTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.game = root / "game"
        self.work = root / "work"
        self.built = root / "built"
        self.originals_bytes = {
            REL1: make_file(
                [META, text_table([(16, b"Settings"), (17, b"Esci"), (18, b"12 %")]), text_table([(32, b"Esci")])],
                [False, True, True],
            ),
            REL2: make_file([META, text_table([(16, b"Settings"), (40, b"Esci")])], [False, True]),
            REL3: make_file([META, text_table([(7, b"\xff\x00")])], [False, True]),
        }
        for rel, data in self.originals_bytes.items():
            path = self.game / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    def _query(self, sql: str, params: tuple = ()) -> list[tuple]:
        with closing(sqlite3.connect(self.work / "wwmit.db")) as conn:
            return conn.execute(sql, params).fetchall()

    def _lines(self) -> list[tuple[str, int, str]]:
        return self._query("SELECT file, id, source FROM lines ORDER BY file, id, source")

    def _translate(self, source: str, italian: str) -> None:
        with closing(sqlite3.connect(self.work / "wwmit.db")) as conn:
            with conn:
                conn.execute("INSERT INTO translations VALUES (?, ?, 'm', 'ok')", (source, italian))

    def _install_translated(self) -> None:
        expected = {}
        for rel, data in self.originals_bytes.items():
            expected[rel] = sha(data)
            target = self.built / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(patch(data, {16: "Impostazioni"}))
        install(self.game, self.work, self.built, expected, False)

    def test_counts_distinct_translatable_sources(self) -> None:
        self.assertEqual(extract(self.game, self.work), Counts(new=2, known=0, total=2))
        self.assertEqual(
            self._lines(),
            [
                (REL1, "16", "Settings"),
                (REL1, "17", "Esci"),
                (REL1, "32", "Esci"),
                (REL2, "16", "Settings"),
                (REL2, "40", "Esci"),
            ],
        )

    def _write(self, rel: str, entries: list[tuple[int, bytes]]) -> None:
        (self.game / rel).write_bytes(make_file([META, text_table(entries)], [False, True]))

    def test_higher_priority_file_overrides_source(self) -> None:
        self._write(REL1, [(16, b"Settings"), (17, b"Esci")])
        self._write(REL2, [(16, b"Options")])
        self._write(REL3, [(16, b"Preferences")])
        self.assertEqual(extract(self.game, self.work), Counts(new=2, known=0, total=2))
        self.assertCountEqual(
            self._lines(),
            [
                (REL1, "16", "Preferences"),
                (REL1, "17", "Esci"),
                (REL2, "16", "Preferences"),
                (REL3, "16", "Preferences"),
            ],
        )

    def test_non_translatable_override_drops_id(self) -> None:
        self._write(REL1, [(16, b"Settings"), (17, b"Esci")])
        self._write(REL2, [(16, b"Settings")])
        self._write(REL3, [(16, "12 %".encode("utf-8"))])
        self.assertEqual(extract(self.game, self.work), Counts(new=1, known=0, total=1))
        self.assertCountEqual(self._lines(), [(REL1, "17", "Esci")])

    def test_large_unsigned_ids_are_kept_exactly(self) -> None:
        big = 18169039804167322012  # oltre il limite signed a 64 bit di SQLite
        (self.game / REL2).write_bytes(make_file([META, text_table([(big, b"Esci")])], [False, True]))
        extract(self.game, self.work)
        self.assertEqual(self._query("SELECT id FROM lines WHERE file = ?", (REL2,)), [(str(big),)])

    def test_extract_twice_keeps_translations(self) -> None:
        extract(self.game, self.work)
        self._translate("Settings", "Impostazioni")
        self.assertEqual(extract(self.game, self.work), Counts(new=1, known=1, total=2))
        self.assertEqual(
            self._query("SELECT source, italian, model, status FROM translations"),
            [("Settings", "Impostazioni", "m", "ok")],
        )

    def test_extract_reads_backup_when_game_is_translated(self) -> None:
        first = extract(self.game, self.work)
        self._install_translated()
        self.assertNotEqual((self.game / REL1).read_bytes(), self.originals_bytes[REL1])
        self.assertEqual(extract(self.game, self.work), first)
        self.assertEqual(read_strings(self.originals_bytes[REL2])[16], "Settings")
        self.assertEqual(original_hashes(self.work / "wwmit.db")[REL1], sha(self.originals_bytes[REL1]))

    def test_extract_after_update_counts_only_new_lines(self) -> None:
        extract(self.game, self.work)
        self._translate("Settings", "Impostazioni")
        self._translate("Esci", "Esci ITA")
        (self.game / REL1).write_bytes(
            make_file(
                [META, text_table([(16, b"Settings"), (17, b"Esci"), (19, b"New label")]), text_table([(32, b"Esci")])],
                [False, True, True],
            )
        )
        self.assertEqual(extract(self.game, self.work), Counts(new=1, known=2, total=3))

    def test_extract_refuses_when_state_file_is_missing(self) -> None:
        self._install_translated()
        (self.work / "state.json").unlink()
        with self.assertRaisesRegex(ExtractError, "state.json"):
            extract(self.game, self.work)

    def test_leftover_backup_equal_to_game_does_not_refuse(self) -> None:
        self._install_translated()
        restore(self.game, self.work)
        (self.work / "state.json").unlink()
        self.assertEqual(extract(self.game, self.work), Counts(new=2, known=0, total=2))

    def test_original_hashes_are_of_the_parsed_bytes(self) -> None:
        extract(self.game, self.work)
        self.assertEqual(
            original_hashes(self.work / "wwmit.db"),
            {rel: sha(data) for rel, data in self.originals_bytes.items()},
        )

    def test_failed_extract_keeps_previous_lines(self) -> None:
        extract(self.game, self.work)
        before = self._lines()
        (self.game / REL1).write_bytes(
            make_file([META, text_table([(16, b"Settings"), (19, b"New label")])], [False, True])
        )
        (self.game / REL2).write_bytes(b"non e' una mappa")
        with self.assertRaises(FormatError):
            extract(self.game, self.work)
        self.assertEqual(self._lines(), before)

    def test_ctrl_c_keeps_previous_lines(self) -> None:
        extract(self.game, self.work)
        before = self._lines()
        (self.game / REL1).write_bytes(
            make_file([META, text_table([(16, b"Settings"), (19, b"New label")])], [False, True])
        )
        calls: list[int] = []
        real = read_strings

        def interrupt_second(data: bytes) -> dict[int, str]:
            calls.append(1)
            if len(calls) == 2:
                raise KeyboardInterrupt
            return real(data)

        with mock.patch.object(db, "read_strings", side_effect=interrupt_second):
            with self.assertRaises(KeyboardInterrupt):
                extract(self.game, self.work)
        self.assertEqual(self._lines(), before)


if __name__ == "__main__":
    unittest.main()
