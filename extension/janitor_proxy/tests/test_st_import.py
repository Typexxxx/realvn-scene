"""Exercise the Setup tab and import requests with the existing offline browser harness."""
import json
import re
import unittest
from pathlib import Path

from test_userscript_readers import run_page

ADDON = Path(__file__).resolve().parents[2] / "sillytavern_addon"

HOST = """
const calls = [];
const errors = [];
const extensionSettings = {'scene-memory': {origin: 'https://proxy.invalid', key: 'bridge-key'}};
let receiptDeliveries = 0;
window.addEventListener('error', (event) => errors.push(event.message));
const bridge = 'https://proxy.invalid';
const bundle = {
  id: 'Mara Keeper-a1234567', name: 'Mara: Keeper?', created: '2026-12-10T19:25:00+00:00',
  lorebook: true, files: [
    {kind: 'card', name: 'card.png', label: null},
    {kind: 'lorebook', name: 'Mara Keeper.json', label: null},
    {kind: 'sprite', name: 'sprite-happy.png', label: 'happy'},
    {kind: 'sprite', name: 'sprite-sad.webp', label: 'sad'},
    {kind: 'background', name: 'Mara Keeper - Library.jpg', label: null},
  ],
};
if (withoutLorebook) {
  bundle.lorebook = false;
  bundle.files.splice(1, 1);
}
const emptyBundle = {...bundle, id: 'Iris-b1234567', name: 'Iris', lorebook: false,
  created: '2026-12-09T08:15:00+00:00', files: [bundle.files[0]]};
const SillyTavern = {
  getContext: () => ({
    extensionSettings,
    saveSettingsDebounced() {},
    getRequestHeaders: ({omitContentType = false} = {}) => omitContentType
      ? {'X-CSRF-Token': 'st-token'}
      : {'X-CSRF-Token': 'st-token', 'Content-Type': 'application/json'},
    updateWorldInfoList: async () => { calls.push(['refresh worlds']); },
    getCharacters: async () => { calls.push(['refresh characters']); if (failRefresh) throw new Error('Refresh failed'); },
  }),
};
const createAddon = () => ({apply() {}});
const createSceneCore = () => {};
window.fetch = async (url, {method = 'GET', headers = {}, body} = {}) => {
  if (url === bridge + '/v1/scene/setup') return Response.json({comfyui: true, ollama: true});
  const path = url.replace(bridge, '');
  if (url.startsWith(bridge)) {
    calls.push([method, path, headers, ...(body ? [JSON.parse(body)] : [])]);
    if (path === '/v1/export') return Response.json({exports: [bundle, emptyBundle]});
    if (method === 'POST' && path.startsWith('/v1/export/')) {
      if (loseReceipt && ++receiptDeliveries === 1) throw new Error('Lost acknowledgement');
      return Response.json({ok: true});
    }
    const download = new URL(url);
    if (/^\\/v1\\/export\\/Mara%20Keeper-a1234567\\/file\\/\\d+$/.test(download.pathname)
        && download.searchParams.get('revision') === bundle.created) {
      return new Response('exported file');
    }
    if (download.pathname === '/v1/export/Iris-b1234567/file/0'
        && download.searchParams.get('revision') === emptyBundle.created) {
      return new Response('exported card');
    }
  } else if (body instanceof FormData) {
    calls.push([method, path, headers, Object.fromEntries(Array.from(body, ([key, value]) =>
      [key, value instanceof File ? value.name : value]))]);
    if (failSprite && body.get('label') === 'happy') return new Response('', {status: 500});
    if (path === '/api/characters/import') return Response.json(cardReply);
    if (path === '/api/worldinfo/import') return Response.json({name: 'Mara Keeper'});
    if (path === '/api/sprites/upload' || path === '/api/backgrounds/upload') return Response.json({ok: true});
  } else if (path === '/api/characters/merge-attributes') {
    calls.push([method, path, headers, JSON.parse(body)]);
    return new Response('OK');
  }
  return new Response('', {status: 404});
};
"""

INTERACTION = """
const panel = document.getElementById('extensions_settings2');
const buttonsNamed = (name) => [...panel.querySelectorAll('button')].filter(b => b.textContent === name);
const clickHandler = async (button) => {
  if (button) await button.onclick();
};
(async () => {
  await clickHandler(buttonsNamed('Setup')[0]);
  const buttons = buttonsNamed('Import');
  const imports = buttons.length;
  if (importFirst) await clickHandler(buttons[cardOnly ? 1 : 0]);
  const pendingBefore = extensionSettings['scene-memory'].janitorImportReceipts?.length || 0;
  if (loseReceipt) await clickHandler(buttonsNamed('Check again')[0]);
  const pendingAfter = extensionSettings['scene-memory'].janitorImportReceipts?.length || 0;
  document.getElementById('out').textContent = JSON.stringify(
    {calls, errors, imports, text: panel.textContent, pendingBefore, pendingAfter},
  );
})().catch(error => {
  document.getElementById('out').textContent = JSON.stringify({errors: [String(error)]});
});
"""


def run_setup(*, import_first=False, fail_sprite=False, without_lorebook=False, fail_refresh=False,
              lose_receipt=False, card_reply=None, card_only=False):
    modules = "\n".join((ADDON / name).read_text(encoding="utf-8") for name in ("setup.js", "index.js"))
    script = re.sub(r"^import .*;\n|^export ", "", modules, flags=re.M).replace("</", "<\\/")
    flags = (f"const importFirst = {str(import_first).lower()}, "
             f"failSprite = {str(fail_sprite).lower()}, withoutLorebook = {str(without_lorebook).lower()}, "
             f"failRefresh = {str(fail_refresh).lower()}, loseReceipt = {str(lose_receipt).lower()}, "
             f"cardOnly = {str(card_only).lower()}, "
             f"cardReply = {json.dumps({'file_name': 'Mara Keeper'} if card_reply is None else card_reply)};")
    return run_page(
        '<!doctype html><meta charset=utf-8><pre id="out">pending</pre><div id="extensions_settings2"></div>'
        f"<script>{flags}{HOST}</script><script>{script}</script><script>{INTERACTION}</script>"
    )


BRIDGE_HEADERS = {"Authorization": "Bearer bridge-key"}
ST_HEADERS = {"X-CSRF-Token": "st-token"}
LEGACY_REVISION = "?revision=2026-12-10T19%3A25%3A00%2B00%3A00"
RECEIPT_ROUTE = "/v1/export/Mara%20Keeper-a1234567"


def receipts(result):
    return [c for c in result["calls"] if c[0] == "POST" and c[1].startswith("/v1/export/")]


class TestStImport(unittest.TestCase):
    def test_import_calls_st_routes_in_order(self):
        result = run_setup(import_first=True)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["calls"], [
            ["GET", "/v1/export", BRIDGE_HEADERS],
            ["GET", "/v1/export/Mara%20Keeper-a1234567/file/0" + LEGACY_REVISION, BRIDGE_HEADERS],
            ["POST", "/api/characters/import", ST_HEADERS, {"avatar": "card.png", "file_type": "png"}],
            ["GET", "/v1/export/Mara%20Keeper-a1234567/file/1" + LEGACY_REVISION, BRIDGE_HEADERS],
            ["POST", "/api/worldinfo/import", ST_HEADERS, {"avatar": "Mara Keeper.json"}],
            ["POST", "/api/characters/merge-attributes", {**ST_HEADERS, "Content-Type": "application/json"},
             {"avatar": "Mara Keeper.png", "data": {"extensions": {"world": "Mara Keeper"}}}],
            ["GET", "/v1/export/Mara%20Keeper-a1234567/file/2" + LEGACY_REVISION, BRIDGE_HEADERS],
            ["POST", "/api/sprites/upload", ST_HEADERS,
             {"avatar": "sprite-happy.png", "name": "Mara: Keeper?", "label": "happy"}],
            ["GET", "/v1/export/Mara%20Keeper-a1234567/file/3" + LEGACY_REVISION, BRIDGE_HEADERS],
            ["POST", "/api/sprites/upload", ST_HEADERS,
             {"avatar": "sprite-sad.webp", "name": "Mara: Keeper?", "label": "sad"}],
            ["GET", "/v1/export/Mara%20Keeper-a1234567/file/4" + LEGACY_REVISION, BRIDGE_HEADERS],
            ["POST", "/api/backgrounds/upload", ST_HEADERS, {"avatar": "Mara Keeper - Library.jpg"}],
            ["POST", RECEIPT_ROUTE, {**BRIDGE_HEADERS, "Content-Type": "application/json"},
             {"revision": "2026-12-10T19:25:00+00:00", "cardImported": True,
              "assets": {"done": 4, "total": 4}, "failedParts": []}],
            ["refresh worlds"],
            ["refresh characters"],
        ])
        self.assertIn("Imported Mara: Keeper?: card, lorebook, 2/2 sprites, 1/1 backgrounds", result["text"])

    def test_one_sprite_failure_continues(self):
        result = run_setup(import_first=True, fail_sprite=True)
        self.assertEqual(result["errors"], [])
        self.assertIn("Imported Mara: Keeper?: card, lorebook, 1/2 sprites, 1/1 backgrounds", result["text"])
        self.assertIn("happy", result["text"])
        self.assertIn("HTTP 500", result["text"])
        self.assertEqual(result["calls"][-1], ["refresh characters"])
        self.assertEqual(len(receipts(result)), 1)
        self.assertEqual(receipts(result)[0][-1]["assets"], {"done": 3, "total": 4})
        self.assertEqual(receipts(result)[0][-1]["failedParts"], ["sprite happy (HTTP 500)"])

    def test_no_lorebook_skips_world_import(self):
        result = run_setup(import_first=True, without_lorebook=True)
        self.assertEqual(result["errors"], [])
        self.assertIn("Imported Mara: Keeper?: card, 2/2 sprites, 1/1 backgrounds", result["text"])
        routes = [call[1] for call in result["calls"] if call[0] == "POST" and call[1].startswith("/api/")]
        self.assertEqual(routes, ["/api/characters/import", "/api/sprites/upload",
                                  "/api/sprites/upload", "/api/backgrounds/upload"])
        self.assertEqual(result["calls"][-1], ["refresh characters"])

    def test_list_renders_counts(self):
        result = run_setup()
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["calls"], [["GET", "/v1/export", BRIDGE_HEADERS]])
        self.assertEqual(result["imports"], 2)
        for text in ("Janitor exports", "Mara: Keeper?", "2026-12-10", "1 lorebook", "2 sprites", "1 background",
                     "Iris", "2026-12-09", "0 lorebooks", "0 sprites", "0 backgrounds"):
            self.assertIn(text, result["text"])

    def test_card_only_and_refresh_failure_still_confirm_import(self):
        result = run_setup(import_first=True, card_only=True, fail_refresh=True)
        self.assertIn("refresh characters (Refresh failed)", result["text"])
        self.assertEqual(len(receipts(result)), 1)
        receipt = receipts(result)[0][-1]
        self.assertEqual(receipt["assets"], {"done": 0, "total": 0})
        self.assertEqual(receipt["failedParts"], [])

    def test_absent_filename_and_http_200_error_have_no_receipt(self):
        for reply in ({}, {"file_name": "damaged", "error": True}):
            with self.subTest(reply=reply):
                result = run_setup(import_first=True, card_reply=reply)
                self.assertEqual(receipts(result), [])
                self.assertIn("Failed: card", result["text"])

    def test_lost_receipt_retries_on_refresh_without_replaying_import(self):
        result = run_setup(import_first=True, lose_receipt=True)
        self.assertEqual((result["pendingBefore"], result["pendingAfter"]), (1, 0))
        attempts = receipts(result)
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0], attempts[1])
        self.assertEqual(sum(call[:2] == ["POST", "/api/characters/import"] for call in result["calls"]), 1)
