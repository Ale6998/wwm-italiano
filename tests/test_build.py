import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from test_mapfile import META, make_file, text_table
from wwmit.build import BuildError, build, checked_expectations
from wwmit.db import Counts, extract
from wwmit.install import TARGETS, install
from wwmit.mapfile import read_strings

REL1, REL2, REL3 = TARGETS


class BuildTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.game = root / "game"
        self.work = root / "work"
        self.originals_bytes = {
            REL1: make_file(
                [META, text_table([(16, b"Settings"), (17, b"Esci"), (18, b"Ready")]), text_table([(32, b"Esci")])],
                [False, True, True],
            ),
            REL2: make_file([META, text_table([(16, b"Settings"), (40, b"Esci")])], [False, True]),
            REL3: make_file([META, text_table([(7, b"\xff\x00")])], [False, True]),
        }
        self._write_game(self.originals_bytes)
        extract(self.game, self.work)

    def _write_game(self, files: dict[str, bytes]) -> None:
        for rel, data in files.items():
            path = self.game / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    def _translate(self, source: str, italian: str, status: str = "ok") -> None:
        with closing(sqlite3.connect(self.work / "wwmit.db")) as conn:
            with conn:
                conn.execute("INSERT INTO translations VALUES (?, ?, 'm', ?)", (source, italian, status))

    def test_build_translates_ok_lines_only(self) -> None:
        self._translate("Settings", "Impostazioni")
        self._translate("Esci", "Uscita", status="failed")
        built = build(self.game, self.work)
        self.assertEqual(built, self.work / "built")
        self.assertEqual(
            read_strings((built / REL1).read_bytes()),
            {16: "Impostazioni", 17: "Esci", 18: "Ready", 32: "Esci"},
        )
        self.assertEqual(read_strings((built / REL2).read_bytes()), {16: "Impostazioni", 40: "Esci"})
        self.assertEqual((built / REL3).read_bytes(), self.originals_bytes[REL3])
        self.assertEqual((self.game / REL1).read_bytes(), self.originals_bytes[REL1])

    def test_update_flow(self) -> None:
        self._translate("Settings", "Impostazioni")
        self._translate("Esci", "Uscita")
        self._translate("Ready", "Pronto")
        build(self.game, self.work)
        install(self.game, self.work, self.work / "built", checked_expectations(self.work), False)
        self.assertEqual(read_strings((self.game / REL1).read_bytes())[16], "Impostazioni")

        # Steam aggiorna il gioco: ripristina gli originali e aggiunge un testo nuovo.
        new_rel1 = make_file(
            [META, text_table([(16, b"Settings"), (17, b"Esci"), (18, b"Ready"), (19, b"New label")]),
             text_table([(32, b"Esci")])],
            [False, True, True],
        )
        self._write_game({REL1: new_rel1, REL2: self.originals_bytes[REL2]})
        self.assertEqual(extract(self.game, self.work), Counts(new=1, known=3, total=4))

        self._translate("New label", "Nuova etichetta")
        build(self.game, self.work)
        install(self.game, self.work, self.work / "built", checked_expectations(self.work), False)
        self.assertEqual(
            read_strings((self.game / REL1).read_bytes()),
            {16: "Impostazioni", 17: "Uscita", 18: "Pronto", 19: "Nuova etichetta", 32: "Uscita"},
        )

    def test_build_refused_when_original_changed(self) -> None:
        self._write_game({REL1: make_file([META, text_table([(16, b"Changed")])], [False, True])})
        with self.assertRaisesRegex(BuildError, "rifare l'estrazione"):
            build(self.game, self.work)
        self.assertFalse((self.work / "built").exists())
        self.assertFalse((self.work / "built.new").exists())

    def test_build_refused_when_original_missing(self) -> None:
        (self.game / REL2).unlink()
        with self.assertRaisesRegex(BuildError, "rifare l'estrazione"):
            build(self.game, self.work)
        self.assertFalse((self.work / "built").exists())

    def test_install_without_build_is_refused(self) -> None:
        with self.assertRaisesRegex(BuildError, "eseguire prima 'build'"):
            checked_expectations(self.work)

    def test_install_with_translation_added_after_build_is_refused(self) -> None:
        self._translate("Settings", "Impostazioni")
        build(self.game, self.work)
        self._translate("Esci", "Uscita")
        with self.assertRaisesRegex(BuildError, "eseguire di nuovo 'build'"):
            checked_expectations(self.work)

    def test_install_after_new_extraction_is_refused(self) -> None:
        self._translate("Settings", "Impostazioni")
        build(self.game, self.work)
        self._write_game({REL1: make_file([META, text_table([(16, b"Settings"), (19, b"New")])], [False, True])})
        extract(self.game, self.work)
        with self.assertRaisesRegex(BuildError, "eseguire di nuovo 'build'"):
            checked_expectations(self.work)


if __name__ == "__main__":
    unittest.main()
