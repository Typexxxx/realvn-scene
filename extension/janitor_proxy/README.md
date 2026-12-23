# REALVN Scene bridge

A small local server between your chat page (Janitor AI or SillyTavern) and ComfyUI. It forwards chat requests to OpenRouter and adds a picture of the current scene.

## What you need
- Windows, Python 3 with the packages in `requirements.txt` (`python -m pip install -r requirements.txt`).
- [ComfyUI](https://github.com/comfyanonymous/ComfyUI) running at `http://127.0.0.1:8188`, with this project's `comfyui_node`.
- An [OpenRouter](https://openrouter.ai) API key.
- For Janitor AI: [Tailscale](https://tailscale.com/download), signed in, with MagicDNS and HTTPS Certificates on. SillyTavern on the same computer does not need it.

## Set up
1. Copy `config.example.json` to `config.json` and paste your key into `openrouter_key`. Leave `proxy_key` empty; it is generated on first start.
2. Set `comfy_output_dir` to ComfyUI's `output` folder. Empty means `ComfyUI\output` in your user folder.
3. The launchers use `python` from PATH. To use another one, set the `REALVN_PYTHON` environment variable to its `python.exe`.

## Start
- **Janitor AI:** run `Start Janitor Bridge.cmd` and paste the printed address into Janitor's proxy URL once.
- **SillyTavern on this machine only:** run `"Start Janitor Bridge.cmd" -LocalOnly` and use `http://127.0.0.1:8790/st/v1` as the Custom chat source, with `proxy_key` as the API key.
- **Cloudflare quick tunnel (optional):** put `cloudflared.exe` in `bin\` and run `start_tunnel.ps1`. The address changes on every start.

For a desktop shortcut, right-click `Start Janitor Bridge.cmd` and choose Send to > Desktop (create shortcut).

## Test settings
- `test_image`: full path of a picture (for example `tests\fixtures\test_image.png`, written with forward slashes). Every reply then gets it and ComfyUI is not called.
- `record_dir`: a folder where the first 3 request bodies (no headers or keys) are saved as `janitor_1.json` to `janitor_3.json`. They contain your chat text. Empty the setting afterwards.

## Browser extension
In `brave://extensions` or `chrome://extensions`, turn on Developer mode, choose **Load unpacked** and select the `janitor_extension` folder. Reload Janitor, open the backstage Settings, enter the bridge key (and the Tailscale HTTPS origin for a remote computer) and save.
The Scene button opens the visual-novel view. The round backstage seal opens Characters, Chats, Pictures, Bridge and Settings.

## Character reference pictures
See [REFERENCES_HOWTO.md](REFERENCES_HOWTO.md).

## Export to SillyTavern
On a Janitor chat with a detected character, click **Export to ST**. The bridge saves a private study copy under `characters\<name>-<id>` with the card, public lorebook, sprites, room pictures and source data. The creator page is saved as HTML text; its code is never run.

Only the public fields that Janitor returns are exported. A private lorebook is not included, and when a creator has hidden the definition the export says so. In SillyTavern, open REALVN Scene -> Janitor exports -> Import.

## Troubleshooting
- `ComfyUI is not answering`: start ComfyUI, then run the launcher again.
- `Proxy did not answer on port 8790`: read the log lines printed below the message.
- No HTTPS `.ts.net` address: check MagicDNS and HTTPS Certificates in Tailscale, then `tailscale serve status`.
