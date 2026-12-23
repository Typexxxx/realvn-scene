// SillyTavern glue for the shared scene core. Plain ES module; no imports (ST's context comes in as an argument).
// ctx: the object from SillyTavern.getContext(), or a function returning a fresh one (characterId is a snapshot).

const REF_MIMES = ['image/png', 'image/jpeg', 'image/webp'];
const MAX_AVATAR = 10 * 1024 * 1024;
const click = (el, what) => { if (!el) throw new Error(what + ' not found'); el.click(); };
const now = (ctx) => (typeof ctx === 'function' ? ctx() : ctx);
const NOT_IN_CHAT = 'This message is not in the chat.';
const bearer = (settings) => ({ Authorization: 'Bearer ' + settings.key, 'Content-Type': 'application/json' });

// ST marks narration with *asterisks*: runs inside them become narration lines, the rest speech.
function toLines(mes) {
  const lines = [];
  mes.split(/\*([^*]+)\*/).forEach((part, i) => {
    const text = part.replace(/\s+/g, ' ').trim();
    if (text) lines.push({ kind: i % 2 ? 'narration' : 'speech', text });
  });
  return lines;
}

// fingerprint: smvFingerprint from the shared core (the story map's marks); without it the adapter has no canBranch/branch.
export function createStAdapter(ctx, settings, fetchFn = (...a) => fetch(...a), fingerprint = null) {
  let mounted = null;
  const adapter = {
    layout: 'stage', // the shared stage screen (rail, side panel, subtitles); ST's own chat stays underneath
    lastCharacterMessage() {
      const c = now(ctx);
      if (!c.characters || !c.characters.length) return null;
      const m = [...(c.chat || [])].reverse().find((x) => x && x.is_user === false && x.is_system !== true);
      if (!m || !m.mes) return null;
      const avatar = c.characters[c.characterId]?.avatar;
      return { speaker: m.name, text: m.mes, avatarUrl: avatar ? '/characters/' + avatar : '', lines: toLines(m.mes) };
    },
    onNewMessage(cb) {
      const c = now(ctx);
      const types = c.eventTypes || c.event_types;
      const names = [types.CHARACTER_MESSAGE_RENDERED, types.CHAT_CHANGED, types.MESSAGE_SWIPED].filter(Boolean);
      const onChat = () => cb({ newChat: true }); // a different chat was opened: the screen opens for it even after a close
      const fns = names.map((n) => (n === types.CHAT_CHANGED ? onChat : () => cb()));
      names.forEach((n, i) => c.eventSource.on(n, fns[i]));
      return () => names.forEach((n, i) => c.eventSource.removeListener(n, fns[i]));
    },
    mount(el) { mounted = el; document.body.append(el); },
    unmount() { if (mounted) mounted.remove(); mounted = null; },
    request: async ({ method, url, headers, body }) => {
      const r = await fetchFn(url, { method, headers, body });
      return { status: r.status, text: await r.text() };
    },
    backgroundEl: () => document.getElementById('chat'),
    // ST's own controls (ids/classes confirmed in ST 1.19.1 index.html + script.js): typing into the box and clicking send, swipes on the last message
    async send(text) {
      const box = document.getElementById('send_textarea'), but = document.getElementById('send_but');
      if (!box || !but) throw new Error('send box not found');
      box.value = text;
      box.dispatchEvent(new Event('input', { bubbles: true }));
      but.click();
    },
    async swipe(dir) { click(document.querySelector('.last_mes .swipe_' + (dir === 'left' ? 'left' : 'right')), 'swipe button'); },
    async regenerate() { click(document.getElementById('option_regenerate'), 'regenerate control'); },
    history() {
      return (now(ctx).chat || []).filter((m) => m && !m.is_system).slice(-200)
        .map((m) => ({ speaker: m.name, text: String(m.mes || '').replace(/\*/g, '').replace(/\s+/g, ' ').trim(), char: !m.is_user }))
        .filter((e) => e.text);
    },
    // Opens ST's Extensions drawer and this add-on's settings block, then scrolls to it.
    async openSettings() {
      const button = document.getElementById('extensions-settings-button');
      if (!button) throw new Error('settings not found');
      if (document.getElementById('rm_extensions_block')?.classList.contains('closedDrawer')) button.querySelector('.drawer-toggle')?.click();
      const block = document.getElementById('scene_memory_settings');
      if (!block) throw new Error('settings not found');
      if (block.querySelector('.inline-drawer-content')?.style.display === 'none') block.querySelector('.inline-drawer-toggle')?.click();
      block.scrollIntoView();
    },
    hostChat: (hidden) => document.documentElement.classList.toggle('smx-hide-host', hidden),
    async selfTest() {
      const c = now(ctx), types = c.eventTypes || c.event_types || {};
      return [
        { name: 'event hooks', ok: typeof c.eventSource?.on === 'function' && !!types.CHARACTER_MESSAGE_RENDERED },
        { name: 'find send box', ok: !!(document.getElementById('send_textarea') && document.getElementById('send_but')) },
        { name: 'find swipe buttons', ok: !!document.querySelector('.last_mes .swipe_right') },
        { name: 'find regenerate control', ok: !!document.getElementById('option_regenerate') },
      ];
    },
    settings,
  };
  if (typeof fingerprint === 'function') {
    // The newest bot message of the whole chat (not history()'s 200-message window) whose fingerprint is mark; -1 when there is none.
    const find = (mark) => {
      const chat = now(ctx).chat || [];
      for (let i = chat.length - 1; mark && i >= 0; i--) {
        const m = chat[i];
        if (m && !m.is_user && !m.is_system && fingerprint(m.mes) === mark) return i;
      }
      return -1;
    };
    // ST 1.19.1: /branch-create <message id> makes the branch file and opens it, the original chat stays; its answer is the new branch's name.
    Object.assign(adapter, {
      canBranch: (mark) => (find(mark) >= 0 ? true : NOT_IN_CHAT),
      async branch(mark) {
        const i = find(mark);
        if (i < 0) return { ok: false, reason: NOT_IN_CHAT };
        try {
          const r = await now(ctx).executeSlashCommandsWithOptions('/branch-create ' + i);
          return r && r.pipe && !r.isError && !r.isAborted ? { ok: true } : { ok: false, reason: 'SillyTavern did not make the branch.' };
        } catch (e) { return { ok: false, reason: e && e.message || 'branch failed' }; }
      },
    });
  }
  return adapter;
}

// The active character goes to the proxy: card text to /v1/scene/card, avatar picture to /v1/scene/reference.
const sentAvatar = new Set();
export async function postCard(getCtx, settings, fetchFn = (...a) => fetch(...a)) {
  const c = getCtx();
  const ch = c.characters?.[c.characterId];
  if (!ch || !ch.name || !settings.origin || !settings.key) return;
  const card = { name: ch.name, description: ch.description || '', personality: ch.personality || '' };
  await fetchFn(settings.origin + '/v1/scene/card', { method: 'POST', headers: bearer(settings), body: JSON.stringify(card) });
  if (!ch.avatar || sentAvatar.has(ch.name + '|' + ch.avatar)) return;
  const pic = await fetchFn('/characters/' + encodeURIComponent(ch.avatar));
  const mime = (pic.headers.get('content-type') || '').split(';')[0].trim().toLowerCase();
  const bytes = new Uint8Array(await pic.arrayBuffer());
  if (pic.status !== 200 || !REF_MIMES.includes(mime) || !bytes.length || bytes.length > MAX_AVATAR) return;
  let bin = '';
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  const body = { source: 'sillytavern', source_url: '', character: ch.name, card_text: [card.description, card.personality].filter(Boolean).join('\n'),
    images: [{ b64: btoa(bin), mime, nearby_text: ch.name, url: '' }] };
  const r = await fetchFn(settings.origin + '/v1/scene/reference', { method: 'POST', headers: bearer(settings), body: JSON.stringify(body) });
  if (r.status === 200) sentAvatar.add(ch.name + '|' + ch.avatar);
}

// One add-on: apply() makes the core match settings.enabled/mode; off removes everything it added.
export function createAddon({ getCtx, settings, makeCore, fetchFn = (...a) => fetch(...a) }) {
  let core = null, unsub = null;
  const send = () => postCard(getCtx, settings, fetchFn).catch((e) => console.warn('REALVN Scene: card not sent', e.message));
  const addon = {
    get core() { return core; },
    apply() {
      if (core) { core.stop(); unsub(); core = unsub = null; }
      if (!settings.enabled) return;
      core = makeCore(createStAdapter(getCtx, settings, fetchFn, makeCore.fingerprint)); // the core carries its smvFingerprint (the add-on gets only createSceneCore)
      core.start();
      const c = getCtx();
      const types = c.eventTypes || c.event_types;
      c.eventSource.on(types.CHAT_CHANGED, send);
      unsub = () => c.eventSource.removeListener(types.CHAT_CHANGED, send);
      send();
    },
    setMode(mode) { settings.mode = mode; if (core) core.setMode(mode); },
  };
  return addon;
}
