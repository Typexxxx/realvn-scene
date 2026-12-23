import base64
import json
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from card_files import read_card_file


def png_chunk(kind, data):
    crc = zlib.crc32(kind + data)
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)


def png_file(*metadata_chunks):
    header = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    return b"".join((
        b"\x89PNG\r\n\x1a\n",
        png_chunk(b"IHDR", header),
        png_chunk(b"IDAT", zlib.compress(b"\x00\x00")),
        *metadata_chunks,
        png_chunk(b"IEND", b""),
    ))


def card_payload(card):
    return base64.b64encode(json.dumps(card, ensure_ascii=False).encode("utf-8"))


def text_chunk(keyword, payload):
    return png_chunk(b"tEXt", keyword + b"\x00" + payload)


class TestReadCardFile(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "card.png"

    def read(self, content):
        self.path.write_bytes(content)
        return read_card_file(self.path)

    def test_reads_v2_card_and_keeps_original_json(self):
        fields = {
            "name": "Mira",
            "description": "An adult lighthouse keeper.",
            "personality": "Patient",
            "scenario": "A storm approaches the coast.",
            "first_mes": "The lantern is lit.",
            "alternate_greetings": ["Come in out of the rain."],
        }
        raw = {
            "spec": "chara_card_v2",
            "spec_version": "2.0",
            "name": "Outer name",
            "data": {**fields, "assets": [{"name": "unused"}]},
        }
        result = self.read(png_file(text_chunk(b"chara", card_payload(raw))))
        self.assertEqual(result, {"spec": "v2", **fields, "assets": [], "raw": raw})

    def test_reads_v3_card_with_assets(self):
        assets = [{"type": "icon", "uri": "ccdefault:", "name": "main", "ext": "png"}]
        raw = {
            "spec": "chara_card_v3",
            "spec_version": "3.0",
            "data": {"name": "Inés", "alternate_greetings": ["Welcome aboard."], "assets": assets},
        }
        result = self.read(png_file(text_chunk(b"ccv3", card_payload(raw))))
        self.assertEqual(result, {
            "spec": "v3",
            "name": "Inés",
            "description": "",
            "personality": "",
            "scenario": "",
            "first_mes": "",
            "alternate_greetings": ["Welcome aboard."],
            "assets": assets,
            "raw": raw,
        })

    def test_reads_flat_card_with_list_defaults(self):
        raw = {"name": "Robin", "alternate_greetings": None}
        result = self.read(png_file(text_chunk(b"chara", card_payload(raw))))
        self.assertEqual(result["name"], "Robin")
        self.assertEqual(result["alternate_greetings"], [])
        self.assertEqual(result["raw"], raw)

    def test_prefers_v3_regardless_of_chunk_order(self):
        v2 = text_chunk(b"chara", card_payload({"name": "Robin"}))
        v3 = text_chunk(b"ccv3", card_payload({"name": "Mira"}))
        for chunks in ((v2, v3), (v3, v2)):
            with self.subTest(v3_first=chunks[0] == v3):
                result = self.read(png_file(*chunks))
                self.assertEqual((result["spec"], result["name"]), ("v3", "Mira"))

    def test_reads_uncompressed_and_compressed_itxt(self):
        raw = {"data": {"name": "Robin"}}
        payload = card_payload(raw)
        for flag, text in ((b"\x00", payload), (b"\x01", zlib.compress(payload))):
            with self.subTest(compression_flag=flag):
                data = b"ccv3\x00" + flag + b"\x00en\x00Character card\x00" + text
                result = self.read(png_file(png_chunk(b"iTXt", data)))
                self.assertEqual((result["spec"], result["raw"]), ("v3", raw))

    def test_plain_png_returns_none(self):
        for chunks in ((), (text_chunk(b"Comment", b"Hello"),)):
            with self.subTest(has_comment=bool(chunks)):
                self.assertIsNone(self.read(png_file(*chunks)))

    def test_non_png_returns_none(self):
        self.assertIsNone(self.read(b"This is not a PNG."))

    def test_broken_base64_returns_none(self):
        valid = card_payload({"name": "Robin"})
        for invalid in (b"%%%?", b"!" + valid):
            with self.subTest(payload=invalid):
                self.assertIsNone(self.read(png_file(text_chunk(b"chara", invalid))))

    def test_corrupt_v3_returns_none_even_with_v2_present(self):
        v2 = text_chunk(b"chara", card_payload({"name": "Robin"}))
        v3 = text_chunk(b"ccv3", b"%%%?")
        self.assertIsNone(self.read(png_file(v2, v3)))

    def test_broken_or_non_object_json_returns_none(self):
        for payload in (b"{broken", b'["Robin"]', b'{"name": NaN}'):
            with self.subTest(payload=payload):
                chunk = text_chunk(b"chara", base64.b64encode(payload))
                self.assertIsNone(self.read(png_file(chunk)))

    def test_corrupt_compressed_itxt_returns_none(self):
        data = b"ccv3\x00\x01\x00\x00\x00not zlib data"
        self.assertIsNone(self.read(png_file(png_chunk(b"iTXt", data))))

    def test_truncated_png_returns_none(self):
        chunk = text_chunk(b"chara", card_payload({"name": "Robin"}))
        self.assertIsNone(self.read(png_file(chunk)[:-1]))

    def test_missing_file_returns_none(self):
        self.assertIsNone(read_card_file(self.path))


if __name__ == "__main__":
    unittest.main()
