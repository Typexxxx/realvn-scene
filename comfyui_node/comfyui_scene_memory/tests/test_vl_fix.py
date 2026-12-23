"""Reference look-read runs once per picture; the reference writer call reuses the writer's context size."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base

from smcards import reference_jobs
from test_reference_jobs import picture, subject


class LookReadCache(unittest.TestCase):
    def test_second_read_of_the_same_picture_does_not_call_the_vision_model(self):
        folder = Path(tempfile.mkdtemp(dir=base.TEMP))
        path = folder / ("a" * 64 + ".png")
        path.write_bytes(b"x")
        two = picture(subjects=[subject("a", "A", "coat"), subject("b", "B", "hat")])
        describe = mock.Mock(return_value=two)
        first = reference_jobs._read_picture(path, "a" * 64, describe)
        second = reference_jobs._read_picture(path, "a" * 64, describe)
        self.assertEqual(describe.call_count, 1)
        self.assertEqual(second["vision_analysis"], first["vision_analysis"])
        self.assertTrue(second["_group_picture"])


class WriterAskContext(unittest.TestCase):
    def test_uses_the_configured_writer_context_size(self):
        with mock.patch("smcards.chat_render._configured_writer_model", return_value="w"), \
             mock.patch("smcards.chat_render._configured_writer_context", return_value=16384), \
             mock.patch("smcards.writer_runtime.ollama_post", return_value={"response": "r"}) as post:
            self.assertEqual(reference_jobs.writer_ask("p"), "r")
        self.assertEqual(post.call_args.args[0]["options"]["num_ctx"], 16384)

    def test_unloads_the_writer_and_skips_thinking(self):
        # keep_alive 0: a call during a render must not leave the 6.5 GB writer on the GPU; think False: the answer is JSON, not reasoning text
        with mock.patch("smcards.chat_render._configured_writer_model", return_value="w"), \
             mock.patch("smcards.chat_render._configured_writer_context", return_value=8192), \
             mock.patch("smcards.writer_runtime.ollama_post", return_value={"response": "r"}) as post:
            reference_jobs.writer_ask("p")
        payload = post.call_args.args[0]
        self.assertEqual(payload.get("keep_alive"), 0)
        self.assertIs(payload.get("think"), False)


if __name__ == "__main__":
    unittest.main()
