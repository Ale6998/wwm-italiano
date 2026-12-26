"""Formato v2 dei file testi di Where Winds Meet (2.5+): container mode 6 con dizionario zstd cifrato a flusso."""
from __future__ import annotations

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import zstandard as zstd

from wwmit.install import TARGETS
from wwmit.mapfile import _text_entries, U32_MAX

BLOCK = struct.Struct("<BII")
MAGIC = 0xDEADBEEF
VERSION = 2
MODE = 6
MIN_KEYSTREAM_BYTES = 65536


def load_keystream(path: Path) -> bytes:
    data = path.read_bytes()
    if len(data) < MIN_KEYSTREAM_BYTES:
        raise ValueError(f"keystream troppo corto: {path} ({len(data)} byte)")
    return data


def backup_name(rel: str) -> str:
    """Nome del file di backup per un percorso relativo del gioco, es. `Package_HD_..._en.orig`."""
    return rel.replace("/", "_") + ".orig"


def backup_path(directory: Path, rel: str) -> Path:
    return directory / backup_name(rel)


class V2:
    """Legge, decodifica e ricostruisce un file testi v2."""

    def __init__(self, rel: str, data: bytes, keystream: bytes):
        self.rel = rel
        self.data = data
        magic, version, mode, self.ds = struct.unpack_from("<4I", data, 0)
        assert (magic, version, mode) == (MAGIC, VERSION, MODE), (hex(magic), version, mode)
        if self.ds > len(keystream):
            raise ValueError(f"keystream troppo corto per il dizionario da {self.ds} byte")
        self.prefix = data[:16 + self.ds]
        self.enc = data[16:16 + self.ds]
        self.plain = bytes(a ^ b for a, b in zip(self.enc, keystream[:self.ds]))
        assert self.plain[:4] == b"\x37\xa4\x30\xec", "dizionario non decifrabile con questo keystream"
        self.dict_id = self.plain[4:8]
        self.zd = zstd.ZstdCompressionDict(self.plain, dict_type=zstd.DICT_TYPE_FULLDICT)
        self.dc = zstd.ZstdDecompressor(dict_data=self.zd)
        q = 16 + self.ds
        self.q = q
        self.count, = struct.unpack_from("<Q", data, q)
        self.ends = struct.unpack_from(f"<{self.count}I", data, q + 8)
        self.table_end = q + 8 + 4 * self.count
        assert self.table_end + self.ends[-1] == len(data), "struttura del file v2 non coerente"

    def raw_blocks(self):
        prev = 0
        for i, end in enumerate(self.ends):
            s = self.table_end + prev
            e = self.table_end + end
            prev = end
            yield i, self.data[s:e]

    def decode(self, block: bytes) -> bytes:
        kind, cs, us = BLOCK.unpack_from(block, 0)
        assert kind == 5, kind
        out = self.dc.decompress(block[9:9 + cs], max_output_size=us)
        assert len(out) == us
        return out

    def encode(self, content: bytes) -> bytes:
        comp = zstd.ZstdCompressor(dict_data=self.zd).compress(content)
        assert comp[5:9] == self.dict_id, (comp[5:9].hex(), self.dict_id.hex())
        return BLOCK.pack(5, len(comp), len(content)) + comp

    def strings(self) -> dict[int, str]:
        res: dict[int, str] = {}
        for i, raw in self.raw_blocks():
            if i == 0:
                continue
            table = self.decode(raw)
            for _pos, ident, text in _text_entries(table):
                res[ident] = text
        return res

    def patch(self, replacements: dict[int, str]) -> bytes:
        out_blocks: list[bytes] = []
        for i, raw in self.raw_blocks():
            if i == 0:
                out_blocks.append(raw)
                continue
            table = bytearray(self.decode(raw))
            touched = False
            for pos, ident, _text in _text_entries(bytes(table)):
                if ident not in replacements:
                    continue
                encoded = replacements[ident].encode("utf-8")
                if not encoded:
                    raise ValueError(f"traduzione vuota per {ident}")
                offset = len(table) - (pos + 8)
                if offset > U32_MAX:
                    raise ValueError("tabella troppo grande")
                table += encoded
                struct.pack_into("<II", table, pos + 8, offset, len(encoded))
                touched = True
            if touched:
                out_blocks.append(self.encode(bytes(table)))
            else:
                out_blocks.append(raw)
        ends = []
        acc = 0
        for b in out_blocks:
            acc += len(b)
            ends.append(acc)
        out = self.prefix + struct.pack("<Q", self.count) + struct.pack(f"<{self.count}I", *ends) + b"".join(out_blocks)
        assert len(out) == 16 + self.ds + 8 + 4 * self.count + acc
        return out


def targets() -> tuple[str, ...]:
    return TARGETS
