# Third-party notices

The code in this repository is under the MIT licence (see `LICENSE`), except the parts below, which come from other projects or build on them. Their notices are kept here.

| Part | Files | From | Licence |
|---|---|---|---|
| Wording of the 28 facial expressions | `extension/janitor_proxy/face.py`, `comfyui_node/comfyui_scene_memory/emotica_expressions.json`, `face_variant.py` | [Emotica](https://github.com/deepratna-awale/Emotica) | MIT, Copyright (c) 2023 Deepratna Awale |
| Session formats, avatar addresses and card mapping for Janitor AI | `extension/janitor_extension/viewer.js`, `extension/janitor_proxy/st_export.py` | [jai-card-extractor](https://github.com/erpocalypse/jai-card-extractor) | MIT, Copyright (c) 2026 Inkwell |
| The idea "you can only move along a link" on the map | `extension/janitor_proxy/roam.py` | [covel](https://github.com/ackness/covel) | MIT, Copyright (c) 2026 Covel Contributors |
| Layout of the CLIP vision transformer | `comfyui_node/comfyui_scene_memory/style_embed.py` | [CLIP](https://github.com/openai/CLIP) | MIT, Copyright (c) 2021 OpenAI |
| Loading and style head of the CSD model | `comfyui_node/comfyui_scene_memory/style_embed.py` | [CSD](https://github.com/learn2phoenix/CSD) | MIT, Copyright (c) 2024 learn2phoenix |
| Picture preparation and attention pooling for the PixAI tagger (rewritten and shortened) | `comfyui_node/comfyui_scene_memory/tagger.py` | PixAI Tagger, `tagger_pipeline.py` | Apache-2.0, see `LICENSES/Apache-2.0.txt` |
| Casino and stock market rules and screens (ported) | `novel/core/features/casino.js`, `stocks.js`, `novel/ui/pages/casino.js`, `stocks.js` | Heartmorrow | Unlicense (public domain) |
| Preparing text for speech | `novel/shell/voice.js` | [kokoro-js](https://github.com/hexgrad/kokoro) | Apache-2.0, see `LICENSES/Apache-2.0.txt` |
| DejaVu fonts | `extension/janitor_extension/fonts/` | [DejaVu Fonts](https://dejavu-fonts.github.io/) | Bitstream Vera / DejaVu licence, see `LICENSE_DEJAVU` in that folder |

## MIT licence text for the MIT parts above

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## Programs and models this project works with, but does not contain

The desktop app's `npm install` fetches Electron (MIT), onnxruntime-node (MIT) and [phonemizer](https://www.npmjs.com/package/phonemizer) 1.2.1, which contains espeak-ng (**GPL-3.0**). None of them is in this repository. A packaged copy of the app that includes phonemizer would have to follow the GPL.

You install these yourself, and each has its own licence: [ComfyUI](https://github.com/comfyanonymous/ComfyUI) (GPL-3.0; the picture node runs inside it), ComfyUI Impact Pack (GPL-3.0, used by some workflows), [SillyTavern](https://github.com/SillyTavern/SillyTavern) (AGPL-3.0; the add-on uses its extension interface), [Ollama](https://github.com/ollama/ollama), Tailscale, cloudflared, rembg with the isnet-anime or BiRefNet models, the CSD weights (CC-BY-4.0), and every image or language model. Check a model's licence before you use what it makes.

The behaviour of the visual novel text box was inspired by [CicaTavern](https://github.com/Shikasar7/CicaTavern) (AGPL-3.0). No code of it is included.

Janitor AI, SillyTavern, Chub and Civitai are names of their owners. This project is not connected to them.
