import tempfile
import unittest
from pathlib import Path

from wwmit.glossary import load, relevant

HEADER = "term,italian,source\n"


class LoadTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "glossary.csv"

    def _write(self, text: str, encoding: str = "utf-8") -> Path:
        self.path.write_text(text, encoding=encoding)
        return self.path

    def test_load_reads_terms_and_keeps_empty_italian(self) -> None:
        path = self._write(HEADER + "Kaifeng,Kaifeng,wiki\nFleet Master,,\n")
        self.assertEqual(load(path), {"Kaifeng": "Kaifeng", "Fleet Master": ""})

    def test_load_tolerates_bom(self) -> None:
        path = self._write(HEADER + "Kaifeng,Kaifeng,wiki\n", encoding="utf-8-sig")
        self.assertEqual(load(path), {"Kaifeng": "Kaifeng"})

    def test_duplicate_term_raises_with_line_number(self) -> None:
        path = self._write(HEADER + "Kaifeng,Kaifeng,wiki\nYi,Yi,wiki\nKaifeng,Kaifeng,wiki\n")
        with self.assertRaisesRegex(ValueError, "riga 4.*Kaifeng"):
            load(path)

    def test_empty_term_raises_with_line_number(self) -> None:
        path = self._write(HEADER + "Kaifeng,Kaifeng,wiki\n,Ciao,wiki\n")
        with self.assertRaisesRegex(ValueError, "riga 3"):
            load(path)

    def test_wrong_header_raises(self) -> None:
        path = self._write("name,it\nKaifeng,Kaifeng\n")
        with self.assertRaisesRegex(ValueError, "intestazione"):
            load(path)

    def test_wrong_column_count_raises_with_line_number(self) -> None:
        path = self._write(HEADER + "Kaifeng,Kaifeng\n")
        with self.assertRaisesRegex(ValueError, "riga 2"):
            load(path)


class RelevantTest(unittest.TestCase):
    def test_finds_whole_word_only(self) -> None:
        self.assertEqual(relevant({"Kaifeng": "Kaifeng", "Yi": "Yi"}, ["to Kaifeng."]), {"Kaifeng": "Kaifeng"})
        self.assertEqual(relevant({"Yi": "Yi"}, ["Yield"]), {})

    def test_is_case_sensitive(self) -> None:
        self.assertEqual(relevant({"Kaifeng": "Kaifeng"}, ["kaifeng"]), {})

    def test_multi_word_term(self) -> None:
        glossary = {"Fleet Master": "Capo flotta"}
        self.assertEqual(relevant(glossary, ["Ask the Fleet Master."]), glossary)
        self.assertEqual(relevant(glossary, ["Fleet"]), {})

    def test_markup_codes_are_ignored(self) -> None:
        self.assertEqual(relevant({"C": "C"}, ["Level #C"]), {})
        self.assertEqual(relevant({"TEXT": "TESTO"}, ["<TEXT font_size='64'>Hi</TEXT>"]), {})

    def test_visible_label_of_link_is_found(self) -> None:
        self.assertEqual(
            relevant({"Physical Defense": "Difesa fisica"}, ["<Physical Defense|780|#C|17>"]),
            {"Physical Defense": "Difesa fisica"},
        )

    def test_empty_italian_is_returned(self) -> None:
        self.assertEqual(relevant({"Kaifeng": ""}, ["Kaifeng"]), {"Kaifeng": ""})

    def test_term_found_in_any_text(self) -> None:
        self.assertEqual(
            relevant({"Kaifeng": "K", "Nanjing": "N"}, ["a", "to Nanjing"]),
            {"Nanjing": "N"},
        )

    def test_empty_inputs(self) -> None:
        self.assertEqual(relevant({}, ["x"]), {})
        self.assertEqual(relevant({"A": "a"}, []), {})


if __name__ == "__main__":
    unittest.main()
