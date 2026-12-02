"""Glossario dei termini che devono restare uguali o essere tradotti sempre allo stesso modo."""

import csv
import re
from pathlib import Path

from wwmit.checks import masked

COLUMNS = ["term", "italian", "source"]
# Parole (lettere, cifre, _) e singoli segni: un termine è una sequenza di questi token,
# quindi "Yi" non trova "Yield" e "Kaifeng" trova "Kaifeng." (confine di parola).
_TOKEN = re.compile(r"\w+|[^\w\s]")


def load(path: Path) -> dict[str, str]:
    """Legge il CSV (term,italian,source) e restituisce termine -> traduzione.

    Una traduzione vuota vuol dire che il termine resta in inglese. Termini duplicati o vuoti,
    intestazione sbagliata e righe con colonne in più o in meno sono errori.
    """
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        try:
            header = next(reader)
        except StopIteration:
            raise ValueError("glossario vuoto: manca l'intestazione term,italian,source") from None
        if [name.strip() for name in header] != COLUMNS:
            raise ValueError(
                f"intestazione non valida alla riga {reader.line_num}: attese le colonne term,italian,source"
            )
        glossary: dict[str, str] = {}
        first_line: dict[str, int] = {}
        for row in reader:
            line = reader.line_num
            if not any(cell.strip() for cell in row):
                continue
            if len(row) != len(COLUMNS):
                raise ValueError(f"riga {line}: attese 3 colonne, trovate {len(row)}")
            term, italian = row[0].strip(), row[1].strip()
            if not term:
                raise ValueError(f"riga {line}: termine vuoto")
            if term in glossary:
                raise ValueError(f"riga {line}: termine duplicato '{term}' (già alla riga {first_line[term]})")
            glossary[term] = italian
            first_line[term] = line
    return glossary


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text)


def relevant(glossary: dict[str, str], texts: list[str]) -> dict[str, str]:
    """Restituisce i termini del glossario che compaiono come parole intere in almeno un testo.

    Il confronto è sensibile alle maiuscole e ignora i codici di markup. Il costo cresce con il numero
    di parole dei testi moltiplicato per la lunghezza (in parole) del termine più lungo, non con il
    numero di termini del glossario.
    """
    index: dict[tuple[str, ...], list[str]] = {}
    for term in glossary:
        key = tuple(_tokens(term))
        if key:
            index.setdefault(key, []).append(term)
    if not index:
        return {}
    longest = max(len(key) for key in index)
    starts = {key[0] for key in index}
    found: set[str] = set()
    for text in texts:
        words = _tokens(masked(text))
        for position, word in enumerate(words):
            if word not in starts:
                continue
            for length in range(1, min(longest, len(words) - position) + 1):
                for term in index.get(tuple(words[position:position + length]), ()):
                    found.add(term)
    return {term: glossary[term] for term in found}
