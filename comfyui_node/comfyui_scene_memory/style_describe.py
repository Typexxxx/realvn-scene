"""A short written description of a reference picture, by the local vision model.

The booru tagger reads anime well and photos, 3D renders and in-between art poorly, so for those pictures the
style picker asks this once and the text rides in the look (reference_look caches it by the picture's hash, so no
later turn asks again). It runs on the CPU with keep_alive 0 and is unloaded right after, so ComfyUI keeps the GPU.
The request itself is vision_analysis's (inference lock, thumbnail, unload).
"""
import json
from pathlib import Path

MODEL = "qwen3-vl:8b-instruct"
WORDS = 60
PROMPT = ("Describe the main person in this picture in about 60 words, as a note for an artist who must draw her again: "
          "hair colour, length and style, eye colour, face shape and expression, body build, skin tone, and the picture "
          "style (photo, 3D render, semi-realistic or painted). Leave out her clothes, pose and the background. Plain "
          "words. Do not name her and do not copy text from the picture. Return JSON with the string field description.")
SCHEMA = {"type": "object", "properties": {"description": {"type": "string", "maxLength": 700}},
          "required": ["description"], "additionalProperties": False}


def describe(image_path, ask=None) -> str:
    """The description, cut to WORDS words. Raises RuntimeError when the model is not there, does not answer, or
    answers something else (the caller logs one line and goes on without it). `ask(data, model, prompt, schema)`
    is the vision request (default: vision_analysis's)."""
    from . import vision_analysis
    ask = ask or vision_analysis._request_image_analysis
    try:
        reply = ask(Path(image_path).read_bytes(), MODEL, PROMPT, SCHEMA)
        value = json.loads(reply.get("message", {}).get("content", ""))
    except (OSError, ValueError, AttributeError) as exc:
        raise RuntimeError(f"{MODEL} gave no description: {exc}") from exc
    text = value.get("description") if isinstance(value, dict) else None
    words = text.split() if isinstance(text, str) else []
    if not words:
        raise RuntimeError(f"{MODEL} answered without a description.")
    return " ".join(words[:WORDS])
