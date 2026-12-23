"""The GPU slot. Scene work takes it one step at a time, newest chat turn first."""
import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scheduler import Dropped, GpuSlot


async def settle():
    await asyncio.sleep(0.02)


class TestGpuSlot(unittest.IsolatedAsyncioTestCase):
    async def enter(self, slot, job, label, order, release=None, **kw):
        """One step: note the entry, then hold the slot until release is set."""
        async with slot.step(job, label, **kw):
            order.append(label)
            if release:
                await release.wait()

    def start(self, *args, **kw):
        return asyncio.create_task(self.enter(*args, **kw))

    async def test_one_step_at_a_time(self):
        slot, state = GpuSlot(), {"active": 0, "peak": 0, "done": 0}

        async def run(key):
            job = slot.chat_job(key)
            async with slot.step(job, "scene"):
                state["active"] += 1
                state["peak"] = max(state["peak"], state["active"])
                await asyncio.sleep(0.01)
                state["active"] -= 1
                state["done"] += 1
            slot.finish(job)
        await asyncio.gather(run("a"), run("b"), run("c"))
        self.assertEqual((state["peak"], state["done"]), (1, 3))

    async def test_newest_chat_job_goes_first(self):
        slot, order, release = GpuSlot(), [], asyncio.Event()
        a, b, c = slot.chat_job("a"), slot.chat_job("x"), slot.chat_job("y")
        tasks = [self.start(slot, a, "a", order, release)]
        await settle()
        tasks += [self.start(slot, b, "b", order), self.start(slot, c, "c", order)]
        await settle()
        release.set()
        await asyncio.gather(*tasks)
        self.assertEqual(order, ["a", "c", "b"])

    async def test_newer_job_same_key_drops_waiting_older(self):
        slot, order, release = GpuSlot(), [], asyncio.Event()
        holder, old = slot.chat_job("h"), slot.chat_job("k")
        t_holder = self.start(slot, holder, "holder", order, release)
        await settle()
        t_old = self.start(slot, old, "old", order)
        await settle()
        new = slot.chat_job("k")
        t_new = self.start(slot, new, "new", order)
        await settle()
        self.assertTrue(t_old.done())  # dropped at once, while the holder still has the slot
        with self.assertRaises(Dropped):
            await t_old
        release.set()
        await asyncio.gather(t_holder, t_new)
        self.assertEqual(order, ["holder", "new"])

    async def test_stale_on_entry_raises(self):
        slot = GpuSlot()
        old = slot.chat_job("k")
        slot.chat_job("k")
        with self.assertRaises(Dropped):
            async with slot.step(old, "scene"):
                self.fail("a stale step must not run")

    async def test_keep_if_stale_runs_after_live_steps(self):
        slot, order, release = GpuSlot(), [], asyncio.Event()
        holder, old = slot.chat_job("h"), slot.chat_job("k")
        t_holder = self.start(slot, holder, "holder", order, release)
        await settle()
        t_old = self.start(slot, old, "old", order, keep_if_stale=True)
        await settle()
        new = slot.chat_job("k")  # old is stale now, but its step is kept
        t_new = self.start(slot, new, "new", order)
        await settle()
        release.set()
        await asyncio.gather(t_holder, t_new)
        await settle()
        self.assertEqual(order, ["holder", "new"])  # the live jobs are not finished: background work keeps waiting
        slot.finish(holder)
        slot.finish(new)
        await asyncio.wait_for(t_old, 1)
        self.assertEqual(order, ["holder", "new", "old"])

    async def test_stale_room_waits_for_a_live_job_between_its_steps(self):
        slot, order, release = GpuSlot(), [], asyncio.Event()
        holder, old = slot.chat_job("h"), slot.chat_job("k")
        t_holder = self.start(slot, holder, "holder", order, release)
        await settle()
        t_old = self.start(slot, old, "old room", order, keep_if_stale=True)
        new = slot.chat_job("k")  # old is stale now; new is live

        async def two_steps():
            await self.enter(slot, new, "new scene", order)
            await self.enter(slot, new, "new cutout", order)  # the slot is free for a moment before this step
            slot.finish(new)
        t_new = asyncio.create_task(two_steps())
        await settle()
        release.set()
        await asyncio.gather(t_holder, t_new)
        slot.finish(holder)
        await asyncio.wait_for(t_old, 1)
        self.assertEqual(order, ["holder", "new scene", "new cutout", "old room"])

    async def test_keep_if_stale_dropped_when_background_off(self):
        slot = GpuSlot(background=False)
        old = slot.chat_job("k")
        slot.chat_job("k")
        with self.assertRaises(Dropped):
            async with slot.step(old, "room", keep_if_stale=True):
                self.fail("a stale step must not run")

    async def test_waiting_keep_if_stale_dropped_when_background_off(self):
        slot, order, release = GpuSlot(background=False), [], asyncio.Event()
        holder, old = slot.chat_job("h"), slot.chat_job("k")
        t_holder = self.start(slot, holder, "holder", order, release)
        await settle()
        t_old = self.start(slot, old, "old", order, keep_if_stale=True)
        await settle()
        slot.chat_job("k")
        await settle()
        self.assertTrue(t_old.done())
        with self.assertRaises(Dropped):
            await t_old
        release.set()
        await t_holder
        self.assertEqual(order, ["holder"])

    async def test_exception_in_step_releases_slot(self):
        slot, order = GpuSlot(), []
        first, second = slot.chat_job("a"), slot.chat_job("b")
        with self.assertRaises(RuntimeError):
            async with slot.step(first, "scene"):
                raise RuntimeError("boom")
        await asyncio.wait_for(self.enter(slot, second, "second", order), 1)
        self.assertEqual(order, ["second"])

    async def test_cancelled_waiter_does_not_block(self):
        slot, order, release = GpuSlot(), [], asyncio.Event()
        holder, b, c = slot.chat_job("h"), slot.chat_job("b"), slot.chat_job("c")
        t_holder = self.start(slot, holder, "holder", order, release)
        await settle()
        t_b = self.start(slot, b, "b", order)
        t_c = self.start(slot, c, "c", order)  # newest: it would be picked first
        await settle()
        t_c.cancel()
        await settle()
        release.set()
        await asyncio.wait_for(asyncio.gather(t_holder, t_b), 1)
        self.assertEqual(order, ["holder", "b"])
        with self.assertRaises(asyncio.CancelledError):
            await t_c

    async def test_busy_while_a_job_of_the_chat_is_unfinished(self):
        slot = GpuSlot()
        self.assertFalse(slot.busy("k"))
        job = slot.chat_job("k")
        self.assertTrue(slot.busy("k"))  # between steps too
        self.assertFalse(slot.busy("other"))
        slot.chat_job("k")  # a newer job makes it stale, but it is not finished
        slot.finish(job)
        self.assertTrue(slot.busy("k"))

    async def test_status(self):
        slot, order, release = GpuSlot(), [], asyncio.Event()
        self.assertEqual(slot.status(), "")
        holder = slot.chat_job("h")
        self.assertEqual(slot.status(), "")  # between steps
        t_holder = self.start(slot, holder, "room", order, release)
        await settle()
        self.assertEqual(slot.status(), "room")
        newest = slot.chat_job("n")
        t_newest = self.start(slot, newest, "scene", order)
        await settle()
        self.assertEqual(slot.status(), "waiting")  # the newest job waits, whatever the holder does
        release.set()
        await asyncio.gather(t_holder, t_newest)
        self.assertEqual(slot.status(), "")
        slot.finish(holder)
        slot.finish(newest)
        self.assertEqual(slot.status(), "")


if __name__ == "__main__":
    unittest.main()
