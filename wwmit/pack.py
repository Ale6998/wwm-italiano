"""File di traduzione (`traduzione-it.wwmit`): impronta del testo inglese -> traduzione italiana.

Formato: intestazione `WWMITPK1`, poi JSON compresso con zstd: {"version", "created", "entries": {impronta_hex: italiano}}.
Non contiene testi inglesi: l'impronta è i primi 16 byte del SHA-256 del testo.
"""

import contextlib
import hashlib
import io
import json
import os
import sqlite3
import string
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import zstandard

MAGIC = b"WWMITPK1"
FORMAT_VERSION = 1
KEY_BYTES = 16
MAX_PACK_BYTES = 256 * 1024 * 1024  # limite di decompressione: un file gonfiato non riempie la memoria


class PackError(Exception):
    """File di traduzione assente, rovinato o di formato sconosciuto."""


@dataclass(frozen=True)
class Pack:
    created: str
    entries: Mapping[bytes, str]
    game_build: str | None = None  # buildid Steam del gioco tradotto; assente nei file vecchi


def source_key(text: str) -> bytes:
    return hashlib.sha256(text.encode("utf-8")).digest()[:KEY_BYTES]


def _encodable(text: str) -> bool:
    """Vero se il testo si può scrivere in UTF-8 (i surrogati isolati no)."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def load_excluded(path: Path) -> frozenset[bytes]:
    """Legge le impronte da lasciare in inglese: una per riga, le righe vuote e quelle con `#` sono ignorate."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise PackError(f"file delle esclusioni non leggibile: {path}") from error
    keys: set[bytes] = set()
    for number, line in enumerate(lines, start=1):
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        if len(text) != 2 * KEY_BYTES or any(char not in string.hexdigits for char in text):
            raise PackError(f"riga {number} del file delle esclusioni non è un'impronta valida: {path}")
        keys.add(bytes.fromhex(text))
    return frozenset(keys)


def write_pack(
    db_path: Path, out: Path, created: str, game_build: str | None = None, exclude: frozenset[bytes] = frozenset(),
) -> int:
    """Scrive il file con le sole traduzioni `ok`, senza le impronte in `exclude`; restituisce quante voci contiene."""
    with contextlib.closing(sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        rows = conn.execute("SELECT source, italian FROM translations WHERE status = 'ok'").fetchall()
    entries: dict[bytes, str] = {}
    for source, italian in rows:
        if not italian:
            raise PackError("una traduzione ok è vuota: correggere il database prima di creare il file")
        if not _encodable(italian):
            raise PackError("una traduzione ok non è UTF-8 valido: correggere il database prima di creare il file")
        key = source_key(source)
        if key in exclude:
            continue
        if key in entries:
            raise PackError("due testi diversi hanno la stessa impronta")
        entries[key] = italian
    body: dict = {
        "version": FORMAT_VERSION,
        "created": created,
        "entries": {key.hex(): text for key, text in sorted(entries.items())},
    }
    if game_build is not None:
        body["game_build"] = game_build
    data = MAGIC + zstandard.ZstdCompressor().compress(json.dumps(body, ensure_ascii=False).encode("utf-8"))
    tmp = out.with_name(out.name + ".tmp")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_bytes(data)
    os.replace(tmp, out)
    return len(entries)


def _decode(data: object) -> Pack:
    if not isinstance(data, dict) or data.get("version") != FORMAT_VERSION:
        raise PackError("file di traduzione di formato sconosciuto")
    created, raw_entries = data.get("created"), data.get("entries")
    if not isinstance(created, str) or not isinstance(raw_entries, dict):
        raise PackError("file di traduzione di formato sconosciuto")
    game_build = data.get("game_build")
    if game_build is not None and not isinstance(game_build, str):
        raise PackError("file di traduzione rovinato")
    entries: dict[bytes, str] = {}
    for key, italian in raw_entries.items():
        try:
            raw_key = bytes.fromhex(key)
        except ValueError as error:
            raise PackError("file di traduzione rovinato") from error
        if len(raw_key) != KEY_BYTES or not isinstance(italian, str) or not italian or not _encodable(italian):
            raise PackError("file di traduzione rovinato")
        entries[raw_key] = italian
    return Pack(created=created, entries=entries, game_build=game_build)


def _decompress_limited(payload: bytes) -> bytes:
    """Decomprime a blocchi contando i byte: `max_output_size` non basta, zstd si fida della dimensione dichiarata."""
    reader = zstandard.ZstdDecompressor().stream_reader(io.BytesIO(payload))
    out = bytearray()
    while chunk := reader.read(1 << 20):
        out += chunk
        if len(out) > MAX_PACK_BYTES:
            raise PackError("file di traduzione troppo grande")
    return bytes(out)


def read_pack(path: Path) -> Pack:
    """Legge il file di traduzione; con qualunque anomalia solleva PackError e non tocca il gioco."""
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise PackError(f"file di traduzione non trovato: {path}") from error
    if not raw.startswith(MAGIC):
        raise PackError("file di traduzione di formato sconosciuto")
    try:
        data = json.loads(_decompress_limited(raw[len(MAGIC):]).decode("utf-8"))
    except (zstandard.ZstdError, ValueError, RecursionError) as error:
        raise PackError("file di traduzione rovinato") from error
    return _decode(data)
