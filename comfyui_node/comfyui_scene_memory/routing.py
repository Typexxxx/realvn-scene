"""Prompt-based LoRA routing and durable per-image feedback."""

import asyncio
import hashlib
import html
import json
import logging
import random
import re
import sqlite3
import threading
import urllib.parse
import uuid
from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path

import comfy.sd
import comfy.utils
import folder_paths
from aiohttp import web
from comfy_api.latest import Types
from comfy.cli_args import args
from nodes import SaveImage
from PIL import Image
from server import PromptServer

from . import ratings
from .catalog import live_catalog
from .model_settings import strong
from .remix import render_catalog


def read_json(path):
    try:
        if path.stat().st_size < 4_000_000:
            value = json.loads(path.read_text(encoding="utf-8-sig"))
            return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        pass
    return {}


def tokens(text):
    return set(re.findall(r"[^\W_]{3,}", text.casefold()))


def phrase(text):
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


GENERIC = tokens("anima lora anime style aesthetic model image render art masterpiece quality best high details scene sample trained version")
MINOR = re.compile(r"\b(?:(?:[1-9]|1[0-7])[- ]years?[- ]old|minor|child|prepubescent|underage|loli(?:con)?|shota(?:con)?)\b", re.I)
SEXUAL = re.compile(r"\b(?:explicit|nsfw|porn(?:ography)?|nude|naked|sex|genitals?|masturbat\w*|penetrat\w*|pussy|nipples?)\b", re.I)


def validate_scene(text):
    if MINOR.search(text) and SEXUAL.search(text):
        raise ValueError("Choose an adult scene for this workflow.")


@lru_cache(maxsize=2048)
def metadata(path, file_stamp, sidecar_stamp):
    header = {}
    try:
        with path.open("rb") as f:
            length = int.from_bytes(f.read(8), "little")
            if 0 < length <= 8_000_000:
                header = json.loads(f.read(length)).get("__metadata__") or {}
    except (OSError, ValueError, AttributeError):
        pass
    side = read_json(path.with_suffix(".metadata.json"))
    fetched = read_json(path.with_suffix(".scene-memory-civitai.json"))
    manual = read_json(path.with_suffix(".scene-memory.json"))
    civitai = side.get("civitai") or {}
    if not isinstance(civitai, dict):
        civitai = {}
    base = manual.get("base_model") or side.get("base_model") or fetched.get("baseModel") or header.get("ss_base_model_version") or ""
    trigger_list = manual.get("triggers", civitai.get("trainedWords") or fetched.get("trainedWords", []))
    if isinstance(trigger_list, str):
        trigger_list = trigger_list.split(",")
    if not isinstance(trigger_list, list):
        trigger_list = []
    triggers = [t.strip() for t in trigger_list if isinstance(t, str) and t.strip()]
    description = html.unescape(re.sub(r"<[^>]+>", " ", str(side.get("modelDescription") or civitai.get("description") or fetched.get("description") or "")))
    title = str(side.get("model_name") or path.stem)
    tags = tokens(" ".join(map(str, (manual.get("keywords", ""), side.get("tags", ""), title, path.stem)))) - GENERIC
    usages = side.get("usage_tips")
    usages = usages if isinstance(usages, dict) else {}
    strengths = []
    for key, default in (("strength_model", .65), ("strength_clip", .65)):
        try:
            strengths.append(max(0., min(1.5, float(manual.get(key, usages.get(key, default))))))
        except (TypeError, ValueError):
            strengths.append(default)
    # Restrict automatic routing to adapters suitable for the adult starter workflow.
    restricted = re.search(r"\b(?:loli(?:con)?|shota(?:con)?|underage|prepubescent|child porn)\b",
                           " ".join([title, path.stem, description, *triggers]), re.I)
    return dict(base=str(base).casefold(), stage=str(manual.get("stage", "")),
                title=title, terms=tags, description=tokens(description[:12000]) - GENERIC,
                triggers=triggers, strengths=strengths, disabled=bool(side.get("exclude") or manual.get("exclude") or restricted))


@lru_cache(maxsize=512)
def file_hash(path, stamp):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def stamp(path):
    try:
        s = path.stat()
        return s.st_size, s.st_mtime_ns
    except OSError:
        return None


def database_path():
    return Path(folder_paths.get_user_directory()) / "scene_memory" / "routing.sqlite3"


@contextmanager
def database():
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=30)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript("""
          CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, profile TEXT, checkpoint TEXT, context TEXT,
            original TEXT, effective TEXT, stack TEXT, seed TEXT, settings TEXT);
          CREATE TABLE IF NOT EXISTS saves(run TEXT REFERENCES runs(id), node TEXT, prefix TEXT, primary_output INTEGER,
            PRIMARY KEY(run,node));
          CREATE TABLE IF NOT EXISTS outputs(run TEXT, node TEXT, batch INTEGER, file TEXT, rating INTEGER
            CHECK(rating BETWEEN 1 AND 10), PRIMARY KEY(run,node,batch),
            FOREIGN KEY(run,node) REFERENCES saves(run,node));
          CREATE TABLE IF NOT EXISTS adapter_feedback(
            recipe TEXT, checkpoint TEXT, sha256 TEXT, rating INTEGER CHECK(rating BETWEEN 1 AND 10),
            note TEXT, updated TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(recipe,sha256));
        """ + ratings.SCHEMA)
        with db:
            yield db


def identity(stack):
    return tuple((x["sha256"], x["stage"], x["model_strength"], x["clip_strength"]) for x in stack)


def candidate_preference(candidate, stack, prior, effects):
    scores = prior.get(identity([*stack, candidate]), [])
    preference = sum((value - 5.5)*weight for value, weight in scores) / (4 + sum(weight for _, weight in scores))
    controlled = effects.get(identity([candidate])[0], [])
    return preference + .5 * sum(controlled) / (3 + len(controlled))


def comparison_key(settings, original):
    graph = json.loads(settings)
    for node in graph.values():
        if node.get("class_type") == "SceneMemoryRouteLoRA":
            for name in ("seed", "replay_run", "max_loras"):
                node.get("inputs", {}).pop(name, None)
    return original, json.dumps(graph, sort_keys=True)


def history(db, checkpoint, context):
    rows = db.execute("""SELECT r.stack,r.context,r.original,r.settings,avg(o.rating) score FROM outputs o
        JOIN saves s ON o.run=s.run AND o.node=s.node JOIN runs r ON r.id=o.run
        WHERE s.primary_output=1 AND r.checkpoint=? AND o.rating IS NOT NULL
        GROUP BY r.id ORDER BY max(o.rowid) DESC LIMIT 500""", (checkpoint,))
    result = {}
    trials = {}
    target = set(context.split())
    for row in rows:
        other = set(row["context"].split())
        similarity = len(target & other) / max(1, len(target | other))
        if row["context"] == context or similarity >= .35:
            stack = identity(json.loads(row["stack"]))
            result.setdefault(stack, []).append((row["score"], similarity or 1.))
            trials.setdefault(comparison_key(row["settings"], row["original"]), {}).setdefault(stack, []).append(row["score"])
    effects = {}
    for group in trials.values():
        averages = {stack: sum(values)/len(values) for stack, values in group.items()}
        for stack, mean in averages.items():
            for index, adapter in enumerate(stack):
                baseline = stack[:index] + stack[index+1:]
                if baseline in averages:
                    effects.setdefault(adapter, []).append(mean - averages[baseline])
    return result, effects


def compatible_base(adapter_base, family, checkpoint=""):
    if family.casefold() != "general still":
        return adapter_base == family.casefold()
    # One loader family, two architectures. Tensor names tell checkpoints apart when possible.
    from .resource_index import family as architecture
    from .writer_profiles import header
    adapter = architecture(adapter_base)
    resolved = folder_paths.get_full_path("checkpoints", checkpoint) if checkpoint else None
    keys = header(Path(resolved)) if resolved else {}
    wanted = ("sdxl" if any(key.startswith("conditioner.embedders.") for key in keys)
              else "sd2" if any(key.startswith("cond_stage_model.model.") for key in keys)
              else "sd1.5" if any(key.startswith("cond_stage_model.transformer.") for key in keys) else adapter)
    return adapter in ("sdxl", "sd1.5") and adapter == wanted


def rank_candidates(prompt, base_model, stage, allow_ambiguous=False, checkpoint=""):
    source = phrase(prompt)
    words = set(source.split()) - GENERIC
    negated = set()
    for part in re.split(r"[,.;\n]+", prompt):
        match = re.search(r"\b(?:no|without|avoid)\s+(.+)", part, re.I)
        if match:
            negated.update(tokens(match[1]))
    words -= negated
    result = []
    for name in folder_paths.get_filename_list("loras"):
        if not name.lower().endswith(".safetensors"):
            continue
        resolved = folder_paths.get_full_path("loras", name)
        if not resolved:
            continue
        path = Path(resolved)
        signature = stamp(path)
        if not signature:
            continue
        data = metadata(path, signature, tuple(stamp(path.with_suffix(s)) for s in
                         (".metadata.json", ".scene-memory.json", ".scene-memory-civitai.json")))
        if data["disabled"] or not compatible_base(data["base"], base_model, checkpoint) or data["stage"] != stage:
            continue
        from .recipe_planner import activations
        try:
            groups = activations(name,data['triggers'])
        except ValueError:
            if not allow_ambiguous:
                continue
        else:
            from .recipe_planner import add_activations
            data = {**data,'triggers':add_activations(prompt,groups)[1]}
        usable = strong(words)  # no stop words, colours, body words: one throwaway word is not evidence
        hits = usable & strong(data["terms"])
        explicit = {phrase(t) for t in [data["title"], *data["triggers"]]
                    if tokens(t) - GENERIC and f" {phrase(t)} " in f" {source} " and not tokens(t) & negated}
        description = usable & strong(data["description"])
        score = 6 * len(explicit) + 3 * len(hits) + min(2, len(description)) * .65
        if explicit or len(hits) >= 2 or (hits and description) or len(description) >= 2:
            result.append((score, name, path, signature, data, explicit | hits | description))
    return result


def patch_count(patcher):
    return sum(len(patches) for patches in patcher.patches.values()) if patcher is not None else 0


def apply(model, clip, path, model_strength, clip_strength):
    before = patch_count(model) + patch_count(getattr(clip, "patcher", None))
    weights, meta = comfy.utils.load_torch_file(str(path), safe_load=True, return_metadata=True)
    patched_model, patched_clip = comfy.sd.load_lora_for_models(
        model, clip, weights, model_strength, clip_strength, lora_metadata=meta)
    after = patch_count(patched_model) + patch_count(getattr(patched_clip, "patcher", None))
    return (patched_model, patched_clip) if after > before else None


class Route:
    CATEGORY = "prompt/Scene Memory"
    RETURN_TYPES = ("MODEL", "CLIP", "STRING", "SCENE_MEMORY_RUN", "STRING")
    RETURN_NAMES = ("model", "clip", "positive_prompt", "run", "selection")
    FUNCTION = "route"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "model": ("MODEL",), "clip": ("CLIP",), "positive": ("STRING", {"forceInput": True}),
            "base_model": ("STRING", {"default": "Anima"}), "checkpoint": ("STRING", {"default": "", "tooltip": "Direct routing checkpoint. A connected recipe loader supplies its selected checkpoint."}),
            "stage": ("STRING", {"default": ""}),
            "seed": ("INT", {"default": 1, "min": 0, "max": 0xffffffffffffffff, "control_after_generate": True}),
            "max_loras": ("INT", {"default": 5, "min": 0, "max": 12, "tooltip": "Legacy direct selection limit. With a recipe connected, use the Plan Scene maximum."}),
            "replay_run": ("STRING", {"default": ""}),
        }, 'optional': {'recipe':('STRING',{'forceInput':True}), 'batch_attempt':('STRING',{'default':'','forceInput':True})}, "hidden": {"prompt": "PROMPT", "node_id": "UNIQUE_ID"}}

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        # Every queue delivery gets a new run, including repeated fixed-seed jobs.
        return float("nan")

    def route(self, model, clip, positive, base_model, checkpoint, stage, seed, max_loras, replay_run, prompt=None, node_id=None, recipe=None, batch_attempt=''):
        graph = prompt or {}
        model_link = graph.get(str(node_id), {}).get("inputs", {}).get("model")
        if isinstance(model_link, list):
            loader = graph.get(str(model_link[0]), {}).get("inputs", {})
            loaded_name = loader.get("ckpt_name") or loader.get("unet_name")
            if isinstance(loaded_name, str):
                checkpoint = loaded_name
        if not checkpoint.strip() and not recipe:
            raise ValueError("Set checkpoint to the file loaded by the incoming MODEL.")
        context = " ".join(sorted(tokens(positive) - GENERIC))
        stack = []
        effective = positive
        if not recipe:
            with database() as db:
                prior, effects = history(db, checkpoint, context)
                replay = db.execute("SELECT * FROM runs WHERE id=?", (replay_run.strip(),)).fetchone() if replay_run.strip() else None
        if recipe:
            from .recipe_planner import validate_recipe
            planned = json.loads(recipe)
            profile = validate_recipe(planned)
            if isinstance(model_link,list) and graph.get(str(model_link[0]),{}).get('class_type')=='SceneMemoryRecipeCheckpoint':
                own_recipe=graph.get(str(node_id),{}).get('inputs',{}).get('recipe')
                loader_recipe=graph[str(model_link[0])]['inputs'].get('recipe')
                if own_recipe!=loader_recipe:
                    raise ValueError('Checkpoint loader and LoRA router require the same recipe connection.')
                checkpoint=planned['checkpoint']
            if replay_run.strip() or planned['checkpoint']!=checkpoint or planned['family']!=base_model or profile['stage']!=stage or positive!=planned['positive']:
                raise ValueError('Recipe does not match the incoming checkpoint, stage or prompt.')
            if graph:
                clip_link = graph.get(str(node_id),{}).get('inputs',{}).get('clip')
                clip_loader = graph.get(str(clip_link[0]),{}).get('inputs',{}) if isinstance(clip_link,list) else {}
                expected_encoder = profile['components'].get('text_encoders')
                bundled = (planned.get('version') == 2 and isinstance(clip_link,list)
                           and model_link and clip_link == [model_link[0],1])
                if (expected_encoder and clip_loader.get('clip_name') != expected_encoder) or (not expected_encoder and not bundled):
                    raise ValueError('Recipe requires the recorded text encoder on its incoming CLIP connection.')
            effective = planned['positive']
            positive = planned['neutral_scene']
            context = " ".join(sorted(tokens(positive) - GENERIC))
            seed = planned['seed']
            stack = planned['stack']
            for entry in stack:
                patched=apply(model,clip,Path(folder_paths.get_full_path('loras',entry['file'])),entry['model_strength'],entry['clip_strength'])
                if patched is None:
                    raise ValueError('Selected adapter patched no weights: '+entry['file'])
                model,clip=patched
        elif replay_run.strip():
            if replay is None or replay["checkpoint"] != checkpoint or replay["profile"] != base_model:
                raise ValueError("Replay requires a known run and its original checkpoint and base model.")
            positive, effective, context = replay["original"], replay["effective"], replay["context"]
            validate_scene(effective)
            stack = json.loads(replay["stack"])
            for entry in stack:
                if entry["stage"] != stage:
                    raise ValueError("Replay requires the original adapter stage.")
                resolved = folder_paths.get_full_path("loras", entry["file"])
                path = Path(resolved) if resolved else None
                if path is None or not stamp(path) or file_hash(path, stamp(path)) != entry["sha256"]:
                    path = next((Path(p) for name in folder_paths.get_filename_list("loras")
                                 if name.lower().endswith(".safetensors") and (p := folder_paths.get_full_path("loras", name))
                                 and stamp(Path(p)) and file_hash(Path(p), stamp(Path(p))) == entry["sha256"]), None)
                if path is None:
                    raise ValueError(f"Missing replay adapter {entry['file']}")
                patched = apply(model, clip, path, entry["model_strength"], entry["clip_strength"])
                if patched is None:
                    raise ValueError(f"Replay adapter did not patch any weights: {entry['file']}")
                model, clip = patched
        elif max_loras:
            validate_scene(positive)
            candidates = rank_candidates(positive, base_model, stage, checkpoint=checkpoint)
            covered = set()
            bumped = list(candidates)
            while bumped and len(stack) < max_loras:
                ranked = []
                for score, name, path, signature, data, hits in bumped:
                    if not hits - covered:
                        continue
                    sm, sc = data["strengths"]
                    digest = file_hash(path, signature) if prior or stack else ""
                    candidate = dict(file=name, sha256=digest, stage=stage, model_strength=sm, clip_strength=sc,
                                     matches=sorted(hits - covered), triggers=data["triggers"])
                    if digest in {x["sha256"] for x in stack} or not (sm or sc):
                        continue
                    preference = candidate_preference(candidate,stack,prior,effects)
                    ranked.append((score + preference, name, path, candidate, hits))
                if not ranked:
                    break
                score, name, path, entry, hits = max(ranked, key=lambda row: (row[0], row[1]))
                if score < 3:
                    break
                bumped = [c for c in bumped if c[1] != name]
                try:
                    entry["sha256"] = entry["sha256"] or file_hash(path, stamp(path))
                    patched = apply(model, clip, path, entry["model_strength"], entry["clip_strength"])
                except (OSError, RuntimeError, ValueError) as err:
                    logging.warning("Scene Memory: skipped adapter %s: %s", name, err)
                    continue
                if patched is None:
                    logging.warning("Scene Memory: adapter matched no loaded weights: %s", name)
                    continue
                model, clip = patched
                stack.append(entry)
                covered.update(hits)
                for trigger in entry["triggers"]:
                    if f" {phrase(trigger)} " not in f" {phrase(effective)} ":
                        effective += ", " + trigger
        validate_scene(effective)
        run = uuid.UUID(batch_attempt).hex if batch_attempt else uuid.uuid4().hex
        with database() as db:
            db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?)",
                       (run, base_model, checkpoint, context, positive, effective, json.dumps(stack), str(seed), json.dumps(prompt or {})))
        return model, clip, effective, run, json.dumps(dict(run=run, stack=stack), indent=2)


class TrackedSave(SaveImage):
    CATEGORY = "prompt/Scene Memory"

    @classmethod
    def INPUT_TYPES(cls):
        fields = super().INPUT_TYPES()
        fields["required"]["run"] = ("SCENE_MEMORY_RUN",)
        fields["required"]["primary_output"] = ("BOOLEAN", {"default": True})
        fields["hidden"]["node_id"] = "UNIQUE_ID"
        return fields

    def save_images(self, images, run, primary_output, filename_prefix="ComfyUI", prompt=None, extra_pnginfo=None, node_id=""):
        node = hashlib.sha256(str(node_id).encode()).hexdigest()[:12]
        name = re.sub(r"[^\w-]+", "_", filename_prefix.replace("\\", "/").split("/")[-1])[:72]
        prefix = f"SceneMemory/{run}/{node}/{name}_%batch_num%"
        with database() as db:
            db.execute("INSERT OR IGNORE INTO saves VALUES(?,?,?,?)", (run, node, prefix, int(primary_output)))
        result = super().save_images(images, prefix, prompt, extra_pnginfo)
        with database() as db:
            for i, item in enumerate(result["ui"]["images"]):
                db.execute("INSERT OR IGNORE INTO outputs(run,node,batch,file) VALUES(?,?,?,?)",
                           (run, node, i, Path(item["subfolder"], item["filename"]).as_posix()))
        return result


class TrackedVideo:
    CATEGORY = "prompt/Scene Memory"
    FUNCTION = "save_video"
    OUTPUT_NODE = True
    RETURN_TYPES = ("VIDEO",)

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"video": ("VIDEO",), "run": ("SCENE_MEMORY_RUN",),
                             "filename_prefix": ("STRING", {"default": "video"}),
                             "primary_output": ("BOOLEAN", {"default": True})},
                "hidden": {"prompt": "PROMPT", "extra_pnginfo": "EXTRA_PNGINFO", "node_id": "UNIQUE_ID"}}

    def save_video(self, video, run, filename_prefix, primary_output, prompt=None, extra_pnginfo=None, node_id=""):
        node = hashlib.sha256(str(node_id).encode()).hexdigest()[:12]
        name = re.sub(r"[^\w-]+", "_", filename_prefix.replace("\\", "/").split("/")[-1])[:72] or "video"
        relative = Path("SceneMemory", run, node, name + ".mp4")
        with database() as db:
            db.execute("INSERT OR IGNORE INTO saves VALUES(?,?,?,?)",
                       (run, node, relative.as_posix(), int(primary_output)))
            saved = db.execute("SELECT prefix FROM saves WHERE run=? AND node=?", (run, node)).fetchone()
            relative = Path(saved["prefix"])
        path = Path(folder_paths.get_output_directory()) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.is_file():
            temp = path.with_name(f".{path.stem}-{uuid.uuid4().hex}.mp4")
            metadata = None if args.disable_metadata else {**(extra_pnginfo or {}), "prompt": prompt}
            try:
                video.save_to(str(temp), format=Types.VideoContainer.MP4, codec=Types.VideoCodec.H264,
                              metadata=metadata)
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
        with database() as db:
            db.execute("INSERT OR IGNORE INTO outputs(run,node,batch,file) VALUES(?,?,0,?)",
                       (run, node, relative.as_posix()))
        return {"ui": {"gifs": [{"filename":path.name,"subfolder":relative.parent.as_posix(),
                                 "type":"output","format":"video/mp4"}]}, "result": (video,)}


def reconcile(db, run=None):
    root = Path(folder_paths.get_output_directory())
    query = 'SELECT run,node,prefix FROM saves' + (' WHERE run=?' if run else '')
    for save in db.execute(query, (run,) if run else ()).fetchall():
        prefix = root / save["prefix"]
        present = {row[0] for row in db.execute("SELECT batch FROM outputs WHERE run=? AND node=?", (save["run"],save["node"]))}
        if prefix.suffix == ".mp4":
            if 0 not in present and prefix.is_file():
                db.execute("INSERT OR IGNORE INTO outputs(run,node,batch,file) VALUES(?,?,0,?)",
                           (save["run"],save["node"],save["prefix"]))
            continue
        pattern = re.compile(re.escape(prefix.name).replace(re.escape("%batch_num%"), r"(\d+)") + r"_\d+_\.png$")
        for file in sorted(prefix.parent.glob("*.png")):
            match = pattern.fullmatch(file.name)
            if not match or int(match[1]) in present:
                continue
            try:
                with Image.open(file) as img:
                    img.verify()
            except (OSError, SyntaxError):
                continue
            batch = int(match[1])
            db.execute("INSERT OR IGNORE INTO outputs(run,node,batch,file) VALUES(?,?,?,?)",
                       (save["run"],save["node"],batch,file.relative_to(root).as_posix()))
            present.add(batch)


def register_routes():
    routes = PromptServer.instance.routes
    from .writer_preview import register_preview_routes
    register_preview_routes(PromptServer.instance)
    from .batch_routes import register_batch_routes
    register_batch_routes(PromptServer.instance)

    @routes.get("/scene-memory/last-writer-batch")
    async def last_writer_batch(request):
        from . import library
        return web.json_response({"receipts": library().last_writer_batch(request.query.get("profile", "Anima"))})

    @routes.get("/scene-memory/review")
    async def gallery(request):
        return web.FileResponse(Path(__file__).with_name("rating.html"))

    @routes.get("/scene-memory/review/video")
    async def gallery_video(request):
        with database() as db:
            row = db.execute("SELECT file FROM outputs WHERE run=? AND node=? AND batch=0",
                             (request.query.get("run", ""), request.query.get("node", ""))).fetchone()
        root = Path(folder_paths.get_output_directory()).resolve()
        if row:
            video = (root / row["file"]).resolve()
            if video.is_relative_to(root) and video.suffix == ".mp4" and video.is_file():
                return web.FileResponse(video, headers={"Content-Type":"video/mp4"})
        raise web.HTTPNotFound()

    @routes.get("/scene-memory/review/adapter-preview")
    async def adapter_preview(request):
        name = request.query.get("file", "")
        if name not in folder_paths.get_filename_list("loras"):
            raise web.HTTPNotFound()
        resolved = folder_paths.get_full_path("loras", name)
        if resolved:
            path = Path(resolved)
            for suffix in (".preview.png", ".preview.jpg", ".png", ".jpeg", ".jpg", ".webp"):
                preview = path.with_suffix(suffix)
                if preview.is_file():
                    return web.FileResponse(preview)
        raise web.HTTPNotFound()

    @routes.get("/scene-memory/review/outputs")
    async def outputs(request):
        try:
            page = max(0, int(request.query.get("page", 0)))
        except ValueError:
            raise web.HTTPBadRequest()
        with database() as db:
            reconcile(db)
            rows = db.execute("""SELECT o.*,s.primary_output,r.stack,r.effective FROM outputs o
              JOIN saves s ON o.run=s.run AND o.node=s.node JOIN runs r ON r.id=o.run
              WHERE (?=1 OR s.primary_output=1) AND (?=1 OR o.rating IS NULL)
              ORDER BY o.rowid DESC LIMIT 48 OFFSET ?""",
                (request.query.get("stages") == "1", request.query.get("rated") == "1", page*48)).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            p = Path(item.pop("file"))
            item["image_name"], item["subfolder"] = p.name, "" if p.parent == Path(".") else p.parent.as_posix()
            item["media"] = "video" if p.suffix == ".mp4" else "image"
            if item["media"] == "video":
                item["url"] = "/scene-memory/review/video?" + urllib.parse.urlencode(dict(run=item["run"], node=item["node"]))
            else:
                item["url"] = "/view?" + urllib.parse.urlencode(dict(filename=p.name, subfolder=p.parent.as_posix(), type="output"))
            item["stack"] = json.loads(item["stack"])
            result.append(item)
        return web.json_response(result)

    routes.post("/scene-memory/review/rate")(rate_handler)
    routes.get("/scene-memory/writer/ratings")(ratings_handler)

    @routes.get("/scene-memory/review/rating-buttons.js")
    async def rating_buttons(request):
        return web.FileResponse(Path(__file__).with_name("rating_buttons.js"))


def recipes_dir():
    return Path(folder_paths.get_user_directory()) / "scene_memory" / "recipes"


async def rate_handler(request):
    """Old body {rating, run, node, batch} or new {image_name, subfolder, recipe_id?, rating, note?, model_b?}."""
    try:
        body = await request.json()
    except ValueError:
        raise web.HTTPBadRequest(text="Send JSON.")

    def save():
        with database() as db:
            try:
                return ratings.apply_rating(db, body, recipes_dir())
            except ratings.UnknownImage:
                if not isinstance(body, dict) or "image_name" not in body:
                    raise
                reconcile(db)  # a fresh render may not be listed yet
                return ratings.apply_rating(db, body, recipes_dir())
    try:
        stored = await asyncio.to_thread(save)
    except ratings.RatingError as exc:
        raise web.HTTPBadRequest(text=str(exc))
    except ratings.UnknownImage:
        raise web.HTTPNotFound(text="That image is not saved here.")
    _style_stars(body, stored)
    return web.json_response({"rating": stored})


def _style_stars(body, stored):
    """Pass a stored rating on to the style score row of that image (style_wire.rate_render) in a background thread, so
    the rating reply never waits. Returns the thread, or None when the rating was cleared."""
    if stored is None:
        return None
    from . import style_wire

    def work():
        try:
            if "image_name" in body:
                path = ratings._join(body["image_name"], (body.get("subfolder") or "").replace("\\", "/").strip("/"))
            else:
                with database() as db:
                    row = db.execute("SELECT file FROM outputs WHERE run=? AND node=? AND batch=?",
                                     (body["run"], body["node"], body["batch"])).fetchone()
                path = row["file"] if row else None
            if path:
                style_wire.rate_render(folder_paths.get_user_directory(), folder_paths.get_output_directory(), path, stored)
        except (OSError, ValueError, RuntimeError, KeyError, sqlite3.Error) as exc:
            logging.warning("Scene Memory: style score of a rating skipped: %s", exc)
    thread = threading.Thread(target=work, daemon=True, name="style-stars")
    thread.start()
    return thread


async def ratings_handler(request):
    try:
        low, high = int(request.query.get("min", 1)), int(request.query.get("max", 10))
        limit = min(1000, max(1, int(request.query.get("limit", 100))))
    except ValueError:
        raise web.HTTPBadRequest(text="min, max and limit are whole numbers.")

    def read():
        with database() as db:
            ratings.migrate(db, recipes_dir())
            return ratings.list_ratings(db, low, high, limit)
    return web.json_response(await asyncio.to_thread(read))


UNWIRED = object()


class PromptSource:
    CATEGORY = "prompt/Scene Memory"
    FUNCTION = "generate"
    RETURN_TYPES = ("STRING",)

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"source": (["Jinja2", "AI", "Original randomizer", "Scene Memory / fallback"],),
                             "seed": ("INT", {"default": 1, "min": 0, "max": 0xffffffffffffffff}),
                             "profile": (["Anima", "General still", "Krea 2", "MOSS-Image", "Wan 2.2", "Other video"],)},
                "optional": {"scene_count": ("INT", {"default": 1, "min": 1, "max": 100}),
                             "remix_chance": ("INT", {"default": 70, "min": 0, "max": 100}),
                             "max_swaps": ("INT", {"default": 2, "min": 1, "max": 3}),
                             "saved_receipt": ("INT", {"default": 0, "min": 0, "max": 0x7fffffff, "advanced": True}),
                             "fallback": ("STRING", {"lazy": True, "forceInput": True}),
                             "ai": ("STRING", {"lazy": True, "forceInput": True}),
                             "original": ("STRING", {"lazy": True, "forceInput": True})}}

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return float("nan")

    def check_lazy_status(self, source, seed, profile, fallback=UNWIRED, ai=UNWIRED,
                          original=UNWIRED, saved_receipt=0, **controls):
        from . import library
        if saved_receipt:
            return []
        if source == "AI":
            return ["ai"] if ai is None else []
        if source == "Original randomizer":
            return ["original"] if original is None else (["fallback"] if original is UNWIRED and fallback is None else [])
        if source in {"Jinja2", "Scene Memory / fallback"} and library().has_approved(profile):
            return []
        return ["fallback"] if fallback is None else []

    def generate(self, source, seed, profile, fallback=None, ai=None, original=None,
                 scene_count=1, remix_chance=70, max_swaps=2, saved_receipt=0, render_profile=None):
        from . import library
        if saved_receipt:
            return (library().saved_prompt(saved_receipt, profile),)
        if source in {"Jinja2", "Scene Memory / fallback"}:
            rows, _ = live_catalog(library(), profile, remix_chance, max_swaps, render_profile)
            if rows:
                return (render_catalog(rows, remix_chance, random.Random(seed), max_swaps),)
        text = ai if source == "AI" else (original or fallback if source == "Original randomizer" else fallback)
        if not text or not text.strip():
            raise ValueError("Selected scene source has no prompt.")
        return (text,)


class Variation:
    CATEGORY = "prompt/Scene Memory"
    FUNCTION = "finish"
    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("positive_prompt", "lighting_added", "variation")
    LIGHT = re.compile(r"\b(?:light\w*|luminous|illuminat\w*|sunlight|sunlit|moonlight|moonlit|chiaroscuro|backlit|sidelit|lit|shadows)\b", re.I)
    LOOK = re.compile(r"\b(?:linework|shading|painterly|impasto|illustration|photograph\w*|render\w*|ink wash|brush\w*|watercolor|anime|sketch|medium format)\b", re.I)
    FOCUS = re.compile(r"\b(?:bokeh|depth of field|focus|grain|tilt[- ]shift)\b", re.I)

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"mode": (["Off", "Finish only", "Light + finish"],),
                             "seed": ("INT", {"default": 1, "min": 0, "max": 0xffffffffffffffff}),
                             "scene": ("STRING", {"forceInput": True})}}

    def finish(self, mode, seed, scene):
        rng = random.Random(seed)
        lighting = ""
        added = []
        if mode == "Light + finish" and not self.LIGHT.search(scene):
            # Neutral treatments still fit night, indoor and outdoor settings.
            lighting = rng.choice(["soft sidelighting", "diffused light", "subtle ambient light"])
            added.append(lighting)
        if mode != "Off":
            if not self.LOOK.search(scene):
                added.append(rng.choice(["painterly linework", "cel shading", "ink wash"]))
            if not self.FOCUS.search(scene):
                added.append(rng.choice(["subtle film grain", "soft background bokeh", "gentle background separation"]))
        positive = ", ".join([scene.rstrip(" ,\n"), *added]) if added else scene
        return positive, lighting, ", ".join(added) or "No variation added"
