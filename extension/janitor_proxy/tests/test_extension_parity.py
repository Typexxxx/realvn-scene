"""Parity witnesses for the Janitor viewer and export path.

Set SM_PARITY_BROKEN=1 to run the assertions against deliberately broken
fixture boundaries. The default run exercises the unmodified product.
"""
import base64
import os
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import AioHTTPTestCase
from test_proxy import AUTH, CFG, proxy, reply
from test_st_export import avatar, fixture, read_card_bytes
from test_userscript_vn import CORE_JS, PICK, box_run


BROKEN = os.environ.get("SM_PARITY_BROKEN") == "1"
NAME = "The Lighthouse Keeper | 𝕸𝖆𝖗𝖆"


class ExportParity(AioHTTPTestCase):
    async def get_application(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.character = fixture("character")

        async def upstream(payload, stream):
            return 200, reply("The lantern lights up.")

        async def comfy(method, url, data):
            return {"id": "fixture"}

        with patch.object(proxy, "HERE", root):
            return proxy.make_app({**CFG, "faces": False, "scene_state": False}, upstream=upstream, comfy=comfy)

    async def export(self, **fields):
        response = await self.client.post("/v1/export", headers=AUTH, json={
            "source": "janitor", "character_id": self.character["id"], "character": self.character,
            "script": None, "avatar_b64": "", "marks": [], **fields,
        })
        self.assertEqual(response.status, 200, await response.text())
        return await response.json()

    async def test_unicode_card_lore_and_asset_counts(self):
        character = {
            **self.character, "name": NAME, "tags": [None, {"name": "Adventure"}],
            "first_messages": [self.character["first_message"], None, "The lantern turns."],
        }
        fault = patch.object(proxy.st_export, "card_from_janitor", side_effect=ValueError("fixture export error"))
        with fault if BROKEN else nullcontext():
            result = await self.export(
                character=character, script=fixture("script"),
                avatar_b64=base64.b64encode(avatar("WEBP")).decode("ascii"),
            )
        self.assertEqual((result["name"], result["lorebook"]), (NAME, True))
        self.assertEqual((result["sprites"], result["backgrounds"]), (0, 0))
        response = await self.client.get(f"/v1/export/{result['id']}/file/0", headers=AUTH)
        self.assertEqual(response.status, 200)
        card = read_card_bytes(await response.read())["raw"]["data"]
        self.assertEqual(card["name"], NAME)
        self.assertEqual(card["alternate_greetings"], ["The lantern turns."])
        self.assertEqual(len(card["character_book"]["entries"]), 3)


class ViewerParity(unittest.TestCase):
    def test_vn_survives_virtual_list_cycles_and_close_reopen(self):
        virtual_list = """
          const wrapper = document.querySelector('[class*="_messagesWrapper_"]');
          const messages = [...wrapper.childNodes];
          new MutationObserver(() => {
            if (getComputedStyle(wrapper).display === 'none') wrapper.replaceChildren();
            else if (!wrapper.childNodes.length) wrapper.append(...messages);
          }).observe(document.documentElement, {attributes: true, attributeFilter: ['class']});
        """
        if BROKEN:
            virtual_list += """
              const style = document.createElement('style');
              style.textContent = 'html.smv-hide-host [class*="_messagesWrapper_"] {display:none!important}';
              document.head.append(style);
            """
        r = box_run("""[
          [3000, () => {
            const panel = document.querySelector('.smv-panel');
            result.open = [];
            window.sample = () => result.open.push([
              panel.classList.contains('smv-on') && !panel.hidden, !!lines()?.length,
              document.documentElement.classList.contains('smv-hide-host')]);
            sample();
          }],
          [1600, () => sample()],
          [1600, () => sample()],
          [50, () => document.querySelector('.smv-close').click()],
          [500, () => { sample(); document.querySelector('.smv-toggle').click(); }],
          [500, () => sample()],
        ]""", virtual_list)
        self.assertEqual(r["open"], [[True, True, True]] * 3 + [[False, True, False], [True, True, True]])

    def fork(self, navigate):
        return box_run("""[
          [3000, async () => { """ + PICK + """
            lis[target].querySelector('[aria-label="More actions"]').addEventListener('click', () => {
              setTimeout(() => {
                const item = document.createElement('button');
                item.textContent = 'Fork into new chat';
                item.onclick = () => {
                  result.forked = true;
                  if (""" + str(navigate).lower() + """) location.hash = 'new-chat';
                };
                document.body.append(item);
              }, 700);
            });
            result.before = location.href;
            result.branch = await a.branch(mark);
            result.after = location.href;
          }],
          [6600, () => {}],
        ]""", CORE_JS)

    def test_fork_uses_selected_message_and_navigates(self):
        r = self.fork(not BROKEN)
        self.assertEqual(r["clicked"], [1])
        self.assertTrue(r["forked"])
        self.assertTrue(r["branch"]["ok"])
        self.assertEqual(r["after"], r["before"] + "#new-chat")

    def test_fork_click_alone_does_not_report_success(self):
        r = self.fork(False)
        self.assertTrue(r["forked"])
        self.assertEqual(r["after"], r["before"])
        self.assertFalse(r["branch"]["ok"])
