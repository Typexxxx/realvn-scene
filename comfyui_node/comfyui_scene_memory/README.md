# Scene Memory for ComfyUI

Custom nodes and local web pages for writing image prompts with a local language model, keeping a library of the scenes you wrote, remixing them without a model, and rating the results so LoRA choice improves over time. Defaults are for a general audience: the writer rates its prompt "safe" unless your request asks for more, and every character is written as an adult.

It runs on your own machine. The writer calls Ollama at `127.0.0.1:11434`. Some optional features contact Civitai to read model information or previews.

## Install

1. Copy the `comfyui_scene_memory` folder into `ComfyUI/custom_nodes/` and restart ComfyUI. The nodes appear under **prompt > Scene Memory**.
2. ComfyUI normally supplies Jinja2. If the import log reports it missing, install `requirements.txt` with ComfyUI's Python.

## What you need

| For | Needed |
|---|---|
| Recording, remixing, review | Nothing beyond ComfyUI. |
| The local writer | [Ollama](https://ollama.com) running, with a text model. The default name is `qwen3.5:9b`; any model shown by `ollama list` can be chosen. |
| Describing reference pictures (optional) | An Ollama vision model. Defaults: `qwen3-vl:8b-instruct` (style), `qwen3-vl:4b-instruct` (LoRA cards). |
| The shipped render workflows (optional) | The node packs ComfyUI-Impact-Pack, ComfyUI-Impact-Subpack, ComfyUI-KJNodes, ComfyUI-Custom-Scripts and comfyui-dynamicprompts, plus the model files listed in each `*.profile.json` in your usual ComfyUI model folders. |
| Booru tagger (optional) | PixAI files `model.safetensors` and `config.json` in `ComfyUI/models/booru_tagger/pixai/` (runs on torch), or CL Tagger v2 files `model.onnx`, `model.onnx.data` and `model_vocabulary.json` in `ComfyUI/models/booru_tagger/cl_tagger_v2/` (needs `onnxruntime`). |
| Style matching (optional) | The CSD ViT-L checkpoint as `ComfyUI/models/style_embed/CSD-ViT-L/pytorch_model.bin`. |
| Cut-out sprites (optional) | `rembg` and its `isnet-anime` and `birefnet-general` model files. |

Nothing above is downloaded for you, and no model is included.

### Render profiles

A profile (`*.profile.json`) pairs a workflow with model files. A profile is offered only when its files are found, its workflow is unchanged and it has a `smoke_prompt_id`, the ComfyUI prompt id of one successful test render.

- `anima-baseline` ships with one, and records the hash of the checkpoint it was tested with.
- `anima-full`, `krea-full` and `moss-full` ship **disabled and not validated**. `krea-2-turbo.safetensors` and `moss-image.safetensors` are placeholder names: put your own checkpoint names in the profile, render once, then fill in `smoke_prompt_id`.

`model_cards_pilot.json` lists the LoRAs to test for the model cards page. It is empty; add your own as `{"file": "folder/name.safetensors", "type": "style"}` (types: concept, style, character, pose).

### Optional files of your own

In `<ComfyUI user directory>/scene_memory/`: `model_settings.json` (per-model sampler settings), `characters.json` (character sheet), `train.jsonl` (worked examples for the writer). A `WRITER_PROMPT.md` next to `chat_prompt.py`, with `## Job`, `## Examples`, `## Format` and similar headings, replaces parts of the chat writer's built-in instructions.

## Nodes

Writer Brief, Local Ollama Writer, Record, Remix, Export Jinja, Review, Write Scene Catalog, Plan validated recipe, Load recipe checkpoint, Route LoRAs, Save Rated Image, Save Rated Video, Variation Roll, Prompt Source, Record When Used (all prefixed "Scene Memory").

## Pages

With ComfyUI running (port 8188 by default):

- `/scene-memory/writer`: try the writer, compare drafts, save guidance and corrected examples.
- `/scene-memory/batches`: prepare and render recoverable scene batches.
- `/scene-memory/review`: rate and review saved outputs.

## First run

1. Drop `example_workflows/01_demo_capture.json` on the canvas and click **Run** once. This adds four sample scenes to **General still** in your local library.
2. Drop `02_remix.json` on a new tab and run it to remix one of them.
3. For AI-written scenes open `03_local_writer.json`, enter an idea, choose your model, and connect **Record > positive_prompt** to your image or video workflow.

## Three ways to use it

| Goal | Connections |
|---|---|
| Archive the prompt from an existing graph | Connect its final text or LLM response to **Record → response**. Select the profile. Send **positive_prompt** to the text encoder. |
| Generate a scene and learn the writer's categories | **Writer Brief → your writer → Record**. Also connect **writer_brief** and **profile** from Writer Brief to Record's optional inputs. |
| Generate entirely from memory | **Remix → positive text input**. Use the image seed to vary the image and the Remix seed to vary the prompt. |

For ten new scenes, queue ten executions with the writer seed set to randomize or increment. A latent batch size of ten can reuse one prompt for all ten images. To keep the writer out of memory during heavy renders, run the writing graph first and then unload your Ollama model with `ollama stop MODEL_NAME`. To render those exact scenes, connect **Review → recorded_positive_prompt** to your encoder and choose each valid receipt ID. A Remix swap chance of 0 instead samples original approved prompts with replacement.

## What gets recorded

Every execution of **Record** adds a receipt containing the incoming STRING exactly as delivered, the timestamp, the selected profile, and the optional writer instruction. The library lives in `<ComfyUI user directory>/scene_memory/library.sqlite3`. It is shared by workflows using that ComfyUI user directory. Back up that file while ComfyUI is closed.

Repeated deliveries have separate receipts. For learning, the same prompt within a profile counts once after case and whitespace normalization. A repeated delivery preserves the scene's review state. The archive covers text that reaches the node, including cached upstream text. An upstream failure before text delivery has no response to archive. For a malformed JSON response, Record saves the exact text, reports the receipt ID, and stops downstream rendering.

Select **hold for review** on Record to archive new scenes pending a decision. In **Review**, ID 0 with **inspect** lists totals and the most recent 20 receipts. Enter any receipt ID to inspect the exact response, annotation, category names, and writer instruction. **Approve** or **exclude** changes that unique scene's eligibility for both remixing and writer examples. Connect **library_report** or **original_response** to ComfyUI's **Preview as Text** node.

## How the writer labels a scene

Writer Brief requests one JSON object per reply. Only the `prompt` string goes to the image encoder. The `scene` is a plain-language description for future reference. Aspect names are open-ended, and values quote exact spans of the positive prompt. For example:

```json
{
  "prompt": "Mara sits beside the ferry window under amber cabin light. Salt crystals trace the glass.",
  "scene": "An adult commuter rests by the ferry window. Amber light picks out salt on the glass.",
  "aspects": {
    "character": "Mara",
    "pose": "sits",
    "setting": "ferry window",
    "lighting": "amber cabin light",
    "window_detail": "Salt crystals trace the glass."
  },
  "contexts": ["night ferry commute"]
}
```

The included Ollama writer uses an array of `{"category":"lighting","excerpt":"amber cabin light"}` objects. The recorder also accepts the mapping shown above. An aspect may hold several separate excerpts. The node normalizes names and a small set of aliases, including `location` to `setting`. New names such as `window_detail` become available immediately. A repeated, overlapping, or paraphrased excerpt can still be inspected as an annotation. Remixing uses only excerpts with one unambiguous position. Ordinary pasted prose is archived intact. For plain comma-separated tags, a small deterministic vocabulary can also recognize categories such as pose, framing, setting, and lighting. Rich categorization of arbitrary prose comes from the writer's structured reply.

## How alternatives are learned

For example, suppose two distinct ferry prompts contain **amber cabin light**, and two other ferry prompts contain **blue window light**. With the default minimum of two, the node can exchange those lighting phrases. This works even when the alternatives share no keywords. Evidence comes from sharing a category and a context or another anchor such as setting or action. Each alternative has to meet the threshold in the shared context. Duplicating one prompt fifty times still gives it one vote.

The node checks profile and recorded time, weather, medium, and subject count when grouping alternatives. It starts from one complete scene, then optionally swaps one eligible span. In **swap_categories**, `auto` protects structural categories including character, outfit, pose, action, and framing, while allowing new detail categories. Enter a comma-separated list such as `pose, lighting` to choose fields yourself, or `*` to consider all. A swap chance of 100% can still return the source if no link qualifies. Increasing **min_distinct_scenes** asks for stronger evidence. A learned link expresses shared observations. A human may still spot a narrative or grammatical conflict, especially when changing a pose or action that the surrounding prose depends upon.

**Export Jinja** takes a snapshot of all approved scenes and eligible alternatives for one profile. Enable **save_snapshot** to write a standalone `.jinja` file under `<ComfyUI output directory>/scene_memory/`. Standard Jinja2 can render it without extra extensions or a running library. The live nodes read the database afresh on each execution. Export again to include newly approved scenes in an external template. Connect **saved_file** to **Preview as Text** to see its path.

## How much memory reaches the AI

Writer Brief defaults to a **30%** chance of supplying **one** example. Set **memory_chance** to 0 for fresh invention or 100 to see references every time. You can request up to three examples and restrict them to the selected profile. Examples are selected from a pool of relevant approved scenes and can include rendered variations. Each is capped at 850 characters. The writer receives readable scene text and a short list of established category names. The exported Jinja source has its own node output.

Profiles include Anima, Krea 2, MOSS-Image, Wan 2.2, general stills, and other video. The writer gets guidance for the target model. The deterministic remixer stays within the selected profile, so changing from a still to video uses **Writer Brief** to write the motion.

## Local writer

The writer calls Ollama on your machine. **CPU only** requests zero GPU layers. **5 minutes**, **keep loaded** and **unload after response** control how long the model stays loaded. The context size must fit the instruction, examples and response.

## LoRA routing and ratings

**Route LoRAs** takes the full positive text and returns the patched MODEL and CLIP, the effective text and a run ID. It reads LoRA metadata and LoRA Manager sidecar files and skips adapters that match nothing. An `adapter.scene-memory.json` next to a LoRA overrides `base_model`, `stage`, `keywords`, `triggers`, `strength_model`, `strength_clip` and `exclude`. `python enrich_catalog.py PATH_TO_LORAS` optionally caches descriptions from Civitai (it sends model version ids to Civitai).

Ratings given on the review page influence how stacks are ranked for similar scenes. Outputs are saved under `output/SceneMemory/` and recorded in `user/scene_memory/routing.sqlite3`.

## Running the tests

From the `comfyui_scene_memory` folder, with ComfyUI's Python. ComfyUI itself does not need to be running:

```
python -m unittest discover -s tests -p "test_*.py"
```

The real cut-out test skips without the rembg model files. JavaScript tests run with Node.js, for example `node tests/test_writer_render.js`.

## Credits

- Expression phrases in `emotica_expressions.json`: [Emotica](https://github.com/deepratna-awale/Emotica), MIT, (c) 2023 Deepratna Awale.
- `style_embed.py`: the vision transformer follows [openai/CLIP](https://github.com/openai/CLIP) (MIT); loading and style head follow [learn2phoenix/CSD](https://github.com/learn2phoenix/CSD) (MIT). The weights (tomg-group-umd/CSD-ViT-L, CC-BY-4.0) are not included.
- Cut-out: [rembg](https://github.com/danielgatis/rembg) (MIT), isnet-anime from [anime-segmentation](https://github.com/SkyTNT/anime-segmentation) (Apache-2.0), [BiRefNet](https://github.com/ZhengPeng7/BiRefNet). None of them are included.
- PixAI part of `tagger.py`: rewritten from the PixAI tagger's own `tagger_pipeline.py` (Apache-2.0). The model is not included.
