"""Userscript page readers and upload guard in headless Chrome (no npm, no network).

    python -m unittest discover -s extension/janitor_proxy/tests -p test_userscript_readers.py
"""
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parents[1] / "janitor_extension" / "viewer.js"
PAGES = HERE / "fixtures" / "pages"
BROWSERS = [Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")]  # headless Edge printed nothing where this was written
FIXTURE_PLATFORM = """
const fixturePlatform = (settings = {}, respond = request => request.onload({status: 404})) => ({
  start: callback => callback(),
  settings: {mode: 'vn', ...settings},
  onSettings() {}, onDispose() {}, on() {}, emit() {},
  request: request => new Promise((resolve, reject) => {
    const media = request.kind === 'media';
    respond({
      method: media ? 'GET' : request.method,
      url: media ? request.url : (settings.tunnel || 'http://127.0.0.1:8790') + request.path,
      data: request.body ?? request.card,
      headers: media ? undefined : {
        Authorization: 'Bearer ' + settings.key,
        ...(request.body === undefined ? {} : {'Content-Type': 'application/json'}),
      },
      responseType: media ? 'arraybuffer' : undefined,
      onload: r => resolve({status: r.status, text: r.responseText,
        mime: (r.responseHeaders || '').replace(/^content-type:\\s*/i, ''),
        chunks: r.response ? [btoa(String.fromCharCode(...new Uint8Array(r.response)))] : []}),
      onerror: reject,
    });
  }),
});
window.smPlatform = fixturePlatform();
"""
VIEWER_TAG = f"<script>{FIXTURE_PLATFORM}</script><script src='{SCRIPT.as_uri()}'></script>"


def read_pages():
    pages = {name: (PAGES / f"{name}_character.html").read_text(encoding="utf-8") for name in ("janitor", "chub")}
    html = ("<!doctype html><meta charset=utf-8><pre id=out>pending</pre>"
            f"{VIEWER_TAG}<script>"
            f"const pages = {json.dumps(pages).replace('</', '<\\/')};"
            "const parse = (h) => new DOMParser().parseFromString(h, 'text/html');"
            "document.getElementById('out').textContent = JSON.stringify({"
            "janitor: smReaders.readJanitorPage(parse(pages.janitor)), chub: smReaders.readChubPage(parse(pages.chub))});"
            "</script>")
    return run_page(html)


def run_page(html, budget=3000):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        page = Path(work) / "readers.html"
        page.write_text(html, encoding="utf-8")
        browser = next(p for p in BROWSERS if p.is_file())
        run = subprocess.run([str(browser), "--headless=new", "--disable-gpu", "--no-first-run",
                              "--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost",
                              "--window-size=1400,900", f"--user-data-dir={work}/profile",
                              f"--virtual-time-budget={budget}", "--dump-dom", page.as_uri()],
                             capture_output=True, text=True, timeout=90, encoding="utf-8")
    found = re.search(r'<pre id="out">(.*?)</pre>', run.stdout, re.S)
    if not found or found.group(1) == "pending":
        raise AssertionError("reader page produced no result: " + run.stdout[:300] + run.stderr[:300])
    import html as htmllib
    return json.loads(htmllib.unescape(found.group(1)))


def check_reference_uploads():
    script = json.dumps(SCRIPT.read_text(encoding="utf-8")).replace("</", "<\\/")
    html = (
        "<!doctype html><meta charset=utf-8><pre id=out>pending</pre>"
        '<div class="character-card-box"><h2>Mira</h2></div>'
        '<img class="avatar-image" src="about:blank#first">'
        f"<script>{FIXTURE_PLATFORM}const script = {script};\n"
        """
        const pageUrl = new URL('https://janitorai.com/chats/characters/example');
        const uploads = [];
        window.smPlatform = fixturePlatform({tunnel: 'https://proxy.invalid', key: 'test-key'}, request => {
          if (request.method === 'GET') {
            request.onload({
              status: 200,
              responseHeaders: 'Content-Type: image/png',
              response: new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]).buffer,
            });
          } else if (request.method === 'POST' && request.url === 'https://proxy.invalid/v1/scene/reference') {
            const body = JSON.parse(request.data);
            uploads.push([new URL(body.source_url).pathname, body.character, body.images[0].url]);
            request.onload({status: 200});
          }
        });

        // Control the address and polling tick while running the real script on this local page.
        let poll;
        new Function('location', 'setInterval', script)(pageUrl, callback => { poll = callback; });
        async function takeUploads() {
          await new Promise(resolve => setTimeout(resolve, 0));
          return uploads.splice(0);
        }

        (async () => {
          const result = {chat: await takeUploads()};
          pageUrl.pathname = '/characters/mira';
          poll();
          result.character = await takeUploads();

          pageUrl.pathname = '/characters/tessa';
          poll();
          result.stale = await takeUploads();

          document.querySelector('h2').textContent = 'Tessa';
          poll();
          result.nameChanged = await takeUploads();

          pageUrl.pathname = '/characters/tessa-copy';
          document.querySelector('img.avatar-image').src = 'about:blank#second';
          poll();
          result.avatarChanged = await takeUploads();
          document.getElementById('out').textContent = JSON.stringify(result);
        })();
        </script>
        """
    )
    return run_page(html)


class Readers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = read_pages()

    def test_janitor_name_avatar_text(self):
        page = self.result["janitor"]
        self.assertEqual(page["name"], "Maya Wáng")
        self.assertEqual([i["url"] for i in page["images"]],
                         ["https://ella.janitorai.com/bot-avatars/00000000-0000-4000-8000-000000000001.jpg?width=1200"])
        self.assertIn("Bicycle shop owner", page["cardText"])
        self.assertNotIn("Thumbnail text", page["cardText"])  # carousel text excluded
        self.assertTrue(page["images"][0]["nearbyText"])

    def test_chub_name_avatar_excludes_related_cards(self):
        page = self.result["chub"]
        self.assertEqual(page["name"], "Workshop Helper")
        self.assertEqual(len(page["images"]), 1)
        self.assertIn("/example-maker/workshop-helper/", page["images"][0]["url"])
        self.assertNotIn("Other Card", json.dumps(page))
        self.assertEqual(page["cardText"], "Helps with bicycle repairs")


class ReferenceUploadGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.uploads = check_reference_uploads()

    def test_uploads_only_on_character_paths(self):
        self.assertEqual(self.uploads["chat"], [])
        self.assertEqual(self.uploads["character"], [["/characters/mira", "Mira", "about:blank#first"]])

    def test_url_change_with_stale_character_does_not_upload(self):
        self.assertEqual(self.uploads["stale"], [])

    def test_uploads_when_only_name_changes(self):
        self.assertEqual(self.uploads["nameChanged"], [["/characters/tessa", "Tessa", "about:blank#first"]])

    def test_uploads_when_only_avatar_changes(self):
        self.assertEqual(self.uploads["avatarChanged"], [["/characters/tessa-copy", "Tessa", "about:blank#second"]])


if __name__ == "__main__":
    unittest.main()
