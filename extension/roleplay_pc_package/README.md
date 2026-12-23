# REALVN Scene on your roleplay PC

Use SillyTavern and Brave or Chrome on the computer you play on. The bridge, ComfyUI and Ollama stay on your rendering PC. Sign in to the same Tailscale network on both PCs. From the rendering PC, get the **Tailscale Serve HTTPS address** (looks like `https://name.ts.net`) and the **proxy key**. Enter them in the steps below.

## 1. Install
1. Copy the folder `REALVN Scene` to the PC you play on (for example the Desktop).
2. Double-click `Install REALVN Scene.cmd`. No admin rights are needed.
3. When it asks for the SillyTavern folder, press Enter for the usual place. If you have no SillyTavern, it offers to download it (that needs Node.js "LTS" from nodejs.org); answer `n` to skip. SillyTavern is optional.
4. The browser extension is copied to `Documents\REALVN Scene\janitor_extension`. The first time: on the browser's extensions page turn on **Developer mode**, choose **Load unpacked** and pick that folder.
5. To update, run the installer of the new version again, then press **Reload** on the extensions page.

If you loaded the extension from another folder before, remove that one. The new one asks for the server address and key once more.

For SillyTavern: start it with `Start SillyTavern.cmd` in its folder, then open http://127.0.0.1:8000 in your browser.

## 2. Tell SillyTavern where the picture maker is
1. In SillyTavern open the plug icon (API Connections). Choose Chat Completion, source "Custom (OpenAI-compatible)".
2. Custom endpoint URL: your Serve address followed by `/st/v1`, for example `https://name.ts.net/st/v1`.
3. API key: the proxy key. Tick "Bypass status check" and "Auto-connect to Last Server" (without it SillyTavern disconnects on every page reload), then Connect.
4. Open the Extensions menu (three blocks icon) and choose REALVN Scene. Tick Enabled, set Proxy address to the Serve origin (for example `https://name.ts.net`), paste the proxy key and pick Chat or VN.

## 3. Theme (optional)
User Settings (person icon), UI Theme, import button (arrow-up icon), pick `theme/scene-memory-janitor.json`. Import does not apply it yet, even if the list shows its name: pick any other theme in the list, then pick "REALVN Scene Chat" again. The "Custom CSS" box filling in means it worked.

## 4. Janitor browser extension

1. Disable the old Scene Memory viewer in Tampermonkey if you used it.
2. The installer copied the `janitor_extension/` folder into place (step 1 above).
3. Reload Janitor. Open the backstage window and select **Settings**. Enter the Serve origin and bridge key, then save and allow access to the Serve host.

The separate card-capture userscript and jai-card-extractor still work independently. [Card-capture userscript](https://greasyfork.org/scripts/573554) · [jai-card-extractor](https://github.com/erpocalypse/jai-card-extractor)

## 5. Check everything
In SillyTavern open Extensions → REALVN Scene → Setup. ComfyUI and Ollama show as running when the bridge can reach each service.
