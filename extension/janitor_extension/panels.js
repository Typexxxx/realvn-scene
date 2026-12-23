'use strict';
// <help>
const smHelp = {"title":"How to play","controls":[{"id":"read","label":"Click or Space","text":"Shows the next line of the reply."},{"id":"choices","label":"1 2 3","text":"Picks one of the choices shown when a reply ends and sends it as your line."},{"id":"type","label":"Say something","text":"Type your own line at the bottom and press Enter to send it."},{"id":"strip","label":"Top bar","text":"Shows the place, the time, the chapter and who is here; click the place to see where you can go."},{"id":"auto","label":"AUTO","text":"Reads on by itself and stops when you can choose."},{"id":"skip","label":"SKIP","text":"Shows the rest of the reply at once."},{"id":"log","label":"LOG","text":"Shows the lines so far, with a Go back here button on each character reply."},{"id":"map","label":"MAP","text":"Shows the story so far and lets you go back to an earlier scene."},{"id":"act","label":"ACT","text":"Opens quick actions: talk to someone, look around, wait, skip to evening or morning, or leave."},{"id":"menu","label":"MENU","text":"Opens the story game: the day, people, goals, facts, news and its settings. Needs the bridge."},{"id":"explore","label":"Explore","text":"In ACT and on the MAP: walk room to room with the arrow keys or WASD. Walking sends nothing to the chat. It lights up once the room you are in and three more are painted."},{"id":"pic","label":"PIC","text":"Draws a new picture for this scene."},{"id":"hide","label":"HIDE","text":"Hides the text box; a click brings it back."},{"id":"swipe","label":"◀ ▶","text":"Switch between versions of the last reply; ▶ on the newest one asks for a new one (Janitor only does this from the newest version)."},{"id":"redo","label":"↻","text":"Writes the last reply again."},{"id":"think","label":"THINK","text":"Writes the last reply again, thinking longer first. Needs the bridge."},{"id":"settings","label":"⚙","text":"Opens the REALVN Scene settings."},{"id":"close","label":"✕","text":"Closes this screen; the Scene button brings it back."},{"id":"dot","label":"●","text":"Green when the site's buttons are found, red when the site has changed."},{"id":"reading","label":"Reading","text":"Sets the text speed, the AUTO delay and the text size."},{"id":"export","label":"Export to ST","text":"Saves this character for SillyTavern (Janitor only)."},{"id":"lights","label":"Lights","text":"Chat model, Bridge, Pictures: green works, red has a problem, grey is not known yet. Click one to see what to do."}],"bridge":"Choices, the top bar, places, chapter titles and Explore need the bridge model: in a chat that uses Janitor's own model they stay empty, but ACT and typing still work.","tour":["Click anywhere or press Space to read on.","When a reply ends, pick a choice here (or press 1, 2 or 3), or type your own line.","This bar shows where you are, what time it is and who is with you. Click it to see the places.","MAP shows the story so far and lets you go back to an earlier scene.","Press ? any time to see what every button does."],"again":"Show the tour again","choices":"Choices","hint":"Let characters point out where to go","paint":"Paint rooms in the background","posed":"Posed pictures","ahead":"Paint the next place and outfit ahead","same":"Same look all chat","newLook":"New look","roamBridge":"Free roam needs the bridge model","lights":"Connection lights","conn":{"title":"Connection","retry":"Try again","all":"All three work.","name":{"model":"Chat model","bridge":"Bridge","pictures":"Pictures"},"state":{"ok":"works","failed":"problem","unknown":"not known yet"},"unknown":{"model":"Not known yet. It shows after your next reply through the bridge.","bridge":"Checking...","pictures":"Not known yet. It shows after the next picture."},"behind":"Not known until the bridge answers.","model":{"key":"The model service refused the key. Check the OpenRouter key in the bridge's config.json on your main PC, then restart the bridge.","credit":"The model account has no credit left. Add credit at OpenRouter, then send your message again.","limit":"The model is getting too many requests. Wait a minute, then send your message again.","timeout":"The model took too long to answer. Send your message again.","down":"The model service did not answer. Check the internet on your main PC, then send your message again.","other":"The model refused the last message. Look at the bridge window on your main PC."},"bridge":{"down":"The bridge does not answer. On your main PC run Start Janitor Bridge.cmd. If you play on another PC, check that Tailscale is on.","key":"The bridge key is wrong. Copy the key from your main PC into the settings here, then press Try again."},"pictures":{"down":"No answer from ComfyUI. Start ComfyUI on your main PC, then press Try again.","busy":"ComfyUI is still busy with another picture. Wait a minute, then press PIC.","restart":"ComfyUI is running an old copy of the picture part. Restart ComfyUI on your main PC, then press PIC.","failed":"The last picture failed. Look at the ComfyUI window on your main PC, then press PIC."}}};
// </help>

globalThis.smPanels = {
  create(runtime) {
    const get = id => document.getElementById(id);
    const ticket = n => Number.isInteger(n) ? 'No. ' + String(n).padStart(3, '0') : '—';
    const time = at => at ? new Date(at).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', hour12: false}) : '—';
    const day = at => {
      const date = new Date(at);
      return at && Number.isFinite(date.getTime()) ? date.toLocaleDateString([], {day: '2-digit', month: 'short'}) : '—';
    };
    const message = error => error?.status === 401 ? 'Sign in to Janitor' : error.message;
    function element(tag, classes, text = '') {
      const node = document.createElement(tag);
      node.className = classes;
      node.textContent = text;
      return node;
    }
    function button(label, action, classes = 'control') {
      const node = element('button', classes, label);
      node.type = 'button';
      node.onclick = action;
      return node;
    }
    function icon(name) {
      const node = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      const use = document.createElementNS(node.namespaceURI, 'use');
      use.setAttribute('href', (runtime.icons || 'icons.svg') + '#' + name);
      node.setAttribute('viewBox', '0 0 24 24');
      node.setAttribute('aria-hidden', 'true');
      node.append(use);
      return node;
    }
    const info = (text = '') => {
      const node = element('p', 'feedback', text);
      node.setAttribute('role', 'status');
      return node;
    };
    const nav = (caption, refresh) => {
      const bar = element('div', 'panel-toolbar');
      const action = button('Refresh', refresh);
      action.prepend(icon('refresh'));
      bar.append(caption, action);
      return bar;
    };
    const rows = new Map(), seenPages = new Set(), portraits = new Map();
    let active, shown = false, version = 0, next = 1, more = true, chatCount, chatError, checkChats;
    let exports = [], current, selectedExport, exportError, checkExports;
    let accountRequest, exportRequest, settingsLoaded;
    const characterList = element('div', 'character-list');
    const characterErrors = element('div', 'feedback-group');
    const characterNotice = info();
    const exportChecked = element('span', 'ticket');
    const chatsList = element('ul', 'chat-list');
    const chatsCount = element('span', 'ticket');
    const chatsStatus = info();
    const chatsChecked = element('span', 'ticket');
    const moreChats = button('More chats', () => loadChats());
    const gallery = element('div', 'contact-sheet');
    const galleryStatus = info();
    const galleryChecked = element('span', 'ticket');
    const bridgeBody = element('div', 'bridge-readout');
    const bridgeChecked = element('span', 'ticket');
    let gallerySignature;

    function dialog(id, label) {
      const popup = element('dialog', 'sheet-dialog');
      popup.id = id;
      popup.setAttribute('aria-label', label);
      document.body.append(popup);
      return popup;
    }
    const sourceDialog = dialog('source-dialog', 'Choose a source chat');
    const frameDialog = dialog('frame-dialog', 'Enlarged frame');
    const close = popup => button('Close', () => popup.close());

    function avatarURL(value) {
      if (!value) return '';
      if (/^https:\/\//i.test(value)) return value;
      return 'https://ella.janitorai.com/bot-avatars/' + value.replace(/^\/+/, '');
    }
    async function getPortrait(bundle) {
      const index = bundle.files.findIndex(file => file.kind === 'card');
      if (index < 0) return '';
      const revision = bundle.revision || bundle.created;
      const route = '/v1/export/' + encodeURIComponent(bundle.id) + '/file/' + index
        + '?' + new URLSearchParams({revision});
      if (!portraits.has(route)) {
        portraits.set(route, (async () => {
          const result = await runtime.request({kind: 'bridge', method: 'GET', path: route, binary: true});
          if (result.status !== 200 || !result.chunks?.length) return '';
          const parts = result.chunks.map(chunk => Uint8Array.from(atob(chunk), char => char.charCodeAt(0)));
          return URL.createObjectURL(new Blob(parts, {type: result.mime}));
        })().catch(() => ''));
      }
      return portraits.get(route);
    }
    function releasePortraits() {
      for (const load of portraits.values()) load.then(url => { if (url) URL.revokeObjectURL(url); });
      portraits.clear();
    }

    function editionDetails(bundle) {
      const details = element('details', 'edition-details');
      details.append(element('summary', '', 'Import details'));
      const receipt = bundle.receipt;
      if (receipt) {
        details.append(element('p', 'ticket', 'Confirmed ' + day(receipt.importedAt) + ' · ' + receipt.revision),
          element('p', '', receipt.assets.done + '/' + receipt.assets.total + ' assets'));
        for (const failure of receipt.failedParts) details.append(element('p', '', failure));
      }
      const prior = bundle.priorReceipt;
      details.append(element('p', '', bundle.receiptUnavailable ? 'Import history unavailable'
        : prior ? 'Earlier edition confirmed ' + day(prior.importedAt) + ' · ' + prior.revision
          : 'Earlier imports unverified'));
      return details;
    }

    function showSources(card, selected) {
      sourceDialog.replaceChildren();
      const label = element('label', 'field', 'Source chat');
      const list = element('select', '');
      for (const row of card.chats) {
        const option = element('option', '', day(row.lastAt) + ' · ' + (row.name || card.name) + ' · ' + row.id);
        option.value = row.id;
        list.append(option);
      }
      list.value = selected || card.chats[0].id;
      label.append(list);
      sourceDialog.append(element('h2', '', card.name), label,
        element('div', 'dialog-actions'));
      sourceDialog.querySelector('.dialog-actions').append(close(sourceDialog),
        button('Export', () => { sourceDialog.close(); exportFrom(card, list.value); }, 'control primary'));
      if (!sourceDialog.open) sourceDialog.showModal();
      list.focus();
    }

    async function exportFrom(card, chatId) {
      if (selectedExport) return;
      const generation = version;
      selectedExport = true;
      characterNotice.textContent = 'Exporting ' + card.name + '…';
      try {
        const result = await runtime.call('janitor.export', card.characterId, chatId);
        if (generation === version && result) announceExport(result);
      } catch (error) {
        if (generation === version) announceExport('Export failed: ' + message(error));
      }
      finally { selectedExport = false; }
    }

    async function chooseSource(card) {
      const generation = version;
      if (more) {
        characterNotice.textContent = 'Finding source chats…';
        while (generation === version && more && !chatError) await loadChats();
        if (generation !== version) return;
        card = smLibrary.joinCharacters(exports, [...rows.values()], current)
          .find(row => row.characterId === card.characterId) || card;
      }
      if (!card.chats.length) {
        characterNotice.textContent = chatError || 'No source chat is available for ' + card.name + '.';
      } else if (card.chats.length === 1) exportFrom(card, card.chats[0].id);
      else {
        characterNotice.textContent = '';
        showSources(card, current?.characterId === card.characterId ? current.id : '');
      }
    }

    function characterCard(card) {
      const bundle = card.bundle;
      const cardNode = element('article', 'character-card');
      const portrait = element('div', 'portrait');
      const filler = element('span', 'portrait-type', card.name);
      portrait.append(filler);
      const usePortrait = async () => {
        const url = bundle ? await getPortrait(bundle) : avatarURL(card.avatar);
        if (!url) return;
        const img = element('img', '');
        img.alt = '';
        img.onload = () => { filler.hidden = true; img.hidden = false; };
        img.hidden = true;
        img.src = url;
        portrait.prepend(img);
      };
      usePortrait();
      if (bundle?.receipt) {
        const partial = bundle.receipt.failedParts.length > 0 || bundle.receipt.assets.done < bundle.receipt.assets.total;
        portrait.append(element('span', 'import-stamp', 'IN ST'));
        if (partial) portrait.append(element('span', 'partial-label', 'Partial'));
      } else if (bundle) portrait.append(element('span', 'export-ribbon', 'EXPORTED'));
      cardNode.append(portrait, element('h2', 'character-name', card.name));
      const details = element('div', 'card-actions');
      if (card.characterId) details.append(button(bundle ? 'Re-export' : 'Export', () => chooseSource(card)));
      if (bundle) details.append(editionDetails(bundle));
      cardNode.append(details);
      return cardNode;
    }

    function drawCharacters() {
      const cards = smLibrary.joinCharacters(exports, [...rows.values()], current);
      characterList.replaceChildren(...cards.map(characterCard));
      if (!cards.length && !exportRequest) characterList.append(info('No exports recorded. Open a character in Janitor to export it.'));
      characterErrors.replaceChildren();
      if (exportError) characterErrors.append(info(exportError), button('Retry', loadExports));
      if (chatError) characterErrors.append(info(chatError), button('Retry chats', retryChats));
      exportChecked.textContent = checkExports ? 'Checked ' + time(checkExports) : 'Exports';
    }

    function drawChats() {
      chatsCount.textContent = chatCount?.complete ? ticket(chatCount.total) + ' chats'
        : Math.max(rows.size, chatCount?.total || 0) + ' loaded';
      chatsChecked.textContent = checkChats ? 'Checked ' + time(checkChats) : '';
      chatsStatus.textContent = chatError || chatCount?.error || (!rows.size && !more ? 'No chats recorded.' : '');
      const retry = get('retry-chats');
      retry.hidden = !(chatError || chatCount?.error);
      chatsList.replaceChildren(...[...rows.values()].map(row => {
        const item = element('li', 'chat-row');
        const date = element('time', 'ticket', day(row.lastAt));
        const name = element('span', 'chat-name', row.name || 'Unnamed character');
        item.append(date, name, button('Open', () => runtime.call('janitor.open', row.id)
          .catch(error => { chatsStatus.textContent = message(error); })));
        return item;
      }));
      moreChats.hidden = !more || Boolean(chatError);
    }

    async function loadExports() {
      if (exportRequest) return exportRequest;
      exportError = '';
      const request = (async () => {
        try {
          const items = await runtime.bundles();
          exports = Array.isArray(items) ? items : [];
        } catch (error) { exportError = error.status === 401 ? 'Bridge reached · check key' : error.message; }
        finally { checkExports = Date.now(); exportRequest = null; drawCharacters(); }
      })();
      exportRequest = request;
      return request;
    }

    async function loadCurrent() {
      const before = version;
      try {
        const result = await runtime.call('janitor.current');
        if (version === before) current = result;
      } catch { if (version === before) current = null; }
      if (version === before) drawCharacters();
    }

    async function loadChats() {
      if (accountRequest || !more) return accountRequest;
      const generation = version, page = next;
      const loaded = (async () => {
        try {
          const result = await (await runtime.account).listChats(page);
          if (generation !== version) return;
          const signature = JSON.stringify(result.items.map(row => row.id).sort());
          if (seenPages.has(signature)) throw new Error('Janitor repeated a chat page');
          seenPages.add(signature);
          for (const row of result.items) rows.set(row.id, row);
          more = result.hasMore;
          next = page + 1;
          chatError = '';
        } catch (error) { if (generation === version) chatError = message(error); }
        finally {
          if (generation === version) {
            accountRequest = null;
            checkChats = Date.now();
            drawChats();
            drawCharacters();
          }
        }
      })();
      accountRequest = loaded;
      return loaded;
    }

    async function loadCount() {
      const generation = version;
      try {
        const count = await (await runtime.account).getChatCount();
        if (generation === version) chatCount = count;
      } catch (error) { if (generation === version) chatError = message(error); }
      if (generation === version) drawChats();
    }
    function clearAccount() {
      version++;
      rows.clear();
      seenPages.clear();
      current = chatCount = accountRequest = checkChats = null;
      chatError = '';
      next = 1;
      more = true;
      characterNotice.textContent = '';
      if (sourceDialog.open) sourceDialog.close();
      drawChats();
      drawCharacters();
    }
    async function retryChats() {
      (await runtime.account).reset();
      clearAccount();
      await Promise.all([loadChats(), loadCount(), loadCurrent()]);
    }

    function picture(frame, expired) {
      const image = element('div', 'frame-composite');
      for (const [url, layer] of [[frame.room, 'room'], [frame.url, frame.layer]]) {
        if (!url) continue;
        const img = element('img', 'layer-' + layer);
        img.alt = '';
        img.onerror = expired;
        img.src = url;
        image.append(img);
      }
      return image;
    }
    function enlarge(frame) {
      const headline = element('h2', 'ticket', ticket(frame.frame));
      const visual = picture(frame, () => visual.replaceChildren(info('Frame unavailable')));
      frameDialog.replaceChildren(headline, visual, close(frameDialog));
      frameDialog.showModal();
    }
    function drawGallery(state) {
      galleryChecked.textContent = state?.checkedAt ? 'Checked ' + time(state.checkedAt) : 'Pictures';
      galleryStatus.textContent = state?.recent?.length ? '' : state?.recent
        ? 'No pictures recorded yet.' : 'Recent pictures unavailable. Refresh to retry.';
      const signature = JSON.stringify(state?.recent);
      if (signature === gallerySignature) return;
      gallerySignature = signature;
      gallery.replaceChildren(...(state?.recent || []).map(frame => {
        const card = button('', () => enlarge(frame), 'frame-card');
        card.setAttribute('aria-label', 'Enlarge frame ' + frame.frame);
        const unavailable = () => {
          visual.replaceChildren(element('span', 'frame-unavailable', 'Frame unavailable'));
          card.disabled = true;
          card.setAttribute('aria-label', 'Frame ' + frame.frame + ' unavailable');
        };
        const visual = picture(frame, unavailable);
        card.append(visual, element('span', 'frame-number ticket', ticket(frame.frame)));
        return card;
      }));
    }

    function setBridge(state) {
      const lamp = element('span', 'stage-light' + (state?.up ? ' lit' : ''));
      lamp.setAttribute('aria-hidden', 'true');
      const pair = (name, value) => {
        const row = element('div', 'bridge-row');
        row.append(element('dt', '', name), element('dd', 'ticket', value));
        return row;
      };
      const heading = element('div', 'stage-status');
      heading.append(lamp, element('span', 'ticket', state?.status || 'Checking…'));
      bridgeChecked.textContent = 'Checked ' + time(state?.checkedAt);
      const queue = element('dl', '');
      queue.append(pair('Waiting', ticket(state?.waiting)), pair('Drawing', state?.activeStep || '—'));
      const dependencies = element('div', 'dependencies');
      for (const [name, key] of [['ComfyUI', 'comfyui'], ['Ollama', 'ollama']]) {
        const value = state?.dependencies?.[key];
        dependencies.append(element('span', 'ticket', name + ' ' + (value === true ? 'up' : value === false ? 'down' : '—')));
      }
      bridgeBody.replaceChildren(heading, queue, dependencies);
      if (state?.details) bridgeBody.append(info(state.details));
      drawGallery(state);
    }

    const refreshBridge = () => runtime.bridge.refresh();

    function setupSettings() {
      if (settingsLoaded) return settingsLoaded;
      const form = element('form', 'setup-form');
      const input = (label, id, type) => {
        const field = element('label', 'field', label);
        const value = element('input', '');
        value.id = id;
        value.type = type;
        field.append(value);
        form.append(field);
        return value;
      };
      const local = input('Local bridge', 'local-bridge', 'text');
      local.value = 'http://127.0.0.1:8790';
      local.readOnly = true;
      const key = input('Bridge key', 'bridge-key', 'password');
      key.autocomplete = 'off';
      const tunnel = input('Tailscale HTTPS address (optional)', 'bridge-tunnel', 'url');
      tunnel.placeholder = 'https://name.ts.net';
      const view = element('fieldset', 'view-mode');
      view.append(element('legend', '', 'View'));
      for (const [name, value] of [['VN', 'vn'], ['Chat', 'chat']]) {
        const label = element('label', '');
        const radio = element('input', '');
        radio.type = 'radio';
        radio.name = 'mode';
        radio.value = value;
        label.append(radio, document.createTextNode(name));
        view.append(label);
      }
      const save = element('button', 'control primary', 'Save');
      save.type = 'submit';
      const status = info();
      const actions = element('div', 'settings-actions');
      let connectionTests = 0;
      actions.append(save, button('Test connection', async () => {
        const test = ++connectionTests;
        status.textContent = 'Checking…';
        const state = await refreshBridge();
        if (test === connectionTests) status.textContent = state
          ? [state.status, state.details].filter(Boolean).join(' · ') : 'Check superseded. Test connection again.';
      }));
      form.append(view, actions, status);
      const howto = element('dl', '');
      howto.id = 'how-to-play';
      for (const c of smHelp.controls || []) howto.append(element('dt', '', c.label), element('dd', '', c.text));
      const howtoHead = element('h4', '', 'How to play');
      get('settings').append(form, howtoHead, howto, element('p', '', smHelp.bridge || ''), button('Reset window position', () => runtime.shell.resetGeometry()));

      let saved = {key: '', tunnel: '', mode: 'vn'};
      function apply(next) {
        saved = next;
        return runtime.storage.set({smSettings: next});
      }
      view.onchange = async event => {
        try { await apply({...saved, mode: event.target.value}); }
        catch (error) { status.textContent = error.message; }
      };
      form.onsubmit = async event => {
        event.preventDefault();
        try {
          let origin = '';
          if (tunnel.value.trim()) {
            const url = new URL(tunnel.value.trim());
            if (url.protocol !== 'https:' || !url.hostname.endsWith('.ts.net') || url.port) {
              throw new Error('Enter an HTTPS Tailscale address.');
            }
            origin = url.origin;
            if (origin !== saved.tunnel && !await runtime.permissions.request({origins: [origin + '/*']})) {
              throw new Error('Access was declined for ' + origin);
            }
          }
          await apply({...saved, tunnel: origin, key: key.value.trim()});
          tunnel.value = origin;
          status.textContent = 'Saved.';
          releasePortraits();
        } catch (error) { status.textContent = error.message; }
      };
      settingsLoaded = runtime.storage.get('smSettings').then(({smSettings}) => {
        saved = {...saved, ...smSettings};
        key.value = saved.key;
        tunnel.value = saved.tunnel;
        [...form.querySelectorAll('input[name=mode]')].find(item => item.value === saved.mode).checked = true;
      }).catch(error => { status.textContent = error.message; });
      return settingsLoaded;
    }

    function announceExport(notice) {
      characterNotice.textContent = notice;
      if (notice.startsWith('Saved ')) {
        releasePortraits();
        loadExports();
      }
    }

    get('characters').append(nav(exportChecked, () => { releasePortraits(); loadExports(); retryChats(); }),
      characterNotice, characterErrors, characterList);
    const retry = button('Retry', retryChats);
    retry.id = 'retry-chats';
    get('chats').append(nav(chatsCount, retryChats), chatsChecked, chatsStatus, retry, chatsList, moreChats);
    get('pictures').append(nav(galleryChecked, refreshBridge), galleryStatus, gallery);
    get('bridge').append(nav(bridgeChecked, refreshBridge), bridgeBody);
    drawChats();
    setBridge();

    return {
      async change({tab, collapsed}) {
        const prior = active;
        active = tab;
        shown = !collapsed;
        if (!shown) return;
        if (prior !== tab) document.querySelector('.paper').scrollTop = 0;
        if (tab === 'characters') await Promise.all([loadExports(), loadCurrent(), next === 1 ? loadChats() : null]);
        if (tab === 'chats') await Promise.all([next === 1 ? loadChats() : null, loadCount()]);
        if (tab === 'settings') await setupSettings();
      },
      setBridge,
      setCount(value) { chatCount = value; drawChats(); },
      setExportResult: announceExport,
      accountChanged() {
        clearAccount();
        if (shown && ['chats', 'characters'].includes(active)) {
          loadChats();
          loadCurrent();
          if (active === 'chats') loadCount();
        }
      },
      dispose: releasePortraits,
    };
  },
};
