// Play page glue: the "home" adapter for the shared scene core (core.js) and the story library page.
// Plain classic script (no imports): the bridge serves it at /play/files/home.js beside core.js. Core.js itself is not changed.

const START_LINE = 'The story has not begun. Say something to start it.';
const KEY_TEXT = 'The bridge key is missing or wrong.';
const UNREACHABLE = 'Could not reach the bridge.';
const IMPORT_URL = 'http://127.0.0.1:8197';
const IMPORT_ELSEWHERE = 'Import stories on the bridge PC.';
const KEY_NAME = 'smp-key';

// settings for the core: origin = this page's own address, the key is read from storage on every use.
function makeSettings(storage = localStorage, loc = location) {
  return {
    get origin() { return loc.origin; },
    get key() { try { return storage.getItem(KEY_NAME) || ''; } catch (e) { return ''; } },
    mode: 'vn',
  };
}

// The importer listens on 127.0.0.1 only, so its link is for the bridge PC.
function importLink(hostname) {
  return hostname === '127.0.0.1' || hostname === 'localhost'
    ? { href: IMPORT_URL, text: IMPORT_URL }
    : { href: '', text: IMPORT_ELSEWHERE };
}

// "*narration*" runs become narration lines, the rest speech.
function homeLines(mes) {
  const lines = [];
  String(mes).split(/\*([^*]+)\*/).forEach((part, i) => {
    const text = part.replace(/\s+/g, ' ').trim();
    if (text) lines.push({ kind: i % 2 ? 'narration' : 'speech', text });
  });
  return lines;
}

function homeErrorText(json, status) {
  return (json && json.error && json.error.message) || 'The bridge answered status ' + status + '.';
}

// folder: the story's folder name; story: the answer of POST .../open; onClose(): called once when the player closes the screen (✕).
// onKeyError(): any 401; onRestart(answer): after rewind or load, the new open answer; onBranch(folder): after a branch was made.
function createHomeAdapter({ folder, story, settings, fetchFn = (...a) => fetch(...a), onClose = () => {}, onKeyError = () => {}, onRestart = () => {}, onBranch = () => {} }) {
  const messages = (story.messages || []).map((m) => ({ ...m }));
  const listeners = new Set();
  const base = () => settings.origin + '/play/api/stories/' + encodeURIComponent(folder);
  const headers = () => ({ Authorization: 'Bearer ' + settings.key, 'Content-Type': 'application/json' });
  const changed = () => [...listeners].forEach((cb) => cb());
  const lastReplyIndex = () => { for (let i = messages.length - 1; i >= 0; i--) if (!messages[i].is_user) return i; return -1; };
  let mounted = null, shown = false, closed = false;
  const reach = async (...args) => { try { return await fetchFn(...args); } catch (e) { throw new Error(UNREACHABLE); } }; // fetch itself failed: the bridge is down

  async function call(method, path, body) {
    const r = await reach(base() + path, { method, headers: headers(), body: body === undefined ? undefined : JSON.stringify(body) });
    const text = await r.text();
    let json = null;
    try { json = JSON.parse(text); } catch (e) { /* not JSON */ }
    if (r.status === 401) { onKeyError(); throw new Error(KEY_TEXT); }
    if (r.status < 200 || r.status >= 300) throw new Error(homeErrorText(json, r.status));
    return json || {};
  }
  const post = (path, body = {}) => call('POST', path, body);
  const slot = (id) => '/saves/' + encodeURIComponent(id);

  return {
    settings,
    layout: 'stage',
    lastCharacterMessage() {
      const i = lastReplyIndex();
      if (i < 0) return { id: 'start', speaker: story.name, text: START_LINE, lines: [{ kind: 'narration', text: START_LINE }] };
      const m = messages[i];
      return { id: m.id, speaker: m.name, text: m.mes, lines: homeLines(m.mes) };
    },
    onNewMessage(cb) { listeners.add(cb); return () => listeners.delete(cb); },
    mount(el) { mounted = el; document.body.append(el); },
    unmount() { if (mounted) mounted.remove(); mounted = null; },
    history() {
      return messages.slice(-200)
        .map((m) => {
          const e = { speaker: m.name, text: String(m.mes || '').replace(/\*/g, '').replace(/\s+/g, ' ').trim() };
          const at = /^m(\d+)s/.exec(m.id || ''); // "m<file index>s<swipe>"
          if (at && !m.is_user && m !== messages[messages.length - 1]) e.index = Number(at[1]); // the server rewinds only to a reply that is not the last message
          return e;
        })
        .filter((e) => e.text);
    },
    async send(text) {
      const j = await post('/turn', { text });
      if (j.player) messages.push(j.player);
      if (j.reply) messages.push(j.reply);
      changed();
    },
    async regenerate() {
      const j = await post('/redo');
      if (j.reply) {
        const i = lastReplyIndex();
        if (i < 0) messages.push(j.reply); else messages[i] = j.reply;
      }
      changed();
    },
    async rewind(index) { onRestart(await post('/rewind', { index })); },
    listSaves() { return call('GET', '/saves'); },
    saveNow(name) { return post('/saves', { name }); },
    async loadSave(id) { onRestart(await post(slot(id) + '/load')); },
    async branchSave(id) { onBranch((await post(slot(id) + '/branch')).folder); },
    album() { return call('GET', '/album'); },
    // The core talks to the bridge only through here: its picture and PIC calls go to this story's own routes, its story/roam calls name this story's chat.
    async request({ method, url, headers: given, body }) {
      const path = new URL(url, settings.origin).pathname;
      const send = async (to, m, h, b) => { const r = await reach(to, { method: m, headers: h, body: b }); return { status: r.status, text: await r.text() }; };
      if (path === '/v1/scene/last') {
        const res = await send(base() + '/picture', 'GET', headers());
        let j;
        try { j = JSON.parse(res.text); } catch (e) { j = { state: 'failed', reason: 'The bridge sent no readable answer.' }; }
        if (j && j.state !== undefined && j.state !== 'none') j.at = Date.now() / 1000; // the browser's own clock: the core compares against it
        return { status: res.status, text: JSON.stringify(j) };
      }
      if (path === '/v1/scene/regen') return send(base() + '/redraw', 'POST', headers(), body);
      if (path === '/v1/scene/story' || path === '/v1/scene/roam') {
        let b = body;
        try { b = JSON.stringify({ ...JSON.parse(body), chat: 'play:' + story.play_id }); } catch (e) { /* forward as it is */ }
        return send(url, method, given || headers(), b);
      }
      return send(url, method, given, body);
    },
    // ✕ on the VN screen: the core hides the host chat while the screen is shown (true) and gives it back on closing (false).
    hostChat(hidden) {
      if (hidden) { shown = true; return; }
      if (shown && !closed) { closed = true; onClose(); }
    },
  };
}

// The library page. Options exist for tests: fetchFn, storage, loc ({hostname, origin}), makeCore.
function startPlayPage({ fetchFn = (...a) => fetch(...a), storage = localStorage, loc = location, makeCore = createSceneCore } = {}) {
  const $ = (id) => document.getElementById(id);
  const settings = makeSettings(storage, loc);
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const link = importLink(loc.hostname);
  let core = null, current = null, opening = false;

  const el = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  };
  const authHeaders = () => ({ Authorization: 'Bearer ' + settings.key, 'Content-Type': 'application/json' });
  const say = (text, isError) => { const m = $('message'); m.textContent = text; m.classList.toggle('err', !!isError); };
  const askKey = (on) => { $('key-form').hidden = !on; };
  const toMs = (v) => { const t = typeof v === 'number' ? (v < 1e11 ? v * 1000 : v) : Date.parse(v); return v && !isNaN(t) ? t : 0; };
  const fmtDate = (v) => {
    const d = new Date(toMs(v));
    if (!toMs(v)) return '';
    const p = (n) => String(n).padStart(2, '0');
    return d.getDate() + ' ' + MONTHS[d.getMonth()] + ' ' + p(d.getHours()) + ':' + p(d.getMinutes());
  };
  const readJson = async (r) => { try { return JSON.parse(await r.text()); } catch (e) { return null; } };

  function linkNode() {
    if (!link.href) return document.createTextNode(link.text);
    const a = el('a', '', link.text);
    a.href = link.href;
    return a;
  }

  function showEmpty() {
    const li = el('li', 'empty', 'No stories yet. ');
    if (link.href) li.append('Import a card or chat at ', linkNode(), '.');
    else li.append(link.text);
    $('stories').replaceChildren(li);
  }

  // One tile: the cover picture (or the name on a plain tile), who is with you, the chapter, the last played time.
  function row(s) {
    const li = el('li', 'story');
    const b = el('button', 'row');
    b.type = 'button';
    const art = el('div', s.cover ? 'art' : 'art plain');
    const name = el('span', 'name', s.name);
    const meta = el('div', 'meta');
    if (s.cover) {
      const img = el('img', 'cover');
      img.setAttribute('src', s.cover);
      img.alt = '';
      img.addEventListener('error', () => { img.remove(); art.classList.add('plain'); });
      art.append(img);
      meta.append(name);
    } else art.append(name);
    const n = Number(s.messages);
    const people = Array.isArray(s.people) ? s.people : [];
    if (people.length) meta.append(el('span', 'people', 'With ' + people.join(', ')));
    if (s.chapter) meta.append(el('span', 'chapter', s.chapter));
    meta.append(el('span', 'count', n === 1 ? '1 message' : n + ' messages'), el('span', 'when', fmtDate(s.played)));
    b.append(art, meta);
    b.addEventListener('click', () => open(s.folder));
    const lore = el('a', 'ghost lore-link', 'Lore'); // a link to the lore page: it does not open the story
    lore.href = '/play/files/lore.html?story=' + encodeURIComponent(s.folder);
    lore.setAttribute('aria-label', 'Lore for ' + s.name);
    li.append(b, lore);
    return li;
  }

  function showContinue(list) {
    const newest = list.reduce((best, s) => (toMs(s.played) > toMs(best && best.played) ? s : best), null);
    const b = $('continue');
    b.hidden = !newest;
    if (!newest) return;
    b.textContent = 'Continue: ' + newest.name;
    b.onclick = () => open(newest.folder);
  }

  async function reload() {
    $('stories').replaceChildren();
    $('continue').hidden = true;
    say('');
    if (!settings.key) { say(KEY_TEXT, true); askKey(true); return; }
    let r, list;
    try {
      r = await fetchFn(settings.origin + '/play/api/stories', { headers: authHeaders() });
      list = await readJson(r);
    } catch (e) { say('Could not reach the bridge.', true); return; }
    if (r.status === 401) { say(KEY_TEXT, true); askKey(true); return; }
    if (r.status < 200 || r.status >= 300 || !Array.isArray(list)) { say(homeErrorText(list, r.status), true); return; }
    askKey(false);
    if (!list.length) { showEmpty(); return; }
    $('stories').replaceChildren(...list.map(row));
    showContinue(list);
  }

  function closeStory() {
    if (!core) return Promise.resolve();
    const c = core;
    core = current = null;
    c.stop();
    $('library').hidden = false;
    return reload();
  }

  // A new core for an open answer. The adapter's callbacks act only while it is the current one (a stopped core may still call them).
  function begin(folder, story) {
    const adapter = createHomeAdapter({
      folder, story, settings, fetchFn,
      onClose: () => setTimeout(() => { if (current === adapter) closeStory(); }, 0),
      onKeyError: () => askKey(true),
      onRestart: (answer) => setTimeout(() => { if (current === adapter) restart(folder, answer); }, 0),
      onBranch: (made) => setTimeout(async () => { if (current === adapter) { await closeStory(); say('Saved as ' + made + '.'); } }, 0),
    });
    current = adapter;
    core = makeCore(adapter);
    $('library').hidden = true;
    core.start();
  }

  function restart(folder, story) {
    const old = core;
    core = current = null;
    try { old.stop(); begin(folder, story); } catch (e) {
      if (core) { core.stop(); core = current = null; }
      $('library').hidden = false;
      say(e.message || 'The story could not be restarted.', true);
    }
  }

  async function open(folder) {
    if (opening || core) return;
    opening = true;
    say('');
    try {
      const r = await fetchFn(settings.origin + '/play/api/stories/' + encodeURIComponent(folder) + '/open', { method: 'POST', headers: authHeaders(), body: '{}' });
      const story = await readJson(r);
      if (r.status === 401) { askKey(true); throw new Error(KEY_TEXT); }
      if (r.status < 200 || r.status >= 300 || !story) throw new Error(homeErrorText(story, r.status));
      begin(folder, story);
    } catch (e) {
      if (core) { core.stop(); core = current = null; }
      $('library').hidden = false;
      say(e.message || 'The story could not be opened.', true);
    } finally { opening = false; }
  }

  $('key-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const value = $('key').value.trim();
    if (!value) return;
    try { storage.setItem(KEY_NAME, value); } catch (err) { say('This browser would not keep the key.', true); return; }
    $('key').value = '';
    if (core) askKey(false); else reload(); // an open story reads the key from storage on its next call
  });
  $('key-form').addEventListener('keydown', (e) => e.stopPropagation()); // typing the key must not trigger the story's hotkeys

  async function importFile(file) {
    say('Importing ' + file.name + '.');
    try {
      const r = await fetchFn(settings.origin + '/play/api/import?filename=' + encodeURIComponent(file.name),
        { method: 'POST', headers: { Authorization: 'Bearer ' + settings.key, 'Content-Type': 'application/octet-stream' }, body: file });
      const j = await readJson(r);
      if (r.status === 401) { askKey(true); throw new Error(KEY_TEXT); }
      if (r.status < 200 || r.status >= 300 || !j) throw new Error(homeErrorText(j, r.status));
      await reload();
      say('Imported ' + (j.name || file.name) + '.');
    } catch (e) { say(e.message || 'The import failed.', true); }
  }
  $('import').addEventListener('click', () => $('import-file').click());
  $('import-file').addEventListener('change', (e) => {
    const file = e.target.files && e.target.files[0];
    if (file) importFile(file).finally(() => { e.target.value = ''; });
  });
  $('import-link').replaceChildren(linkNode());
  return { reload, open };
}
