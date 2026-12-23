"""Offline checks for Janitor account paging and selected-chat export."""
import json
import unittest

from test_extension_transport import EXT, NODE, run_js
from test_userscript_export import CARD_ID, export_page
from test_userscript_readers import FIXTURE_PLATFORM, run_page


@unittest.skipUnless(NODE, "Node is required for library fixtures")
class ExtensionLibrary(unittest.TestCase):
    def test_missing_summary_counts_distinct_chats_not_characters(self):
        self.assertTrue((EXT / "library.js").is_file(), "missing library module")
        r = run_js("""
vm.runInThisContext(fs.readFileSync(process.argv[1], 'utf8'));
const requests = [];
const results = {
  1: {items: [{id: 1, character: {id: 'a', name: 'Mara'}}, {id: '2', character_id: 'a'}],
      page: 1, pageSize: 20, hasMore: true},
  2: {items: [{id: '2', character_id: 'a'}, {id: '3', character_id: 'b'}],
      page: 2, pageSize: 20, hasMore: false},
};
const account = smLibrary.createAccount(async (operation, page) => {
  requests.push([operation, page]);
  return operation === 'janitor.total' ? {} : results[page];
});
(async () => {
  const [first, total] = await Promise.all([account.listChats(1), account.getChatCount()]);
  console.log(JSON.stringify({requests, total, ids: first.items.map(i => [i.id, i.characterId])}));
})().catch(e => { console.error(e); process.exitCode = 1; });
""", "library.js")
        self.assertEqual(r, {"requests": [["janitor.page", 1], ["janitor.total", None], ["janitor.page", 2]],
                             "total": {"total": 3, "complete": True}, "ids": [["1", "a"], ["2", "a"]]})

    def test_summary_and_incomplete_repeated_page_retry(self):
        self.assertTrue((EXT / "library.js").is_file(), "missing library module")
        r = run_js("""
vm.runInThisContext(fs.readFileSync(process.argv[1], 'utf8'));
let summary = 0, repeat = true, signedOut = false;
const account = smLibrary.createAccount(async (op, page) => {
  if (signedOut) throw Object.assign(new Error('Unauthorized'), {status: 401});
  if (op === 'janitor.total') return {totalChats: summary};
  return {page, items: [{id: repeat ? 1 : page}], hasMore: page === 1};
});
(async () => {
  const empty = await account.getChatCount();
  account.reset();
  summary = undefined;
  const incomplete = await account.getChatCount();
  repeat = false;
  const retry = await account.getChatCount();
  signedOut = true;
  account.reset();
  const signout = await account.getChatCount();
  console.log(JSON.stringify({empty, incomplete, retry, signout}));
})().catch(e => { console.error(e); process.exitCode = 1; });
""", "library.js")
        self.assertEqual(r["empty"], {"total": 0, "complete": True})
        self.assertEqual((r["incomplete"]["total"], r["incomplete"]["complete"]), (1, False))
        self.assertIn("repeated", r["incomplete"]["error"].lower())
        self.assertEqual(r["retry"], {"total": 2, "complete": True})
        self.assertEqual(r["signout"], {"total": 0, "complete": False, "error": "Sign in to Janitor"})

    def test_join_uses_character_identity_and_keeps_legacy_rows(self):
        self.assertTrue((EXT / "library.js").is_file(), "missing library module")
        r = run_js("""
vm.runInThisContext(fs.readFileSync(process.argv[1], 'utf8'));
const cards = smLibrary.joinCharacters([
  {id: 'old', character_id: 'a', name: 'Mara', created: '2026-12-10'},
  {id: 'new', character_id: 'a', name: 'Mara Keeper', created: '2026-12-11'},
  {id: 'unknown', name: 'Mara', created: '2026-12-11'},
], [
  {id: '1', characterId: 'a', name: 'Mara'}, {id: '2', characterId: 'a', name: 'Mara'},
  {id: '3', characterId: 'b', name: 'Mara'},
]);
console.log(JSON.stringify(cards.map(c => [c.name, c.bundle?.id ?? null, c.chats.map(i => i.id)])));
""", "library.js")
        self.assertCountEqual(r, [["Mara Keeper", "new", ["1", "2"]], ["Mara", "unknown", []],
                                  ["Mara", None, ["3"]]])


class SelectedExport(unittest.TestCase):
    def test_late_a_lookup_cannot_export_with_b_marks(self):
        r = export_page("""
          const beforeFetch = window.fetch;
          const waitForA = {};
          waitForA.promise = new Promise(resolve => { waitForA.finish = resolve; });
          window.fetch = async (url, options) => {
            if (url === '/hampter/chats/slow-a') return waitForA.promise;
            return beforeFetch(url, options);
          };
          pageUrl.pathname = '/chats/slow-a';
          const a = adapter.exportToSt();
          pageUrl.pathname = '/chats/characters/chat-fixture';
          document.querySelector('p').textContent = 'Only in chat B.';
          const b = adapter.exportToSt();
          waitForA.finish({ok: true, json: async () => ({character: {id: 'a'}})});
          result.outputs = await Promise.all([a, b]);
        """)
        exports = [call for call in r.get("gm", []) if call["url"].endswith("/v1/export")]
        self.assertEqual(len(exports), 1)
        posted = json.loads(exports[0]["data"])
        self.assertEqual((posted["chat_id"], posted["character_id"]), ("chat-fixture", CARD_ID))
        self.assertEqual(posted["marks"], ["the lantern turns", "only in chat b"])
        self.assertIn("changed", r["outputs"][0])

    def test_disappeared_source_reports_failure_after_navigation(self):
        r = run_page("""
<!doctype html><meta charset=utf-8><pre id=out>pending</pre><script>
""" + FIXTURE_PLATFORM + """
const result = {notices: [], posts: 0};
const selection = {nonce: 'selection', chatId: 'gone', characterId: 'mara', account: 'old account'};
window.smPlatform = fixturePlatform({key: 'test'}, request => {
  if (request.method === 'POST') result.posts++;
  request.onload({status: 404, responseText: '{}'});
});
smPlatform.selection = async (op, value) => {
  if (op === 'take') result.claimed = value;
  return selection;
};
smPlatform.emit = (op, value) => result.notices.push([op, value]);
const page = new URL('https://janitorai.com/');
""" + "new Function('location', 'setInterval', " + json.dumps(
            (EXT / "viewer.js").read_text(encoding="utf-8")
        ).replace("</", "<\\/") + """)(page, () => {});
setTimeout(() => document.getElementById('out').textContent = JSON.stringify(result), 100);
</script>""")
        self.assertEqual(r["claimed"], "selection")
        self.assertEqual(r["posts"], 0)
        self.assertIn("source chat", next((text for op, text in r["notices"] if op == "export-result"), "").lower())
