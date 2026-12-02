"""Estrazione delle frasi del gioco nel database di lavoro work/wwmit.db.

Significato di `lines.source`: il testo effettivo dell'id, cioè quello del file a priorità più alta
che contiene quell'id (priorità = ordine di TARGETS, l'ultimo vince). Una riga per (file, id) è
salvata in ogni file che contiene l'id, sempre con lo stesso testo effettivo. Le righe si salvano
solo se il testo effettivo è traducibile: così una traduzione scritta più tardi va in tutti i file
che mostrano quell'id, e gli id sovrascritti da testi non traducibili non entrano affatto.
"""

import hashlib
import re
from collections.abc import Mapping
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from wwmit.install import TARGETS, TMP_SUFFIX, originals, sha256_file
from wwmit.mapfile import read_strings

DB_NAME = "wwmit.db"
_LATIN_PAIR = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]{2}")
# Identificatore interno: una sola parola ASCII con almeno un `_`, es. func_id, Art_Battlefield.
_IDENTIFIER = re.compile(r"(?=[A-Za-z0-9_]*_)[A-Za-z0-9_]+")
SCHEMA = (
    # Gli id sono interi senza segno a 64 bit: il limite di SQLite (INTEGER con segno) non li contiene, quindi TEXT.
    "CREATE TABLE IF NOT EXISTS lines (file TEXT NOT NULL, id TEXT NOT NULL, source TEXT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS lines_source ON lines (source)",
    "CREATE TABLE IF NOT EXISTS translations ("
    "source TEXT PRIMARY KEY, italian TEXT, model TEXT, status TEXT NOT NULL CHECK (status IN ('ok', 'failed')))",
    "CREATE TABLE IF NOT EXISTS source_hashes (file TEXT PRIMARY KEY, sha256 TEXT NOT NULL)",
)


class ExtractError(Exception):
    """Estrazione rifiutata perché lo stato di lavoro non è coerente."""


@dataclass(frozen=True)
class Counts:
    new: int
    known: int
    total: int


def effective_texts(strings_by_file: Mapping[str, Mapping[int, str]]) -> dict[int, str]:
    """Testo effettivo di ogni id: vince il file più avanti in TARGETS che lo contiene, come nel gioco."""
    effective: dict[int, str] = {}
    for rel in TARGETS:
        if rel in strings_by_file:
            effective.update(strings_by_file[rel])
    return effective


def translatable(text: str) -> bool:
    """Vero se il testo contiene almeno due lettere latine consecutive e non è un identificatore interno."""
    if _IDENTIFIER.fullmatch(text):
        return False
    return _LATIN_PAIR.search(text) is not None


def _check_state(game: Path, work: Path) -> None:
    """Rifiuta l'estrazione se lo stato manca ma una copia di sicurezza non corrisponde al gioco."""
    if (work / "state.json").exists():
        return
    backup_dir = work / "backup"
    if not backup_dir.is_dir():
        return
    backups = [p for p in backup_dir.iterdir() if p.is_file() and not p.name.endswith(TMP_SUFFIX)]
    if not backups:
        return
    current = set()
    for rel in TARGETS:
        path = game.joinpath(*rel.split("/"))
        if path.is_file():
            current.add(sha256_file(path))
    for backup in backups:
        if sha256_file(backup) not in current:
            raise ExtractError(
                "manca il file di stato work/state.json, ma nella copia di sicurezza c'è un originale "
                "che non corrisponde ai file attuali del gioco: non si può sapere quali file sono già tradotti. "
                "Ripristinare work/state.json prima di estrarre."
            )


def _counts(conn: sqlite3.Connection) -> Counts:
    total = conn.execute("SELECT COUNT(DISTINCT source) FROM lines").fetchone()[0]
    new = conn.execute(
        "SELECT COUNT(DISTINCT source) FROM lines WHERE source NOT IN (SELECT source FROM translations)"
    ).fetchone()[0]
    return Counts(new=new, known=total - new, total=total)


def extract(game: Path, work: Path) -> Counts:
    """Ricarica le frasi traducibili dagli originali; le traduzioni già salvate restano intatte.

    Tutto avviene in un'unica transazione: in caso di errore o interruzione resta il contenuto precedente.
    """
    _check_state(game, work)
    work.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(work / DB_NAME, isolation_level=None)
    try:
        conn.execute("BEGIN")
        for statement in SCHEMA:
            conn.execute(statement)
        conn.execute("DELETE FROM lines")
        conn.execute("DELETE FROM source_hashes")
        found = originals(game, work)
        strings_by_file: dict[str, dict[int, str]] = {}
        for rel in TARGETS:
            if rel not in found:
                continue
            data = found[rel].read_bytes()
            conn.execute("INSERT INTO source_hashes VALUES (?, ?)", (rel, hashlib.sha256(data).hexdigest()))
            strings_by_file[rel] = read_strings(data)
        effective = effective_texts(strings_by_file)
        for rel, strings in strings_by_file.items():
            rows = [(rel, str(ident), effective[ident]) for ident in strings if translatable(effective[ident])]
            conn.executemany("INSERT INTO lines VALUES (?, ?, ?)", rows)
        counts = _counts(conn)
        conn.execute("COMMIT")
        return counts
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def original_hashes(db_path: Path) -> dict[str, str]:
    """Restituisce file -> sha256 degli originali letti dall'ultima estrazione."""
    conn = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        return dict(conn.execute("SELECT file, sha256 FROM source_hashes").fetchall())
    finally:
        conn.close()
