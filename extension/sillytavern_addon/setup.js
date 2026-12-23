// Setup tab rows: what the computer has. proxy = {status, json}: status 0 = unreachable; json = the /v1/scene/setup reply.
const link = {
  node: 'https://nodejs.org', st: 'https://github.com/SillyTavern/SillyTavern', comfyui: 'https://www.comfy.org',
  ollama: 'https://ollama.com', tampermonkey: 'https://www.tampermonkey.net',
  capture: 'https://greasyfork.org/scripts/573554', extractor: 'https://github.com/erpocalypse/jai-card-extractor',
};

export function helpRows(help) {
  const controls = (help && Array.isArray(help.controls) ? help.controls : []).map((c) => ({ label: c.label, text: c.text }));
  return [...controls, { label: 'Bridge model', text: help && help.bridge || '' }];
}

export function setupRows(proxy) {
  const ok = proxy.status === 200 && proxy.json;
  const run = (v) => (ok ? { state: v ? 'have' : 'missing', note: v ? 'running' : 'not running' } : { state: 'check', note: 'needs the proxy' });
  const px = ok ? { state: 'have', note: 'running' }
    : proxy.status === 401 ? { state: 'missing', note: 'wrong key' }
    : { state: 'missing', note: proxy.status ? 'error ' + proxy.status : 'not running' };
  const me = { state: 'check', note: 'check yourself' };
  return [
    { id: 'node', label: 'Node.js', state: 'have', note: 'running (SillyTavern needs it)', url: link.node },
    { id: 'st', label: 'SillyTavern', state: 'have', note: 'running (this page)', url: link.st },
    { id: 'proxy', label: 'REALVN Scene bridge', ...px, url: '' },
    { id: 'comfyui', label: 'ComfyUI', ...run(ok && proxy.json.comfyui), url: link.comfyui },
    { id: 'ollama', label: 'Ollama', ...run(ok && proxy.json.ollama), url: link.ollama },
    { id: 'tampermonkey', label: 'Tampermonkey', ...me, url: link.tampermonkey },
    { id: 'extension', label: 'Janitor browser extension', ...me, url: '' },
    { id: 'capture', label: 'Card-capture userscript', ...me, url: link.capture },
    { id: 'extractor', label: 'jai-card-extractor', ...me, url: link.extractor },
  ];
}

async function checkedFetch(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) throw new Error('HTTP ' + response.status);
  return response;
}

function exportFile(bridge, path) {
  return checkedFetch(bridge.origin + '/v1/export' + path, {
    headers: { Authorization: 'Bearer ' + bridge.key },
    cache: 'no-store',
  });
}

export async function loadJanitorExports(bridge) {
  const response = await exportFile(bridge, '');
  return (await response.json()).exports;
}

export async function sendImportReceipt(bridge, id, receipt) {
  const response = await checkedFetch(bridge.origin + '/v1/export/' + encodeURIComponent(id), {
    method: 'POST',
    headers: {Authorization: 'Bearer ' + bridge.key, 'Content-Type': 'application/json'},
    body: JSON.stringify(receipt),
  });
  if (!(await response.json()).ok) throw new Error('Bridge did not acknowledge the import');
}

export async function importJanitorExport(bundle, bridge, ctx, report, confirm) {
  const files = bundle.files.map((file, index) => ({ ...file, index }));
  const revision = new URLSearchParams({ revision: bundle.revision ?? bundle.created });
  const sprites = files.filter(file => file.kind === 'sprite');
  const backgrounds = files.filter(file => file.kind === 'background');
  const failures = [];

  const attempt = async (part, action) => {
    try {
      return await action();
    } catch (error) {
      failures.push(part + ' (' + error.message + ')');
      return null;
    }
  };

  const upload = async (route, file, fields = {}, rewrite) => {
    const response = await exportFile(bridge, '/' + encodeURIComponent(bundle.id) + '/file/' + file.index + '?' + revision);
    const body = new FormData();
    body.append('avatar', rewrite ? new Blob([rewrite(await response.text())]) : await response.blob(), file.name);
    for (const [key, value] of Object.entries(fields)) body.append(key, value);
    return checkedFetch('/api/' + route, {
      method: 'POST',
      headers: ctx.getRequestHeaders({ omitContentType: true }),
      body,
    });
  };

  const avatar = await attempt('card', async () => {
    const file = files.find(file => file.kind === 'card');
    const response = await upload('characters/import', file, { file_type: 'png' });
    const { file_name, error } = await response.json();
    // SillyTavern can return HTTP 200 with {error: true} when the import fails.
    if (error || typeof file_name !== 'string' || !file_name.trim()) {
      throw new Error('SillyTavern returned no character filename');
    }
    return file_name + '.png';
  });

  const lorebook = files.find(file => file.kind === 'lorebook');
  const world = lorebook && await attempt('lorebook', async () => {
    const response = await upload('worldinfo/import', lorebook);
    const { name } = await response.json();
    if (!name) throw new Error('SillyTavern returned no lorebook name');
    return name;
  });

  if (avatar && world) {
    await attempt('lorebook link', () => checkedFetch('/api/characters/merge-attributes', {
      method: 'POST',
      headers: ctx.getRequestHeaders(),
      body: JSON.stringify({ avatar, data: { extensions: { world } } }),
    }));
  }

  const chat = files.find(file => file.kind === 'chat');
  // The bundle does not know the player's name: put this SillyTavern's persona on the player's lines.
  const asPlayer = text => text.split('\n').map(line => {
    const message = JSON.parse(line);
    return JSON.stringify(message.is_user ? { ...message, name: ctx.name1 || message.name } : message);
  }).join('\n');
  const chatImported = avatar && chat && await attempt('chat', async () => {
    const post = (route, body) => checkedFetch('/api/' + route, {
      method: 'POST', headers: ctx.getRequestHeaders(), body: JSON.stringify(body),
    });
    // A new card has no chat folder yet; SillyTavern's chat list request makes it, and its import needs it.
    await post('chats/get', { avatar_url: avatar, file_name: 'none' });
    const response = await upload('chats/import', chat,
      { file_type: 'jsonl', avatar_url: avatar, character_name: bundle.name, user_name: ctx.name1 || 'User' }, asPlayer);
    const { fileNames, error } = await response.json();
    if (error || !fileNames?.[0]) throw new Error('SillyTavern did not take the chat');
    // Open the character on this chat.
    await post('characters/merge-attributes', { avatar, chat: fileNames[0].replace(/\.jsonl$/, '') });
    return true;
  });

  let spritesImported = 0;
  let backgroundsImported = 0;
  // The sprites API treats a slash as a subfolder. The character importer removes it.
  const spriteFolder = bundle.name.replaceAll('/', '');
  for (const file of sprites) {
    const result = await attempt('sprite ' + file.label, () => upload('sprites/upload', file, {
      name: spriteFolder, label: file.label,
    }));
    if (result) spritesImported++;
  }
  for (const file of backgrounds) {
    const result = await attempt('background ' + file.name, () => upload('backgrounds/upload', file));
    if (result) backgroundsImported++;
  }

  const imported = [
    ...(avatar ? ['card'] : []),
    ...(world ? ['lorebook'] : []),
    ...(chatImported ? ['chat'] : []),
    spritesImported + '/' + sprites.length + ' sprites',
    backgroundsImported + '/' + backgrounds.length + ' backgrounds',
  ];
  let pendingReceipt = false;
  const summary = () => 'Imported ' + bundle.name + ': ' + imported.join(', ')
    + (failures.length ? '. Failed: ' + failures.join('; ') : '')
    + (pendingReceipt ? '. Import receipt pending. Check again to retry.' : '');
  report(summary());
  if (avatar && confirm) {
    pendingReceipt = !await confirm({
      revision: revision.get('revision'), cardImported: true,
      assets: {done: Number(Boolean(world)) + Number(Boolean(chatImported)) + spritesImported + backgroundsImported,
        total: Number(Boolean(lorebook)) + Number(Boolean(chat)) + sprites.length + backgrounds.length},
      failedParts: [...failures],
    });
    if (pendingReceipt) report(summary());
  }
  const failedImports = failures.length;
  if (world) await attempt('refresh lorebooks', () => ctx.updateWorldInfoList());
  await attempt('refresh characters', () => ctx.getCharacters());
  if (failures.length > failedImports) report(summary());
}
