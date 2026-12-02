import struct
import unittest

import zstandard

from wwmit.mapfile import FormatError, patch, read_strings

MAGIC = 0xDEADBEEF
META = b"metadati-da-non-toccare" * 3


def text_table(entries):
    """Costruisce una tabella di testo da una lista di (id, valore_bytes)."""
    count = len(entries)
    index_size = max(count + 17, 24)
    entries_start = 24 + index_size
    values_start = entries_start + 16 * count
    rows = bytearray()
    values = bytearray()
    for i, (ident, value) in enumerate(entries):
        entry_pos = entries_start + 16 * i
        value_pos = values_start + len(values)
        rows += struct.pack("<QII", ident, value_pos - (entry_pos + 8), len(value))
        values += value
    header = struct.pack("<QQQ", count, count, 0)
    return header + bytes(index_size) + bytes(rows) + bytes(values)


def make_file(tables, zstd_flags):
    """Costruisce un file di mappa con i blocchi indicati (zstd o grezzi)."""
    blocks = []
    for raw, use_zstd in zip(tables, zstd_flags):
        if use_zstd:
            payload = zstandard.ZstdCompressor().compress(raw)
            blocks.append(struct.pack("<BII", 4, len(payload), len(raw)) + payload)
        else:
            blocks.append(struct.pack("<BII", 0, len(raw), len(raw)) + raw)
    offsets = [0]
    for block in blocks:
        offsets.append(offsets[-1] + len(block))
    header = struct.pack("<III", MAGIC, 1, len(tables))
    return header + struct.pack(f"<{len(offsets)}I", *offsets) + b"".join(blocks)


def sample_file():
    text1 = text_table([
        (16, b"Hello"),
        (17, "è sera".encode("utf-8")),
        (18, b"\xff\x01\x02"),
        (19, b""),
    ])
    text2 = text_table([(32, b"Bye")])
    return make_file([META, text1, text2], [False, True, True])


def block_bounds(data):
    n = struct.unpack_from("<III", data, 0)[2]
    index_end = 12 + 4 * (n + 1)
    offsets = struct.unpack_from(f"<{n + 1}I", data, 12)
    return [(index_end + offsets[i], index_end + offsets[i + 1]) for i in range(n)]


def blocks_of(data):
    return [data[start:end] for start, end in block_bounds(data)]


def tables_of(data):
    tables = []
    for start, _end in block_bounds(data):
        kind, clen, olen = struct.unpack_from("<BII", data, start)
        payload = data[start + 9:start + 9 + clen]
        if kind == 4:
            payload = zstandard.ZstdDecompressor().decompress(payload, max_output_size=olen)
        tables.append(payload)
    return tables


class ReadStringsTest(unittest.TestCase):
    def test_reads_text_entries_only(self):
        self.assertEqual(
            read_strings(sample_file()),
            {16: "Hello", 17: "è sera", 32: "Bye"},
        )

    def test_bad_magic_raises(self):
        data = bytearray(sample_file())
        data[0] ^= 0xFF
        with self.assertRaises(FormatError):
            read_strings(bytes(data))

    def test_every_truncation_raises(self):
        data = sample_file()
        for cut in range(len(data)):
            with self.subTest(cut=cut):
                with self.assertRaises(FormatError):
                    read_strings(data[:cut])

    def test_unknown_compression_type_raises(self):
        data = bytearray(sample_file())
        start, _end = block_bounds(data)[1]
        data[start] = 7
        with self.assertRaises(FormatError):
            read_strings(bytes(data))

    def test_corrupt_zstd_raises(self):
        data = bytearray(sample_file())
        start, _end = block_bounds(data)[1]
        data[start + 9:start + 13] = b"\x00\x00\x00\x00"
        with self.assertRaises(FormatError):
            read_strings(bytes(data))

    def test_value_offset_out_of_range_raises(self):
        table = bytearray(text_table([(16, b"Hello")]))
        struct.pack_into("<I", table, 24 + 24 + 8, 0xFFFFFF00)
        with self.assertRaises(FormatError):
            read_strings(make_file([META, bytes(table)], [False, False]))

    def test_malformed_tables_raise(self):
        huge_count = struct.pack("<QQQ", 10**9, 0, 0) + bytes(64)
        for bad in (b"\x00" * 10, huge_count):
            with self.subTest(table_len=len(bad)):
                with self.assertRaises(FormatError):
                    read_strings(make_file([META, bad], [False, False]))


class PatchTest(unittest.TestCase):
    def test_empty_patch_is_identical(self):
        data = sample_file()
        self.assertEqual(patch(data, {}), data)

    def test_patch_changes_only_that_id(self):
        data = sample_file()
        expected = read_strings(data)
        expected[16] = "Ciao, viandante"
        self.assertEqual(read_strings(patch(data, {16: "Ciao, viandante"})), expected)

    def test_untouched_blocks_are_byte_identical(self):
        data = sample_file()
        out = patch(data, {16: "Ciao, viandante"})
        original = blocks_of(data)
        patched = blocks_of(out)
        self.assertEqual(patched[0], original[0])
        self.assertNotEqual(patched[1], original[1])
        self.assertEqual(patched[2], original[2])

    def test_binary_ids_are_skipped(self):
        data = sample_file()
        self.assertEqual(patch(data, {18: "x"}), data)

    def test_patch_every_occurrence(self):
        data = make_file(
            [META, text_table([(5, b"Hi")]), text_table([(5, b"Hi"), (6, b"Yo")])],
            [False, True, True],
        )
        first, second = tables_of(patch(data, {5: "Ciao"}))[1:]
        self.assertEqual(read_strings(make_file([META, first], [False, False])), {5: "Ciao"})
        self.assertEqual(
            read_strings(make_file([META, second], [False, False])),
            {5: "Ciao", 6: "Yo"},
        )

    def test_empty_translation_is_refused(self):
        with self.assertRaises(ValueError):
            patch(sample_file(), {16: ""})


if __name__ == "__main__":
    unittest.main()
