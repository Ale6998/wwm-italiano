import unittest

from wwmit.checks import BLOCKING, check, tokens

# (originale, traduzione corretta, traduzione sbagliata, codice atteso) per riga di docs/segnaposto.md
PLACEHOLDER_ROWS = [
    ("<TEXT font_size='64' color='#fdc79f'>Hello</TEXT>",
     "<TEXT font_size='64' color='#fdc79f'>Ciao</TEXT>",
     "<TEXT font_size='48' color='#fdc79f'>Ciao</TEXT>", "tokens"),
    ("<IMAGE id='icon1'></IMAGE>", "<IMAGE id='icon1'></IMAGE>", "<IMAGE id='icon2'></IMAGE>", "tokens"),
    ("<Physical Defense|780|#C|17>", "<Difesa fisica|780|#C|17>", "<Difesa fisica|780|#C|18>", "tokens"),
    ("<Bamboocut DMG Bonus 780|#C|163>", "<Bonus danno Bamboocut 780|#C|163>",
     "<Bonus danno Bamboocut 790|#C|163>", "tokens"),
    ("<Fleet Master>", "<Capo flotta>", "Capo flotta", "tokens"),
    ("<%s - Boat Owner>", "<%s - Proprietario barca>", "%s - Proprietario barca>", "tokens"),
    ("Guild EXP reaches {}", "EXP della gilda raggiunge {}", "EXP della gilda raggiunge", "tokens"),
    ("Rate {0:.1%}", "Tasso {0:.1%}", "Tasso {0:.2%}", "tokens"),
    ("Visit {Node Name}", "Visita {Node Name}", "Visita {Nodo}", "tokens"),
    ("Damage %.2f%%", "Danno %.2f%%", "Danno %.1f%%", "tokens"),
    ("Lv %02d", "Liv. %02d", "Liv. %2d", "tokens"),
    ("%s has %d", "%s ha %d", "%s ha", "tokens"),
    ("#YMartial art", "#YArte marziale", "Arte marziale", "tokens"),
    ("Color #8c5823 text", "Colore #8c5823 testo", "Colore #000000 testo", "tokens"),
    ("Cost $T(7005) gold", "Costo $T(7005) oro", "Costo $T(7006) oro", "tokens"),
    ("Steady $STEADY_CRI:.0f$ now", "Stabile $STEADY_CRI:.0f$ ora", "Stabile $STEADY_CRI:.1f$ ora", "tokens"),
    ("Press $E to talk", "Premi $E per parlare", "Premi E per parlare", "tokens"),
    ("Ends @t[2026-12-31T05:00:00,type_noLocal] today", "Finisce @t[2026-12-31T05:00:00,type_noLocal] oggi",
     "Finisce 31 dicembre oggi", "tokens"),
    ("[H] Health", "[H] Salute", "H Salute", "tokens"),
    ("Say \\\"hi\\\"", "Dici \\\"ciao\\\"", "Dici \"ciao\"", "tokens"),
    ("Line\\nNext", "Riga\\nSuccessiva", "Riga Successiva", "tokens"),
    ("A\tB", "Uno\tDue", "Uno Due", "newlines"),
    ("a\nb", "Una\nriga", "Una riga", "newlines"),
    ("Hit $link#Y%s#E^50224^$ now", "Colpo $link#Y%s#E^50224^$ ora", "Colpo $link#Y%s#E^50225^$ ora", "tokens"),
    ("Cost -1|Built with w", "Costo -1|Costruito con", "Costo -1 Costruito con", "tokens"),
    ("Value {{0}} here", "Valore {{0}} qui", "Valore {0} qui", "tokens"),
    ("Look \\T here", "Guarda \\T qui", "Guarda T qui", "tokens"),
]


class CheckTest(unittest.TestCase):
    def test_empty_code(self) -> None:
        self.assertEqual(check("Hello world", " ", []), ["empty"])

    def test_tokens_code(self) -> None:
        self.assertEqual(check("Hi <Fleet Master>", "Ciao Capo flotta", []), ["tokens"])

    def test_newlines_code(self) -> None:
        self.assertEqual(check("a\nb", "a b", []), ["newlines"])

    def test_cjk_code(self) -> None:
        self.assertEqual(check("Hello", "Ciao 你好", []), ["cjk"])

    def test_glossary_code(self) -> None:
        self.assertEqual(check("Go to Kaifeng", "Vai a Pechino", ["Kaifeng"]), ["glossary"])

    def test_untranslated_code(self) -> None:
        self.assertEqual(check("Hello there my friend", "Hello there my friend", []), ["untranslated"])

    def test_length_code(self) -> None:
        self.assertEqual(check("Ok", "Questo è un testo molto lungo", []), ["length"])

    def test_glossary_term_kept(self) -> None:
        self.assertEqual(check("Go to Kaifeng", "Vai a Kaifeng", ["Kaifeng"]), [])

    def test_percent_sign_is_not_a_placeholder(self) -> None:
        self.assertEqual(check("5% damage", "5% di danni", []), [])

    def test_link_label_starting_with_capitals_is_not_a_tag(self) -> None:
        self.assertEqual(check("<Max HP|780|#C|13>", "<PV Massimi|780|#C|13>", []), [])

    def test_blocking_is_all_codes_but_length(self) -> None:
        self.assertEqual(BLOCKING, frozenset({"empty", "tokens", "newlines", "cjk", "glossary", "untranslated"}))

    def test_each_placeholder_row_preserved_and_broken(self) -> None:
        for source, good, bad, code in PLACEHOLDER_ROWS:
            with self.subTest(source=source):
                self.assertEqual(check(source, good, []), [])
                self.assertIn(code, check(source, bad, []))

    def test_unicode_placeholder_in_braces_is_kept(self) -> None:
        self.assertEqual(check("Zone {区域1}", "Zona {区域1}", []), [])
        self.assertIn("tokens", check("Zone {区域1}", "Zona {区域2}", []))

    def test_dollar_code_followed_by_single_uppercase_word(self) -> None:
        self.assertEqual(
            check("$SThe sun burns.$EA two-stage combo.", "$SIl sole brucia.$EUna combo a due fasi.", []),
            [],
        )
        self.assertEqual(
            check("$SThe winds blow.$E Can cast.", "$SI venti soffiano.$E Può lanciare.", []),
            [],
        )
        self.assertIn("tokens", check("$SThe winds blow.$E", "$SI venti soffiano.", []))

    def test_percent_followed_by_color_end_is_not_printf(self) -> None:
        self.assertEqual(tokens("Deals #Y15%#E damage."), ["#Y", "#E"])
        self.assertEqual(
            check("Grants #Y15% damage#E.", "Concede danni del #Y15%#E.", []),
            [],
        )
        self.assertIn("tokens", check("Deals #Y15%#E damage.", "Infligge #Y15% di danni.", []))

    def test_color_end_followed_by_hex_like_word_is_not_hex_color(self) -> None:
        self.assertEqual(
            check("#8c5823Food: #EAffects journey", "#8c5823Cibo: #EInfluisce sul viaggio", []),
            [],
        )
        self.assertEqual(
            check("#YSkill#Eeffect active", "#YAbilità#Eeffetto attivo", []),
            [],
        )
        self.assertEqual(
            check("#FFFFFFRewards", "#FFFFFFRicompense", []),
            [],
        )
        self.assertIn("tokens", check("#8c5823Food: #EAffects journey", "#8c5823Cibo: Influisce sul viaggio", []))


if __name__ == "__main__":
    unittest.main()
