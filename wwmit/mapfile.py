"""Lettura e scrittura dei file di mappa testi di Where Winds Meet."""

import struct

import zstandard

MAGIC = 0xDEADBEEF
COMP_RAW = 0
COMP_ZSTD = 4
HEADER = struct.Struct("<III")
BLOCK = struct.Struct("<BII")
TABLE_HEADER = struct.Struct("<QQQ")
ENTRY = struct.Struct("<QII")
U32_MAX = 0xFFFFFFFF


class FormatError(Exception):
    """File di mappa non valido o troncato."""


def _layout(data: bytes) -> tuple[int, list[tuple[int, int]]]:
    """Restituisce versione e (inizio, fine) di ogni blocco nel file."""
    if len(data) < HEADER.size:
        raise FormatError("file troncato: intestazione incompleta")
    magic, version, count = HEADER.unpack_from(data, 0)
    if magic != MAGIC:
        raise FormatError("magic non valido: non è un file di mappa")
    index_end = HEADER.size + 4 * (count + 1)
    if index_end > len(data):
        raise FormatError("file troncato: indice dei blocchi incompleto")
    offsets = struct.unpack_from(f"<{count + 1}I", data, HEADER.size)
    bounds = []
    for i in range(count):
        start = index_end + offsets[i]
        end = index_end + offsets[i + 1]
        if end < start or end > len(data):
            raise FormatError(f"blocco {i}: offset fuori dal file")
        bounds.append((start, end))
    return version, bounds


def _decode_block(data: bytes, start: int, end: int, index: int) -> bytes:
    """Restituisce il contenuto decompresso del blocco indicato."""
    if end - start < BLOCK.size:
        raise FormatError(f"blocco {index}: intestazione troncata")
    kind, clen, olen = BLOCK.unpack_from(data, start)
    payload_start = start + BLOCK.size
    payload_end = payload_start + clen
    if payload_end > end:
        raise FormatError(f"blocco {index}: dati oltre la fine del blocco")
    payload = data[payload_start:payload_end]
    if kind == COMP_RAW:
        content = payload
    elif kind == COMP_ZSTD:
        try:
            content = zstandard.ZstdDecompressor().decompress(payload, max_output_size=olen)
        except zstandard.ZstdError as error:
            raise FormatError(f"blocco {index}: zstd non valido ({error})") from error
    else:
        raise FormatError(f"blocco {index}: tipo di compressione sconosciuto {kind}")
    if len(content) != olen:
        raise FormatError(f"blocco {index}: lunghezza decompressa diversa da quella attesa")
    return content


def _tables(data: bytes) -> list[bytes]:
    """Restituisce il contenuto decompresso di tutti i blocchi."""
    _version, bounds = _layout(data)
    return [_decode_block(data, start, end, i) for i, (start, end) in enumerate(bounds)]


def _text_entries(table: bytes) -> list[tuple[int, int, str]]:
    """Restituisce (posizione voce, id, testo) delle voci di testo di una tabella.

    Sono escluse le voci inutilizzate (id 0 o lunghezza 0), i valori che iniziano
    con 0xFF (non testo) e i valori che non sono UTF-8 valido.
    """
    if len(table) < TABLE_HEADER.size:
        raise FormatError("tabella troncata: intestazione incompleta")
    count, _values, _stamp = TABLE_HEADER.unpack_from(table, 0)
    entries_start = TABLE_HEADER.size + max(count + 17, 24)
    if entries_start + ENTRY.size * count > len(table):
        raise FormatError("tabella troncata: voci incomplete")
    found = []
    for i in range(count):
        pos = entries_start + ENTRY.size * i
        ident, offset, length = ENTRY.unpack_from(table, pos)
        if ident == 0 or length == 0:
            continue
        value_start = pos + 8 + offset
        value_end = value_start + length
        if value_end > len(table):
            raise FormatError(f"voce {ident}: valore fuori dalla tabella")
        value = table[value_start:value_end]
        if value[0] == 0xFF:
            continue
        try:
            text = value.decode("utf-8")
        except UnicodeDecodeError:
            continue
        found.append((pos, ident, text))
    return found


def read_strings(data: bytes) -> dict[int, str]:
    """Restituisce id -> testo di tutte le tabelle di testo (la tabella 0 è saltata)."""
    result: dict[int, str] = {}
    for table in _tables(data)[1:]:
        for _pos, ident, text in _text_entries(table):
            result[ident] = text
    return result


def _encode_block(content: bytes) -> bytes:
    compressed = zstandard.ZstdCompressor().compress(content)
    return BLOCK.pack(COMP_ZSTD, len(compressed), len(content)) + compressed


def patch(data: bytes, new: dict[int, str]) -> bytes:
    """Restituisce il file con i testi di `new` sostituiti in ogni tabella in cui compaiono.

    Il nuovo UTF-8 viene accodato in fondo alla tabella e la voce punta a lui.
    Le tabelle non toccate vengono copiate byte per byte.
    """
    version, bounds = _layout(data)
    tables = [_decode_block(data, s, e, i) for i, (s, e) in enumerate(bounds)]
    changed: dict[int, bytes] = {}
    for index in range(1, len(tables)):
        table = bytearray(tables[index])
        touched = False
        for pos, ident, _text in _text_entries(tables[index]):
            if ident not in new:
                continue
            encoded = new[ident].encode("utf-8")
            if not encoded:
                raise ValueError(f"traduzione vuota per l'id {ident}")
            offset = len(table) - (pos + 8)
            if offset > U32_MAX:
                raise FormatError("tabella troppo grande per gli offset a 32 bit")
            table += encoded
            struct.pack_into("<II", table, pos + 8, offset, len(encoded))
            touched = True
        if touched:
            changed[index] = bytes(table)
    if not changed:
        return data
    blocks = [
        _encode_block(changed[i]) if i in changed else data[s:e]
        for i, (s, e) in enumerate(bounds)
    ]
    return _assemble(version, blocks)


def _assemble(version: int, blocks: list[bytes]) -> bytes:
    offsets = [0]
    for block in blocks:
        offsets.append(offsets[-1] + len(block))
    header = HEADER.pack(MAGIC, version, len(blocks))
    index = struct.pack(f"<{len(offsets)}I", *offsets)
    return header + index + b"".join(blocks)
