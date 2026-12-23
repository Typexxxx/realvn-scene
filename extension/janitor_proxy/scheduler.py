"""One GPU slot for scene work, taken one step at a time: the newest chat turn first."""
import asyncio
import itertools
from contextlib import asynccontextmanager
from dataclasses import dataclass


class Dropped(Exception):
    """A newer chat job made this one stale; it stops before its next step."""


@dataclass
class Job:
    key: str  # the chat; a newer job with the same key makes this one stale
    seq: int
    stale: bool = False


@dataclass(eq=False)
class _Waiter:
    job: Job
    label: str
    keep_if_stale: bool
    ready: asyncio.Future


class GpuSlot:
    def __init__(self, background: bool = True):
        self._background = background  # False: a stale job's kept step is dropped too
        self._seq = itertools.count(1)
        self._jobs: dict[int, Job] = {}  # unfinished jobs by seq
        self._phase: dict[int, str] = {}  # job seq -> "waiting" or the label of its running step
        self._waiting: list[_Waiter] = []
        self._holder: _Waiter | None = None

    def _may_run(self, job: Job, keep_if_stale: bool) -> bool:
        return not job.stale or (keep_if_stale and self._background)

    def chat_job(self, key: str) -> Job:
        """A new job; every unfinished older job of the same chat goes stale, and a waiting step that may not
        run stale is dropped at once."""
        for old in self._jobs.values():
            if old.key == key:
                old.stale = True
        job = Job(key, next(self._seq))
        self._jobs[job.seq] = job
        for waiter in [w for w in self._waiting if not w.ready.done() and not self._may_run(w.job, w.keep_if_stale)]:
            self._waiting.remove(waiter)
            waiter.ready.set_exception(Dropped())
        return job

    def background_job(self, name: str) -> Job:
        """Background work never counts as live; run each step with `step(job, label, keep_if_stale=True)`.
        It runs only when no live job is unfinished, oldest first, and is never cut off once running.
        Call `finish(job)` at the end; with `background=False` its steps raise Dropped."""
        job = self.chat_job(name)
        job.stale = True
        return job

    def busy(self, key: str) -> bool:
        """True while a job of this chat is unfinished."""
        return any(job.key == key for job in self._jobs.values())

    def finish(self, job: Job) -> None:
        self._jobs.pop(job.seq, None)
        self._phase.pop(job.seq, None)
        self._pump()  # background steps may have been waiting for the last live job

    def status(self) -> str:
        """The running step's label of the newest live job, "waiting" while it waits for the slot, else ""."""
        live = [j for j in self._jobs.values() if not j.stale]
        return self._phase.get(max(live, key=lambda j: j.seq).seq, "") if live else ""

    def snapshot(self) -> dict:
        waiting = sum(not waiter.ready.done() and self._may_run(waiter.job, waiter.keep_if_stale)
                      for waiter in self._waiting)
        return {"waiting": waiting, "activeStep": self._holder.label if self._holder else ""}

    @asynccontextmanager
    async def step(self, job: Job, label: str, keep_if_stale: bool = False):
        """Hold the slot for one step. Raises Dropped when the job is stale and may not run stale."""
        if not self._may_run(job, keep_if_stale):
            raise Dropped()
        waiter = _Waiter(job, label, keep_if_stale, asyncio.get_running_loop().create_future())
        self._waiting.append(waiter)
        self._phase[job.seq] = "waiting"
        self._pump()
        try:
            await waiter.ready
            yield
        finally:  # also when cancelled or dropped while queued, or granted but cancelled before it resumed
            if waiter in self._waiting:
                self._waiting.remove(waiter)
            if self._holder is waiter:
                self._holder = None
            self._phase.pop(job.seq, None)
            self._pump()

    def _pump(self) -> None:
        """Give the free slot to the next waiter: live jobs newest first. Stale kept steps (background work) go only
        when no live job is unfinished, even one between its steps, then in order."""
        self._waiting = [w for w in self._waiting if not w.ready.done()]  # cancelled while queued
        if self._holder or not self._waiting:
            return
        live = [w for w in self._waiting if not w.job.stale]
        if live:
            nxt = max(live, key=lambda w: w.job.seq)
        elif any(not job.stale for job in self._jobs.values()):
            return
        else:
            nxt = min(self._waiting, key=lambda w: w.job.seq)
        self._waiting.remove(nxt)
        self._holder = nxt
        self._phase[nxt.job.seq] = nxt.label
        nxt.ready.set_result(None)
