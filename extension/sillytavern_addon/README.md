# REALVN Scene add-on for SillyTavern

Shows the scene picture for the active character: Chat mode (picture as the chat background) or VN mode (stage + typed text box).
Settings panel in Extensions: Enabled, proxy address, proxy key, mode, Regenerate; a Setup tab lists what your computer has.
Off by default; switched off it removes everything it added (stock ST).

Install: `python install.py C:\SillyTavern`, then reload ST. `scene_core.js` is built by `scene_core/build.py` (do not edit it here).
Point ST's Custom chat source at `http://127.0.0.1:8790/st/v1` and tick "Bypass status check".
In API Connections, tick "Auto-connect to Last Server", or ST drops the connection on every page reload until you press Connect.

The proxy key is stored in ST's extension settings (settings.json) on your computer only.

## Janitor exports
Janitor is the light VN; SillyTavern is the full VN. Open **REALVN Scene -> Janitor exports** to see saved characters and their asset counts, then choose **Import**. The add-on imports the card, available lorebook, sprite expressions, room backgrounds and the chat you exported from (with its swipes), and opens the character on that chat. A partial import summary identifies any asset uploads that failed.

The bridge export is a private study copy of what Janitor's API returns. A private lorebook is not included. When a creator has hidden the definition, only the public fields are exported and the notice says so. The creator page is stored as HTML text and its code is never run.

## Credits
- JanitorAI Enhanced Capture Card Creator (MIT), https://greasyfork.org/scripts/573554 (card capture, used alongside; no code copied).
- erpocalypse/jai-card-extractor (MIT), https://github.com/erpocalypse/jai-card-extractor (card extraction, used alongside; no code copied).
- VN text box behaviour modelled on CicaTavern web/vn.js (AGPL-3.0); no code copied.
