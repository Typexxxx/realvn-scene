"""Inventory and versioned profiles for the Writer-only ComfyUI graph."""
import hashlib
import json
import math
import re
from pathlib import Path

import folder_paths
from . import model_settings
from .model_cards import CardStore

WORKFLOW = Path(__file__).with_name("Scene Memory Writer.json")
CATEGORIES = ("checkpoints", "diffusion_models", "vae", "text_encoders")
PRIMARY = CATEGORIES[:2]
TEMPLATES = {
    "Anima": ("stable_diffusion", "anima", "wan16"),
    "Krea 2": ("krea2", "krea2", "wan16"),
    "General still": ("stable_diffusion", None, "sd4"),
}
LABELS = {"anima":"Anima", "krea2":"Krea 2", "sdxl":"General still",
          "sd1.5":"General still", "moss-image":"MOSS-Image"}
# Recommended by the Anima model card; the built-in Anima render profiles use the same list.
NEGATIVES = {"Anima":"worst quality, low quality, score_1, score_2, score_3, artist name, blurry, jpeg artifacts, chromatic aberration"}
BLOCKED = {
    "MOSS-Image": "MOSS-Image requires the moss_image loader type, a compatible Qwen3.5 encoder, and a FLUX.2 small VAE. This installation does not expose that setup.",
    "SeedVR2": "SeedVR2 is an upscaler, so it needs an input image rather than a text-to-image graph.",
    "Unknown": "Family is unresolved. Choose a compatible loader template to attempt a test.",
}


def header(path):
    if path.suffix.casefold() == ".safetensors":
        try:
            with path.open("rb") as stream:
                length = int.from_bytes(stream.read(8), "little")
                if 0 < length <= 12_000_000:
                    return json.loads(stream.read(length))
        except (OSError, ValueError):
            pass
    return {}


def detect(tensors, base=""):
    keys = set(tensors)
    if any(k.endswith("llm_adapter.blocks.0.cross_attn.q_proj.weight") for k in keys):
        return "Anima"
    if any(k.endswith("txtfusion.projector.weight") for k in keys):
        return "Krea 2"
    if any(k.endswith("video_head_modulation.weight") for k in keys):
        return "MOSS-Image"
    if {"blocks.0.attn.proj_out.vid.weight_scale", "blocks.0.attn.proj_out.txt.weight_scale"} <= keys:
        return "SeedVR2"
    if any(k.endswith("input_blocks.0.0.weight") for k in keys):
        return "General still"
    from .resource_index import family
    metadata = tensors.get("__metadata__") or {}
    if isinstance(metadata, dict):
        for item in (metadata.get("modelspec.architecture"), metadata.get("architecture"),
                     metadata.get("ss_base_model_version"), base):
            result = LABELS.get(family(item))
            if result:
                return result
    return "Unknown"


def component_kind(category, tensors):
    if category == "vae":
        shape = tensors.get("conv1.weight", {}).get("shape")
        if shape == [32, 32, 1, 1, 1]:
            return "wan16"
        shape = tensors.get("decoder.conv_in.weight", {}).get("shape", [])
        if len(shape) == 4 and shape[1] == 4:
            return "sd4"
    elif category == "text_encoders":
        shape = tensors.get("model.embed_tokens.weight", {}).get("shape")
        if shape == [151936, 1024]:
            return "anima"
        if shape == [151936, 2560]:
            return "krea2"
    return None


def settings(body, samplers, schedulers):
    if not isinstance(body, dict):
        raise ValueError("Enter render settings.")
    for field, low, high in (("steps",1,150), ("width",64,4096), ("height",64,4096)):
        value = body.get(field)
        if type(value) is not int or not low <= value <= high or (field != "steps" and value % 8):
            raise ValueError(f"Invalid {field}. Dimensions must be multiples of 8.")
    cfg = body.get("cfg")
    if type(cfg) not in (int,float) or not math.isfinite(cfg) or not 0 <= cfg <= 30:
        raise ValueError("CFG must be between 0 and 30.")
    if body.get("sampler") not in samplers or body.get("scheduler") not in schedulers:
        raise ValueError("Choose a sampler and scheduler installed in ComfyUI.")
    return {key:body[key] for key in ("steps","cfg","width","height","sampler","scheduler")}


def workflow():
    return json.loads(WORKFLOW.read_text(encoding="utf-8"))


def template_hash():
    return hashlib.sha256(WORKFLOW.read_bytes()).hexdigest()


def compile_graph(recipe):
    graph = workflow()["extra"]["scene_memory_api"]
    components, controls = recipe["components"], recipe["settings"]
    checkpoint, family = recipe["checkpoint"], recipe["family"]
    if "checkpoints" in components:
        graph["1"] = {"class_type":"CheckpointLoaderSimple","inputs":{"ckpt_name":checkpoint}}
    else:
        graph["1"]["inputs"]["unet_name"] = checkpoint
    router = graph["4"]["inputs"]
    if "text_encoders" in components:
        graph["2"]["inputs"].update(clip_name=components["text_encoders"], type=TEMPLATES[family][0])
    else:
        del graph["2"]
        router["clip"] = ["1",1]
    if "vae" in components:
        graph["3"]["inputs"]["vae_name"] = components["vae"]
    else:
        del graph["3"]
        graph["9"]["inputs"]["vae"] = ["1",2]
    graph["5"]["inputs"]["value"] = recipe["positive"]
    graph["7"]["inputs"]["text"] = recipe["negative"]
    router.update(checkpoint=checkpoint, base_model=family, seed=recipe["seed"], recipe=json.dumps(recipe))
    graph["8"]["inputs"].update(seed=recipe["seed"], steps=controls["steps"], cfg=controls["cfg"],
                                sampler_name=controls["sampler"], scheduler=controls["scheduler"])
    graph["11"]["inputs"].update(width=controls["width"], height=controls["height"])
    return graph


class WriterProfiles:
    def __init__(self, directory=None):
        self.cards = CardStore(directory if directory is not None else
                               Path(folder_paths.get_user_directory()) / "scene_memory")
        self.store = self.cards.store
        with self.store.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS writer_profile_revisions (
                    id TEXT PRIMARY KEY, spec TEXT NOT NULL, proof TEXT);
                CREATE TABLE IF NOT EXISTS writer_profile_tests (
                    recipe TEXT PRIMARY KEY, profile TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS writer_profile_preferences (
                    checkpoint INTEGER PRIMARY KEY, profile TEXT NOT NULL);
            """)

    def identity(self, category, name):
        # IDs follow the bytes, as model cards do. The hash is reused until the file changes.
        from .resource_index import ResourceIndex
        path = Path(folder_paths.get_full_path(category,name))
        digest = ResourceIndex(self.store, "").verified_hash({"path":str(path),"stamp":ResourceIndex.stamp(path)})
        return self.cards.asset_id(category,name,digest)

    def catalog(self):
        from .resource_index import ResourceIndex
        files, _, _ = ResourceIndex(self.store, "").snapshot()
        indexed = {str(Path(row["path"]).resolve()).casefold():row for row in files}
        rows, seen = [], set()
        for category in CATEGORIES:
            for name in sorted(folder_paths.get_filename_list(category), key=str.casefold):
                resolved = folder_paths.get_full_path(category,name)
                if not resolved:
                    continue
                path = Path(resolved)
                key = str(path.resolve()).casefold()
                seen.add(key)
                asset = indexed.get(key,{})
                row = {"category":category,"name":name,"installed":True,
                       "source":"ComfyUI + inventory" if asset else "ComfyUI"}
                tensors = header(path)
                if category in PRIMARY:
                    family = detect(tensors,asset.get("base_model",""))
                    row.update(family=family, reason=BLOCKED.get(family,""))
                    try:
                        row["id"] = self.identity(category,name)
                    except (OSError, ValueError) as exc:
                        row.update(installed=False, reason=str(exc))
                else:
                    row["component"] = component_kind(category,tensors)
                rows.append(row)
        for key, asset in indexed.items():
            if key in seen or asset.get("category") == "loras":
                continue
            if asset.get("category") not in (*CATEGORIES,"unet","clip"):
                continue
            rows.append({"category":asset["category"],"name":asset["name"],"installed":False,
                         "source":"Inventory","reason":"No matching installed ComfyUI loader input."})
        return rows

    @staticmethod
    def default_profile(asset, inventory):
        family = asset["family"]
        template = TEMPLATES.get(family)
        if not template or not asset["installed"]:
            return None
        settings = {"sampler":"euler","scheduler":"simple","steps":20,"cfg":4,"width":832,"height":1216}
        # The user's sheet (community-observed starting points) replaces each default it covers.
        sheet = model_settings.load().model(asset["name"]) or {}
        settings.update({field:sheet[field] for field in settings if field in sheet})
        result = {"checkpoint_id":asset["id"],"family":family,"remember":False,"settings":settings}
        if family == "General still":
            return result if asset["category"] == "checkpoints" else None
        for category, kind in (("text_encoders",template[1]),("vae",template[2])):
            matches = [row["name"] for row in inventory if row["category"] == category
                       and row["installed"] and row.get("component") == kind]
            if not matches:
                return None
            result[category] = "qwen_image_vae.safetensors" if "qwen_image_vae.safetensors" in matches else matches[0]
        return result

    @staticmethod
    def choose_id(raw, eligible):
        value = json.loads(raw)
        identity = value.get("checkpoint_id") if isinstance(value,dict) else None
        if type(identity) is not int or identity not in eligible:
            raise ValueError("The Writer returned a checkpoint ID outside the installed eligible profiles.")
        return eligible[identity]

    def save(self, body):
        from comfy.samplers import KSampler
        from .routing import file_hash, stamp
        if not isinstance(body,dict) or type(body.get("checkpoint_id")) is not int:
            raise ValueError("Choose a numeric checkpoint ID.")
        remember = body.get("remember",True)
        if type(remember) is not bool:
            raise ValueError("Invalid Writer profile preference.")
        inventory = self.catalog()
        selected = next((row for row in inventory if row.get("id")==body["checkpoint_id"]),None)
        if selected is None:
            raise ValueError("The selected checkpoint is no longer installed.")
        detected = selected["family"]
        family = body.get("family") or detected
        if family not in TEMPLATES or detected not in ("Unknown",family):
            raise ValueError(selected["reason"] or "The selected loader family conflicts with the model signature.")
        render = settings(body.get("settings"),KSampler.SAMPLERS,KSampler.SCHEDULERS)
        if family in ("Anima","Krea 2") and (render["width"] % 16 or render["height"] % 16):
            raise ValueError("This Writer template requires dimensions divisible by 16.")
        category, name = selected["category"], selected["name"]
        components = {category:name}
        _, encoder_kind, vae_kind = TEMPLATES[family]
        for field, asset_kind in (("text_encoders",encoder_kind),("vae",vae_kind)):
            value = body.get(field)
            if not value and family == "General still" and category == "checkpoints":
                continue
            component = next((row for row in inventory if row["category"]==field and row["name"]==value and row["installed"]),None)
            if component is None:
                raise ValueError(f"Choose an installed {field} component for this model.")
            if asset_kind is None or component["component"] != asset_kind:
                raise ValueError(f"{value} does not match the {family} {field} template.")
            components[field] = value
        hashes = {}
        for group, name_in_group in components.items():
            path = Path(folder_paths.get_full_path(group,name_in_group))
            hashes[group] = file_hash(path,stamp(path))
        spec = {"checkpoint_id":selected["id"],"checkpoint":name,"family":family,"stage":"",
                "modality":"image","components":components,"component_hashes":hashes,
                "settings":render,"negative":NEGATIVES.get(family,""),"template_sha256":template_hash()}
        value = json.dumps(spec,sort_keys=True)
        identity = "writer-"+hashlib.sha256(value.encode()).hexdigest()[:32]
        with self.store.connection() as db:
            db.execute("INSERT OR IGNORE INTO writer_profile_revisions(id,spec) VALUES(?,?)",(identity,value))
            if remember:
                db.execute("INSERT INTO writer_profile_preferences VALUES(?,?) ON CONFLICT(checkpoint) DO UPDATE SET profile=excluded.profile",
                           (selected["id"],identity))
        return self.get(identity)

    def list(self):
        with self.store.connection() as db:
            rows = db.execute("""SELECT p.id,p.spec,p.proof,(w.profile IS NOT NULL) AS preferred
                FROM writer_profile_revisions p LEFT JOIN writer_profile_preferences w ON p.id=w.profile
                ORDER BY p.rowid DESC""").fetchall()
        return [self.describe(row) for row in rows]

    def get(self, identity):
        with self.store.connection() as db:
            row = db.execute("""SELECT p.id,p.spec,p.proof,(w.profile IS NOT NULL) AS preferred
                FROM writer_profile_revisions p LEFT JOIN writer_profile_preferences w ON p.id=w.profile
                WHERE p.id=?""",(identity,)).fetchone()
        if row is None:
            raise ValueError("Unknown Writer profile revision.")
        return self.describe(row)

    @staticmethod
    def describe(row):
        from .routing import stamp
        value = json.loads(row["spec"])
        proof = json.loads(row["proof"]) if row["proof"] else None
        missing = [name for kind,name in value["components"].items() if not folder_paths.get_full_path(kind,name)]
        current = value["template_sha256"] == template_hash() and not missing
        verified = bool(current and proof and all(
            stamp(Path(folder_paths.get_full_path(kind,name))) == tuple(proof["stamps"][kind])
            for kind,name in value["components"].items()))
        return {**value,"id":row["id"],"enabled":current,"validated":verified,"preferred":bool(row["preferred"]),"missing":missing,
                "prompt_contract":"Anima illustration tags and visual prose." if value["family"]=="Anima"
                                  else "Natural-language visual description."}

    def track(self, recipe):
        with self.store.connection() as db:
            db.execute("INSERT OR IGNORE INTO writer_profile_tests VALUES(?,?)",(recipe["id"],recipe["profile_id"]))

    def discard(self, identity):
        with self.store.connection() as db:
            db.execute("DELETE FROM writer_profile_tests WHERE recipe=?",(identity,))

    def pending(self):
        with self.store.connection() as db:
            return db.execute("SELECT recipe,profile FROM writer_profile_tests ORDER BY rowid DESC").fetchall()

    def promote(self, recipe, image):
        from .recipe_planner import validate_recipe
        from .routing import stamp
        profile = validate_recipe(recipe)
        proof = {"recipe":recipe["id"],"image":image,"stamps":{group:stamp(Path(folder_paths.get_full_path(group,name)))
                 for group,name in profile["components"].items()}}
        with self.store.connection() as db:
            db.execute("UPDATE writer_profile_revisions SET proof=? WHERE id=?",(json.dumps(proof),profile["id"]))
            db.execute("DELETE FROM writer_profile_tests WHERE recipe=?",(recipe["id"],))

