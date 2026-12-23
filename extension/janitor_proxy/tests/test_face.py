import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import face
from face import FaceTag, TagStripper, parse_tag


def strip_all(pieces):
    s = TagStripper()
    out = [s.feed(p) for p in pieces]
    out.append(s.flush())
    return out, s


class TestParse(unittest.TestCase):
    def test_tables(self):
        self.assertEqual(len(face.FACES), 28)
        self.assertEqual(set(face.PHRASES), set(face.FACES))
        self.assertEqual(face.FACES[0], "admiration")
        self.assertEqual(face.FACES[-1], "surprise")
        for name in face.FACES:
            self.assertIn(name, face.INSTRUCTION)

    def test_basic(self):
        self.assertEqual(parse_tag("[scene: same; face: joy]\nHi"), ("Hi", FaceTag(False, "joy")))

    def test_case_order_spaces(self):
        self.assertEqual(parse_tag("[Face: Anger;  Scene: NEW] x")[1], FaceTag(True, "anger"))

    def test_unknown_face(self):
        self.assertEqual(parse_tag("[scene: same; face: smug]\nHi"), ("Hi", FaceTag(False, None)))

    def test_one_field_missing(self):
        self.assertEqual(parse_tag("[scene: new] Hi")[1], FaceTag(True, None))
        self.assertEqual(parse_tag("[face: fear] Hi")[1], FaceTag(None, "fear"))

    def test_non_tag_untouched(self):
        self.assertEqual(parse_tag("[OOC: hi] text"), ("[OOC: hi] text", None))

    def test_tag_anywhere(self):
        self.assertEqual(parse_tag("Hello\n[scene: new; face: joy]"), ("Hello\n", FaceTag(True, "joy")))
        self.assertEqual(parse_tag("A [scene: new; face: joy]\nB"), ("A B", FaceTag(True, "joy")))

    def test_every_tag_stripped(self):
        self.assertEqual(parse_tag("[scene: same]\n[face: joy]\nHi"), ("Hi", FaceTag(False, None)))
        self.assertEqual(parse_tag("A [scene: new; face: joy] B [scene: new; face: fear] C"),
                         ("A  B  C", FaceTag(True, "joy")))


class TestStripper(unittest.TestCase):
    def test_split_tag(self):
        out, s = strip_all(["[sce", "ne: same; fa", "ce: joy]\nHel", "lo"])
        self.assertEqual("".join(out), "Hello")
        self.assertEqual(s.tag, FaceTag(False, "joy"))

    def test_split_before_newline(self):
        out, s = strip_all(["[scene: new; face: joy]", "\nHello"])
        self.assertEqual("".join(out), "Hello")

    def test_ooc_passes(self):
        out, s = strip_all(["[OOC", ": hi]"])
        self.assertEqual("".join(out), "[OOC: hi]")
        self.assertIsNone(s.tag)

    def test_plain_passes_at_once(self):
        s = TagStripper()
        self.assertEqual(s.feed("Hello"), "Hello")
        self.assertEqual(s.feed(" there"), " there")
        self.assertEqual(s.flush(), "")

    def test_leading_whitespace_then_tag(self):
        out, s = strip_all(["\n [scene: new; face: joy]\nHi"])
        self.assertEqual("".join(out).strip(), "Hi")
        self.assertEqual(s.tag, FaceTag(True, "joy"))

    def test_late_tag_split(self):
        out, s = strip_all(["Hello there. [sce", "ne: same; face: joy]", " Bye"])
        self.assertEqual("".join(out), "Hello there.  Bye")
        self.assertEqual(s.tag, FaceTag(False, "joy"))

    def test_two_tags_stream(self):
        out, s = strip_all(["[scene: same]\n[fa", "ce: joy]\nHi ", "[scene: new; face: fear]", " Bye"])
        self.assertEqual("".join(out), "Hi  Bye")
        self.assertEqual(s.tag, FaceTag(False, None))

    def test_tag_at_end(self):
        out, s = strip_all(["Hello\n", "[scene: new; face: joy]"])
        self.assertEqual("".join(out), "Hello\n")
        self.assertEqual(s.tag, FaceTag(True, "joy"))

    def test_unfinished_tag_flushed_as_text(self):
        out, s = strip_all(["[scene: new; fa"])
        self.assertEqual("".join(out), "[scene: new; fa")
        self.assertIsNone(s.tag)

    def test_long_bracket_released(self):
        text = "[scene: " + "x" * 200
        out, s = strip_all([text])
        self.assertEqual(out[0], text)


if __name__ == "__main__":
    unittest.main()
