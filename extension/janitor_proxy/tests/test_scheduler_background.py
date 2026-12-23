"""Background GPU work: one named entry point on the GPU slot."""
import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scheduler import Dropped, GpuSlot


async def settle():
    await asyncio.sleep(0.02)


class TestBackgroundJob(unittest.IsolatedAsyncioTestCase):
    async def enter(self, slot, job, label, order, release=None, **kw):
        async with slot.step(job, label, **kw):
            order.append(label)
            if release:
                await release.wait()

    def start(self, *args, **kw):
        return asyncio.create_task(self.enter(*args, **kw))

    async def test_background_runs_only_when_idle(self):
        slot, order = GpuSlot(), []
        chat = slot.chat_job("c")
        bg = slot.background_job("bg")
        t_bg = self.start(slot, bg, "bg", order, keep_if_stale=True)
        await settle()
        self.assertEqual(order, [])  # the live chat job is unfinished, even between its steps
        self.assertFalse(t_bg.done())
        slot.finish(chat)
        await asyncio.wait_for(t_bg, 1)
        self.assertEqual(order, ["bg"])

    async def test_chat_job_jumps_queued_background(self):
        slot, order, release = GpuSlot(), [], asyncio.Event()
        a, b = slot.background_job("a"), slot.background_job("b")
        t_a = self.start(slot, a, "a", order, release, keep_if_stale=True)
        await settle()
        t_b = self.start(slot, b, "b", order, keep_if_stale=True)
        chat = slot.chat_job("c")
        t_chat = self.start(slot, chat, "chat", order)
        await settle()
        release.set()
        await asyncio.wait_for(asyncio.gather(t_a, t_chat), 1)
        await settle()
        self.assertEqual(order, ["a", "chat"])  # B waits for the live chat job to finish
        slot.finish(chat)
        await asyncio.wait_for(t_b, 1)
        self.assertEqual(order, ["a", "chat", "b"])

    async def test_running_background_not_cut_off(self):
        slot, order, release = GpuSlot(), [], asyncio.Event()
        a, b = slot.background_job("a"), slot.background_job("b")
        t_a = self.start(slot, a, "a", order, release, keep_if_stale=True)
        await settle()
        chat = slot.chat_job("c")
        t_chat = self.start(slot, chat, "chat", order)
        t_b = self.start(slot, b, "b", order, keep_if_stale=True)
        await settle()
        self.assertFalse(t_a.done())
        release.set()
        await asyncio.wait_for(asyncio.gather(t_a, t_chat), 1)  # A finished normally, no Dropped
        await settle()
        self.assertEqual(order, ["a", "chat"])
        slot.finish(chat)
        await asyncio.wait_for(t_b, 1)
        self.assertEqual(order, ["a", "chat", "b"])

    async def test_background_off_drops_it(self):
        slot = GpuSlot(background=False)
        with self.assertRaises(Dropped):
            async with slot.step(slot.background_job("x"), "room", keep_if_stale=True):
                self.fail("a background step must not run when background is off")

    async def test_same_name_makes_older_background_stale_but_kept(self):
        slot, order, release = GpuSlot(), [], asyncio.Event()
        holder = slot.chat_job("h")
        t_holder = self.start(slot, holder, "holder", order, release)
        await settle()
        old = slot.background_job("x")
        t_old = self.start(slot, old, "old", order, keep_if_stale=True)
        await settle()
        new = slot.background_job("x")  # makes old stale
        self.assertTrue(old.stale)
        release.set()
        await asyncio.wait_for(t_holder, 1)
        slot.finish(holder)
        await asyncio.wait_for(t_old, 1)
        self.assertTrue(old.stale)
        self.assertEqual(order, ["holder", "old"])


if __name__ == "__main__":
    unittest.main()
