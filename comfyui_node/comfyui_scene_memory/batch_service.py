"""Durable scene slots and one-at-a-time dispatch through a local renderer."""
import asyncio
import json
import logging
import random
import uuid

from .writer_runtime import BATCH_ACTIVE

WRITE_STATES = ('queued', 'writing')
IN_FLIGHT = ('dispatching', 'rendering')


class BatchService:
    def __init__(self, store, backend):
        self.store = store
        self.backend = backend
        self.task = None
        with self.store.connection() as db:
            db.execute("UPDATE render_slots SET state='queued' WHERE state='writing'")

    def create(self, config, frozen=(), *, batch_id=None):
        batch = batch_id if batch_id is not None else uuid.uuid4().hex
        seeds = random.Random(config['seed'])
        with self.store.connection() as db:
            db.execute('INSERT INTO render_batches(id,config,intent) VALUES(?,?,?)',
                       (batch, json.dumps(config), 'render' if config['render'] else 'write'))
            for number in range(config['count']):
                payload = frozen[number] if frozen else None
                state = 'ready' if payload else 'queued'
                seed = payload['recipe']['seed'] if payload else seeds.getrandbits(32)
                db.execute('INSERT INTO render_slots(batch_id,number,seed,state,frozen) VALUES(?,?,?,?,?)',
                           (batch, number + 1, seed, state, json.dumps(payload) if payload else None))
        return batch

    def status(self, batch=None):
        with self.store.connection() as db:
            if not batch:
                return [dict(row) for row in db.execute('SELECT id,intent,message,created FROM render_batches ORDER BY rowid DESC LIMIT 50')]
            row = db.execute('SELECT * FROM render_batches WHERE id=?', (batch,)).fetchone()
            if row is None:
                return None
            result = dict(row)
            result['config'] = json.loads(result['config'])
            result['slots'] = []
            for slot in db.execute('SELECT * FROM render_slots WHERE batch_id=? ORDER BY number', (batch,)):
                data = dict(slot)
                payload = json.loads(data.pop('frozen') or 'null')
                data.pop('response')
                data['profile_id'] = payload['recipe']['profile_id'] if payload else None
                data['prompt'] = payload['recipe']['positive'] if payload else None
                result['slots'].append(data)
            return result

    def action(self, batch, action, number=None):
        with self.store.connection() as db:
            row = db.execute('SELECT intent,config FROM render_batches WHERE id=?', (batch,)).fetchone()
            if not row:
                raise ValueError('Batch does not exist.')
            config = json.loads(row['config'])
            if action == 'replay':
                frozen = [json.loads(slot['frozen']) for slot in db.execute(
                    "SELECT frozen FROM render_slots WHERE batch_id=? AND state='complete' ORDER BY number", (batch,))]
            elif action in ('pause', 'resume', 'render'):
                if action == 'render':
                    config['render'] = True
                intent = 'paused' if action == 'pause' else ('render' if config['render'] else 'write')
                db.execute('UPDATE render_batches SET intent=?,config=?,message=NULL WHERE id=?',
                           (intent, json.dumps(config), batch))
                return batch
            else:
                transitions = {
                    'retry_write': ('failed_write', 'queued'),
                    'retry_render': ('failed_render', 'ready'),
                    'retry_uncertain': ('uncertain', 'ready'),
                    'skip_write': ('failed_write', 'skipped'),
                }
                if action not in transitions or type(number) is not int:
                    raise ValueError('Choose a valid slot action.')
                old, new = transitions[action]
                reset = ',response=NULL,receipt=NULL,write_attempt=write_attempt+1' if new == 'queued' else ''
                changed = db.execute(f'UPDATE render_slots SET state=?,error=NULL,attempt_id=NULL{reset} '
                                     'WHERE batch_id=? AND number=? AND state=?', (new, batch, number, old)).rowcount
                if not changed:
                    raise ValueError('Slot is no longer in the expected state.')
                return batch
        if not frozen:
            raise ValueError('Replay requires a completed scene.')
        return self.create({**config, 'count':len(frozen), 'render':True}, frozen)

    def start(self):
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self.run())
        return self.task

    def next_job(self):
        with self.store.connection() as db:
            return db.execute("""
                SELECT b.* FROM render_batches b WHERE EXISTS (
                    SELECT 1 FROM render_slots s WHERE s.batch_id=b.id AND
                    (s.state IN ('dispatching','rendering') OR (b.intent!='paused' AND
                    (s.state IN ('queued','writing') OR (s.state='ready' AND b.intent='render' AND NOT EXISTS (
                      SELECT 1 FROM render_slots w WHERE w.batch_id=b.id AND w.state='failed_write'))))))
                ORDER BY EXISTS (SELECT 1 FROM render_slots s WHERE s.batch_id=b.id AND
                    s.state IN ('dispatching','rendering')) DESC,b.rowid LIMIT 1
            """).fetchone()

    async def run(self):
        while job := self.next_job():
            BATCH_ACTIVE.set()
            try:
                changed = await self.step(job)
                if not changed:
                    await asyncio.sleep(self.backend.poll_interval)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logging.exception('Scene Memory batch coordinator')
                with self.store.connection() as db:
                    db.execute("UPDATE render_batches SET intent='paused',message=? WHERE id=?", (str(exc), job['id']))
                await asyncio.sleep(self.backend.poll_interval)
            finally:
                BATCH_ACTIVE.clear()

    async def step(self, job):
        batch, config = job['id'], json.loads(job['config'])
        with self.store.connection() as db:
            slots = db.execute('SELECT * FROM render_slots WHERE batch_id=? ORDER BY number', (batch,)).fetchall()
        active = next((slot for slot in slots if slot['state'] in IN_FLIGHT), None)
        if active:
            attempt = active['attempt_id']
            payload = json.loads(active['frozen'])
            state, error = await self.backend.observe(attempt, payload)
            if state == 'rendering':
                if active['state'] == 'dispatching':
                    self.attempt_state(active, attempt, state)
                return False
            self.attempt_state(active, attempt, state, error)
            return True

        waiting = [slot for slot in slots if slot['state'] in WRITE_STATES]
        if waiting:
            if not await self.backend.begin_write(config):
                self.message(batch, 'Waiting for the ComfyUI queue to finish before writing.')
                return False
            self.message(batch, None)
            try:
                for slot in waiting:
                    with self.store.connection() as db:
                        intent = db.execute('SELECT intent FROM render_batches WHERE id=?', (batch,)).fetchone()[0]
                    if intent == 'paused':
                        break
                    await self.write_slot(slot, config)
            finally:
                await self.backend.end_write(config)
            if config['mode'] == 'AI':
                await self.backend.catalog(config)
            return True

        if job['intent'] != 'render' or any(slot['state']=='failed_write' for slot in slots):
            return False
        ready = [slot for slot in slots if slot['state']=='ready']
        if not ready:
            return False
        if not await self.backend.can_dispatch(config):
            self.message(batch, 'Waiting for the current ComfyUI queue to finish.')
            return False
        self.message(batch, None)
        # Same graph revision and checkpoint stay adjacent. Slot numbers remain stable for display.
        def group(slot):
            recipe = json.loads(slot['frozen'])['recipe']
            return recipe['profile_id'], recipe['template_sha256'], slot['number']
        slot = min(ready, key=group)
        await self.dispatch(slot)
        return True

    def message(self, batch, value):
        with self.store.connection() as db:
            db.execute('UPDATE render_batches SET message=? WHERE id=? AND message IS NOT ?', (value,batch,value))

    async def write_slot(self, slot, config):
        key = (slot['batch_id'], slot['number'])
        response = json.loads(slot['response']) if slot['response'] else None
        with self.store.connection() as db:
            db.execute("UPDATE render_slots SET state='writing' WHERE batch_id=? AND number=?", key)
        try:
            if response is None:
                response = await self.backend.write(config, slot['seed'], slot['number'])
                with self.store.connection() as db:
                    db.execute('UPDATE render_slots SET response=? WHERE batch_id=? AND number=?',
                               (json.dumps(response), *key))
            receipt, frozen = await self.backend.freeze(config, slot, response)
            with self.store.connection() as db:
                db.execute("UPDATE render_slots SET state='ready',receipt=?,frozen=?,error=NULL WHERE batch_id=? AND number=?",
                           (receipt, json.dumps(frozen), *key))
        except Exception as exc:
            with self.store.connection() as db:
                db.execute("UPDATE render_slots SET state='failed_write',error=? WHERE batch_id=? AND number=?", (str(exc), *key))

    async def dispatch(self, slot):
        payload = json.loads(slot['frozen'])
        try:
            await self.backend.validate(payload)
        except Exception as exc:
            with self.store.connection() as db:
                db.execute("UPDATE render_slots SET state='failed_render',error=? WHERE batch_id=? AND number=?",
                           (str(exc), slot['batch_id'], slot['number']))
            return
        attempt = str(uuid.uuid4())
        with self.store.connection() as db:
            intent = db.execute('SELECT intent FROM render_batches WHERE id=?', (slot['batch_id'],)).fetchone()[0]
            if intent != 'render':
                return
            db.execute("INSERT INTO render_attempts(id,batch_id,number,state) VALUES(?,?,?,'dispatching')",
                       (attempt, slot['batch_id'], slot['number']))
            db.execute("UPDATE render_slots SET state='dispatching',attempt_id=? WHERE batch_id=? AND number=?",
                       (attempt, slot['batch_id'], slot['number']))
        try:
            await self.backend.submit(attempt, payload)
        except self.backend.Rejected as exc:
            self.attempt_state(slot, attempt, 'failed_render', str(exc))
        except (OSError, TimeoutError, ValueError):
            # The request may have been accepted. Reconciliation owns this transition.
            return
        else:
            self.attempt_state(slot, attempt, 'rendering')

    def attempt_state(self, slot, attempt, state, error=None):
        with self.store.connection() as db:
            db.execute('UPDATE render_attempts SET state=?,error=? WHERE id=?', (state,error,attempt))
            db.execute('UPDATE render_slots SET state=?,error=? WHERE batch_id=? AND number=? AND attempt_id=?',
                       (state,error,slot['batch_id'],slot['number'],attempt))
