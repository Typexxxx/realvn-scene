"""Coordinate Ollama Writer residency with ComfyUI prompt admission."""
import asyncio
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request

import aiohttp
from aiohttp import web

INFERENCE_LOCK = threading.RLock()
BATCH_ACTIVE = threading.Event()
WRITER_ACTIVE = threading.Event()

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "qwen3.5:9b"


def ollama_post(payload: dict) -> dict:
    """One /api/generate call to the local Ollama."""
    request = urllib.request.Request("http://127.0.0.1:11434/api/generate", json.dumps(payload).encode(),
                                     {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=900) as reply:
            return json.load(reply)
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError("Could not reach local Ollama on port 11434 or the request timed out.") from exc


class WriterBusy(RuntimeError):
    pass


# Qwen "thinking budget" method (Qwen3 docs): when the thinking is cut off, close it with this line
# and let the model answer from the thoughts it has.
THINK_STOP = "\n\nConsidering the limited time by the user, I have to give the solution based on the thinking directly now.\n</think>\n\n"


def forced_answer(payload, thoughts):
    """The /api/generate request that finishes a capped chat: raw ChatML (the Writer models' template)
    with the thinking so far closed by THINK_STOP and thinking switched off for the answer."""
    prompt = ""
    for message in payload["messages"]:
        if message["role"] not in ("system", "user"):
            raise ValueError(f"Cannot force an answer after a {message['role']} message.")
        prompt += f"<|im_start|>{message['role']}\n{message['content'].strip()}<|im_end|>\n"
    request = {"model": payload["model"], "raw": True, "think": False, "stream": False,
               "prompt": prompt + "<|im_start|>assistant\n<think>\n" + thoughts + THINK_STOP,
               "options": payload["options"]}
    request.update({key: payload[key] for key in ("format", "keep_alive") if key in payload})
    return request


class Ollama:
    url = "http://127.0.0.1:11434"

    async def request(self, path, payload=None):
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as client:
                async with client.request("GET" if payload is None else "POST", self.url + path,
                                          json=payload) as reply:
                    if not reply.ok:
                        raise RuntimeError(f"Ollama returned HTTP {reply.status}: {await reply.text()}")
                    return await reply.json()
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise RuntimeError("Could not verify local Ollama state on port 11434.") from exc

    async def chat(self, payload, progress, thinking_budget=None):
        """Stream the answer. With a thinking_budget, stop reading once that many thinking pieces arrived
        and no answer has started, then force the answer through /api/generate."""
        first = payload
        if thinking_budget:
            options = payload["options"]
            first = {**payload, "options": {**options, "num_predict": options["num_predict"] + thinking_budget}}
        timeout = aiohttp.ClientTimeout(total=300, sock_connect=10, sock_read=90)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as client:
                async with client.post(self.url + "/api/chat", json=first) as reply:
                    if not reply.ok:
                        raise RuntimeError(f"Ollama returned HTTP {reply.status}: {await reply.text()}")
                    pieces, thoughts, written = [], [], 0
                    async for line in reply.content:
                        event = json.loads(line)
                        if event.get("error"):
                            raise RuntimeError(str(event["error"]))
                        message = event.get("message", {})
                        if message.get("thinking"):
                            thoughts.append(message["thinking"])
                        content = message.get("content", "")
                        if content:
                            pieces.append(content)
                            written += len(content)
                            if progress:
                                progress(written)
                        if thinking_budget and len(thoughts) >= thinking_budget and not pieces:
                            reply.close()
                            break
                        if event.get("done"):
                            return "".join(pieces)
                    else:
                        raise RuntimeError("Ollama closed the response before finishing the draft.")
                async with client.post(self.url + "/api/generate",
                                       json=forced_answer(payload, "".join(thoughts))) as final:
                    if not final.ok:
                        raise RuntimeError(f"Ollama returned HTTP {final.status}: {await final.text()}")
                    text = (await final.json())["response"]
                if progress:
                    progress(len(text))
                return text
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise RuntimeError("Local Ollama disconnected or timed out while writing.") from exc


def model_tag(name):
    return name if ":" in name.rsplit("/", 1)[-1] else name + ":latest"


async def installed_models(ollama, name=None):
    rows = (await ollama.request("/api/tags"))["models"]
    if name is not None:
        rows = [row for row in rows if row["name"] == model_tag(name)]
    async def describe(row):
        tag = row["name"]
        details = await ollama.request("/api/show", {"model": tag})
        capabilities = details.get("capabilities", [])
        family = details.get("details", {}).get("family", "")
        thinking = (details.get("thinking") or {}).get("values")
        local = not (tag.split(":")[-1].endswith("-cloud") or details.get("remote_host"))
        can_write = local and "completion" in capabilities
        if thinking is None:
            # Older tags sometimes advertise thinking even though their template ignores the switch.
            # Ollama (Go) templates use .Think/.IsThinkSet; GGUF-imported Jinja templates use enable_thinking.
            can_toggle = bool(re.search(r"\.(?:Think|IsThinkSet)\b|\benable_thinking\b", details.get("template") or ""))
        else:
            can_toggle = any(value is True for value in thinking) and any(value is False for value in thinking)
        can_disable = can_write and family.startswith("qwen3") and "thinking" in capabilities and can_toggle
        return {"name": tag, "digest": row["digest"], "can_write": can_write,
                "supports_no_thinking": can_disable}
    return await asyncio.gather(*(describe(row) for row in rows))


class WriterGPU:
    unload_timeout = 18

    def __init__(self, marker, queue, offload, ollama):
        self.marker = marker
        self.queue = queue
        self.offload = offload
        self.ollama = ollama
        self.lock = asyncio.Lock()
        self.active = False

    def blocked(self):
        return self.active or self.marker.is_file()

    def message(self):
        if self.active:
            return "Scene Memory is using or releasing the GPU. Try again when the Writer finishes."
        return "Writer GPU release is unconfirmed. Open Writer settings and select Retry GPU release."

    @web.middleware
    async def admission(self, request, handler):
        if request.method != "POST" or request.path not in ("/prompt", "/api/prompt"):
            return await handler(request)
        async with self.lock:
            if self.blocked():
                return web.json_response({"error": {"type": "scene_memory_writer_busy",
                    "message": self.message(), "details": self.message(), "extra_info": {}},
                    "node_errors": {}}, status=409)
            return await handler(request)

    async def resident(self, model):
        rows = (await self.ollama.request("/api/ps"))["models"]
        return [row for row in rows if row.get("name") == model["name"]
                or row.get("digest") == model["digest"]]

    async def release(self, model):
        try:
            await self.ollama.request("/api/generate", {"model": model["name"], "keep_alive": 0})
            deadline = time.monotonic() + self.unload_timeout
            while await self.resident(model):
                if time.monotonic() >= deadline:
                    raise RuntimeError("Ollama still lists the Writer runner.")
                await asyncio.sleep(.25)
            self.marker.unlink()
        except (RuntimeError, OSError, ValueError, KeyError) as exc:
            raise RuntimeError(f"Could not verify Ollama unload. Retry GPU release. {exc}") from exc

    async def recover(self):
        async with self.lock:
            if self.active:
                raise WriterBusy(self.message())
            if not self.marker.is_file():
                return
            self.active = True
            WRITER_ACTIVE.set()
        try:
            await self.release(json.loads(self.marker.read_text(encoding="utf-8")))
        finally:
            if not self.marker.is_file():
                WRITER_ACTIVE.clear()
            self.active = False

    async def run(self, model, payload, no_thinking, progress=None, thinking_budget=None):
        async with self.lock:
            if self.blocked():
                raise WriterBusy(self.message())
            if BATCH_ACTIVE.is_set() or any(self.queue()):
                raise WriterBusy("Wait for the ComfyUI queue or Scene Memory batch to finish before writing.")
            self.active = True
            WRITER_ACTIVE.set()
        try:
            offload = asyncio.create_task(asyncio.to_thread(self.offload))
            try:
                evidence = await asyncio.shield(offload)
            except asyncio.CancelledError:
                await asyncio.gather(offload, return_exceptions=True)
                raise
            self.marker.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.marker.with_suffix(".tmp")
            temporary.write_text(json.dumps({"name": model["name"], "digest": model["digest"]}), encoding="utf-8")
            temporary.replace(self.marker)
            try:
                payload = {**payload, "stream": True, "keep_alive": "1m"}
                budget = None
                if no_thinking and model["supports_no_thinking"]:
                    payload["think"] = False
                else:
                    payload.pop("think", None)
                    budget = thinking_budget
                raw = await self.ollama.chat(payload, progress, budget)
                runner = next((row for row in await self.resident(model)
                               if row.get("digest") == model["digest"]), None)
                gpu = (runner or {}).get("size_vram", 0)
                if not gpu:
                    raise RuntimeError("Ollama did not confirm GPU use. Lower the Writer context or choose a smaller model.")
                evidence.update(size_vram=gpu, size=runner.get("size"),
                                placement="full GPU" if gpu >= runner.get("size", gpu) else "partial GPU")
            finally:
                cleanup = asyncio.create_task(self.release(model))
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError:
                    await cleanup
                    raise
            evidence["released"] = True
            logger.info("Scene Memory Writer %s GPU handoff: %s", model["name"], evidence)
            return raw, evidence
        finally:
            if not self.marker.is_file():
                WRITER_ACTIVE.clear()
            self.active = False

