# REALVN Scene

REALVN Scene turns a text roleplay chat into a visual novel. You keep chatting on [Janitor AI](https://janitorai.com) or in [SillyTavern](https://github.com/SillyTavern/SillyTavern). REALVN Scene adds a stage with painted scenes, a text box that reads line by line, choices, a map, and a small story game that keeps track of time, people and goals.

The pictures are painted on your own PC by [ComfyUI](https://github.com/comfyanonymous/ComfyUI). The story text comes from an AI model you choose, through your own API key.

> **New: the desktop app**, in [`novel/`](novel/), turns a character card into a visual novel without a chat site. See [The desktop app](#the-desktop-app).

![The desktop app: a story, with choices](docs/app-story.jpg)

![The desktop app: the map](docs/app-map.jpg)

This is a one-person hobby project at an early version (0.13.1). It is used on Windows 10 with an 8 GB NVIDIA card. Other setups are untested.

## What works today

- **Visual novel view** on Janitor AI and in SillyTavern: background, character, typed text, choices, auto-read, skip, log, and going back to an earlier line.
- **Scene pictures**: after a reply, a local model writes the picture prompt and ComfyUI paints it. Characters keep their look during a chat.
- **Story game rules** (`engine`): day and time, places, people and how they feel about you, gossip, goals and promises, dice, stats. The rules are ordinary code, so the AI does not decide the dice. Each part can be switched off.
- **Map and walking**: the places in the story become a map. Once enough rooms are painted, you can walk from room to room.
- **Backstage window**: characters, chats, pictures and settings in one place.
- **Export to SillyTavern**: the public card, lorebook, pictures and your chat. If a creator has hidden a card's definition, it stays hidden.
- **Extras**: a chat theme for SillyTavern, an importer for story cards and chats, and badges on Civitai that show what each picture shares.

## How it fits together

```
Janitor AI page            SillyTavern
  browser extension          add-on
          \                  /
           bridge (Python, port 8790) ---- AI model for the story (OpenRouter)
             |          |
             |          rules engine (Node.js)
             |
           ComfyUI (port 8188) + Scene Memory node ---- Ollama (writes picture prompts)
```

| Folder | What it is |
|---|---|
| `novel` | The desktop app |
| `extension/janitor_extension` | Browser extension for Janitor AI (Chrome, Brave) |
| `extension/sillytavern_addon`, `sillytavern_theme` | Add-on and theme for SillyTavern |
| `extension/scene_core` | The game screen both of them share, and the build scripts |
| `extension/engine` | The game rules, plain JavaScript without dependencies |
| `extension/janitor_proxy` | The bridge: passes the chat to the AI model and orders the pictures |
| `extension/story_import` | Reads character cards and saved chats |
| `extension/civitai_extension` | Small separate extension for Civitai |
| `extension/roleplay_pc_package` | Installer for a second PC that you play on |
| `comfyui_node/comfyui_scene_memory` | The ComfyUI node that writes prompts and runs the picture workflows |

## What you need

- Windows 10 or 11, and an NVIDIA graphics card for the pictures (8 GB is what it is used with)
- [ComfyUI](https://github.com/comfyanonymous/ComfyUI) with an image model
- [Ollama](https://ollama.com) with a small text model
- Python 3 and [Node.js](https://nodejs.org) (LTS)
- An [OpenRouter](https://openrouter.ai) API key. The story model may cost money per message; see OpenRouter's prices.
- For Janitor AI: Chrome or Brave, and [Tailscale](https://tailscale.com), because Janitor AI needs an https address for the bridge
- For SillyTavern: SillyTavern itself

## Install

1. **Get the files.** Press **Code > Download ZIP** on this page and unpack it, or use `git clone`.
2. **Add the picture node.** Copy `comfyui_node/comfyui_scene_memory` into `ComfyUI/custom_nodes`, install its `requirements.txt` into ComfyUI's Python, and restart ComfyUI. The [node's README](comfyui_node/comfyui_scene_memory/README.md) says which models go where.
3. **Set up the bridge.** In `extension/janitor_proxy`:
   ```
   python -m pip install -r requirements.txt
   copy config.example.json config.json
   ```
   Open `config.json` and fill in `openrouter_key` and `comfy_output_dir`. Leave `proxy_key` empty; the bridge makes one at the first start.
4. **Start it.** Start ComfyUI and Ollama, then double-click `Start Janitor Bridge.cmd`. It prints the address to use. The [bridge README](extension/janitor_proxy/README.md) covers starting it without Tailscale, and what to do when something fails.
5. **Connect the site you play on.**
   - *Janitor AI:* open the browser's extensions page, turn on **Developer mode**, choose **Load unpacked** and pick `extension/janitor_extension`. Reload Janitor AI, open the backstage window, and enter the address and the `proxy_key` from `config.json` under **Settings**. In Janitor AI's proxy settings, use the full address the bridge printed.
   - *SillyTavern:* run `python extension/sillytavern_addon/install.py C:\path\to\SillyTavern` and follow the [add-on README](extension/sillytavern_addon/README.md).

To play on a different PC than the one with the graphics card, see [roleplay_pc_package](extension/roleplay_pc_package/README.md).

## Settings

`extension/janitor_proxy/config.json` (from `config.example.json`):

| Setting | Meaning |
|---|---|
| `openrouter_key` | Your OpenRouter key. Keep this file private; `.gitignore` already leaves it out. |
| `proxy_key` | Password between the extension and the bridge. Made for you when empty. |
| `model`, `fallback_model` | Story model, and the one tried when it fails |
| `port` | Port of the bridge. The extension expects 8790. |
| `comfy_url` | Address of ComfyUI on this PC |
| `comfy_output_dir` | ComfyUI's `output` folder |
| `wait_limit_s`, `writer_timeout_s` | How long to wait for a picture and for the prompt writer, in seconds |
| `background_jobs` | Paint rooms ahead while you read |
| `image_ttl_s` | How long a picture link stays valid, in seconds. 0 means it does not expire. |
| `image_format` | How a picture is put in a chat reply |
| `test_image`, `record_dir` | For testing without painting. Leave empty. |

The rules of the story game are switched on and off inside the game, under **MENU**.

## Privacy

The bridge listens on your own PC only (`127.0.0.1`). Your messages go to the story model you chose through OpenRouter, and to Janitor AI if you play there. The picture prompts and pictures stay on your PC. Chats, saves and keys are stored in the bridge's folder; do not share that folder after you have used it.

## Content

The project is meant for adults. Which pictures and stories come out depends on the models and characters you use. This repository contains no explicit pictures or sample prompts. The picture prompts describe every character as an adult. A word check refuses prompts that combine minors and sexual content, and the game rules leave romance out for characters who are children. Please keep those checks if you change the code.

## Tests and build

From the main folder:

```
python -m unittest discover -s extension/janitor_proxy/tests -p "test_*.py"
python -m unittest discover -s extension/story_import -p "test_*.py"
node --test "extension/engine/test/*.test.js"
node --test "extension/scene_core/tests/*.test.js"
node --test "novel/core/test/*.test.js"
python extension/scene_core/build_package.py
```

Some browser tests need Google Chrome and are skipped without it. The last command builds the installer folder and zip in `extension/dist`. `scene_core/build.py` copies the shared game screen into the extension and the add-on, so change `scene_core`, not the copies.

## The desktop app

`novel/` is a Windows program that needs no chat site. Drop a character card or a saved chat on it: an AI plans a story with chapters and writes it as you play, and your stories stand on a shelf. It has a map, a phone, a journal, jobs, shops, chess, a casino, a stock market and weather. Characters you export from Janitor AI with the extension come onto the shelf by themselves, with their chat.

It is early and has no installer yet. Its tests use stand-ins for the AI and for the pictures; the online picture services have not been tried for real.

### Start it

You need [Node.js](https://nodejs.org). Keep the `extension` folder beside `novel`: the app uses its game rules.

```
cd novel
npm install
npm start
```

Then open **Settings**:

- **Story writer:** an address, a model and your own key (OpenRouter or any OpenAI-style address).
- **Pictures (optional):** ComfyUI with the picture node, or OpenRouter, Venice, RunPod or another OpenAI-style service with your own key. Online pictures are paid from your account, and their prompts go to that service. With an online service, nobody without a stated adult age is painted.
- **Voices (optional, not included):** put the [Kokoro ONNX](https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX) files `model_quantized.onnx` and `tokenizer.json` in `novel/voices/model`, and the voice `.bin` files in `novel/voices/voice`.

## How it was built

I designed and directed the project, and the code was written with [Claude Code](https://claude.com/claude-code), Anthropic's coding agent. I decide what the game should be and test it by playing; Claude plans, writes and tests the code with me.

## Credits and licence

My code is under the [MIT licence](LICENSE). Parts that come from other projects, with their licences, are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Thanks to the makers of Heartmorrow, Kokoro, Emotica, jai-card-extractor, CLIP, CSD, the PixAI tagger and the DejaVu fonts.

Not connected to Janitor AI, SillyTavern, Chub, Civitai or Anthropic.
