// REALVN Scene add-on for SillyTavern: settings panel (Settings + Setup tabs) and wiring. Off = stock ST.
import { createAddon } from './adapter.js';
import { createSceneCore } from './scene_core.js';
import { helpRows, importJanitorExport, loadJanitorExports, sendImportReceipt, setupRows } from './setup.js';

const NAME = 'scene-memory';
const DEFAULTS = { enabled: false, origin: 'http://127.0.0.1:8790', key: '', mode: 'chat' };
const getCtx = () => SillyTavern.getContext();

function el(tag, props = {}, ...kids) {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...kids);
  return e;
}

function init() {
  const ctx = getCtx();
  const settings = (ctx.extensionSettings[NAME] = Object.assign({}, DEFAULTS, ctx.extensionSettings[NAME]));
  const save = () => ctx.saveSettingsDebounced();
  const addon = createAddon({ getCtx, settings, makeCore: createSceneCore });

  const field = (label, input) => el('label', { className: 'sm-st-field' }, label + ' ', input);
  const enabled = el('input', { type: 'checkbox', checked: settings.enabled });
  const origin = el('input', { type: 'text', value: settings.origin });
  const key = el('input', { type: 'password', value: settings.key, autocomplete: 'off' });
  const mode = el('select', {}, el('option', { value: 'chat', textContent: 'Chat (picture as background)' }), el('option', { value: 'vn', textContent: 'VN (full-window visual novel)' }));
  mode.value = settings.mode;
  enabled.onchange = () => { settings.enabled = enabled.checked; save(); addon.apply(); };
  origin.onchange = () => { settings.origin = origin.value.trim().replace(/\/+$/, ''); save(); };
  key.onchange = () => { settings.key = key.value.trim(); save(); };
  mode.onchange = () => { addon.setMode(mode.value); save(); };
  const regen = el('button', { className: 'menu_button', textContent: 'Regenerate scene', onclick: () => addon.core && addon.core.regen() });

  const list = el('div');
  const check = async () => {
    list.replaceChildren(el('div', { textContent: 'Checking...' }));
    let proxy = { status: 0 };
    try {
      const r = await fetch(settings.origin + '/v1/scene/setup', { headers: { Authorization: 'Bearer ' + settings.key } });
      proxy = { status: r.status, json: r.status === 200 ? await r.json() : null };
    } catch { /* unreachable: status 0 */ }
    list.replaceChildren(...setupRows(proxy).map((r) => el('div', { className: 'sm-st-row ' + r.state },
      r.state !== 'have' && r.url ? el('a', { href: r.url, target: '_blank', rel: 'noopener', textContent: r.label }) : el('span', { textContent: r.label }),
      el('span', { textContent: { have: 'Have', missing: "Don't have", check: 'Check yourself' }[r.state] + ' - ' + r.note }))));
  };
  const exportsList = el('div');
  const importControls = new Map();
  const receiptQueue = () => settings.janitorImportReceipts || [];
  let receiptWrites = Promise.resolve();
  const flushReceipts = (bridge) => {
    receiptWrites = receiptWrites.then(async () => {
      for (const entry of receiptQueue().filter(item => item.origin === bridge.origin)) {
        try {
          await sendImportReceipt(bridge, entry.id, entry.receipt);
          settings.janitorImportReceipts = receiptQueue().filter(item => item !== entry);
          save();
          importControls.get(entry.id)?.receiptSent?.();
        } catch { /* Keep the receipt queued for the next refresh. */ }
      }
    });
    return receiptWrites;
  };
  const confirmImport = async (bridge, id, receipt) => {
    const entry = {origin: bridge.origin, id, receipt};
    settings.janitorImportReceipts = [...receiptQueue(), entry];
    save();
    await flushReceipts(bridge);
    return !receiptQueue().includes(entry);
  };
  const refreshExports = async () => {
    exportsList.replaceChildren(el('div', { textContent: 'Loading exports...' }));
    const bridge = { origin: settings.origin, key: settings.key };
    try {
      await flushReceipts(bridge);
      const bundles = await loadJanitorExports(bridge);
      const rows = bundles.map(bundle => {
        const count = (kind, label) => {
          const total = bundle.files.filter(file => file.kind === kind).length;
          return total + ' ' + label + (total === 1 ? '' : 's');
        };
        const details = [
          bundle.created.slice(0, 10),
          count('lorebook', 'lorebook'),
          count('sprite', 'sprite'),
          count('background', 'background'),
        ].join(' · ');
        if (!importControls.has(bundle.id)) {
          importControls.set(bundle.id, {
            status: el('div', { role: 'status' }),
            button: el('button', { className: 'menu_button', textContent: 'Import' }),
          });
        }
        const control = importControls.get(bundle.id);
        const { status, button } = control;
        control.receiptSent = () => {
          status.textContent = status.textContent.replace('. Import receipt pending. Check again to retry.', '');
        };
        button.onclick = async () => {
          button.disabled = true;
          status.textContent = 'Importing ' + bundle.name + '...';
          try {
            await importJanitorExport(bundle, bridge, getCtx(), text => { status.textContent = text; },
              receipt => confirmImport(bridge, bundle.id, receipt));
          } catch (error) {
            status.textContent = 'Could not import ' + bundle.name + ' (' + error.message + ')';
          } finally {
            button.disabled = false;
          }
        };
        return el('div', {},
          el('div', { className: 'sm-st-row' }, el('div', {}, el('strong', {}, bundle.name), el('div', {}, details)), button),
          status);
      });
      exportsList.replaceChildren(...(rows.length ? rows : [el('div', { textContent: 'No Janitor exports yet.' })]));
    } catch (error) {
      exportsList.replaceChildren(el('div', { textContent: 'Could not load Janitor exports (' + error.message + ')' }));
    }
  };
  const reloadSetup = () => Promise.all([check(), refreshExports()]);
  const settingsPane = el('div', { className: 'sm-st-pane' }, field('Enabled', enabled), field('Proxy address', origin), field('Proxy key', key), field('Mode', mode), regen);
  const helpList = el('div', {}, el('h4', {}, 'How to play'), ...helpRows(createSceneCore.help).map((r) => el('div', { className: 'sm-st-row' },
    el('span', { textContent: r.label }), el('span', { textContent: r.text }))));
  const setupPane = el('div', { className: 'sm-st-pane', hidden: true }, el('button', { className: 'menu_button', textContent: 'Check again', onclick: reloadSetup }), list, helpList, el('h4', {}, 'Janitor exports'), exportsList);
  const tab = (label, pane, other) => el('button', { className: 'menu_button', textContent: label, onclick: () => { pane.hidden = false; other.hidden = true; if (pane === setupPane) return reloadSetup(); } });
  const body = el('div', { className: 'inline-drawer-content' }, el('div', { className: 'sm-st-tabs' }, tab('Settings', settingsPane, setupPane), tab('Setup', setupPane, settingsPane)), settingsPane, setupPane);
  const drawer = el('div', { className: 'inline-drawer', id: 'scene_memory_settings' },
    el('div', { className: 'inline-drawer-toggle inline-drawer-header' }, el('b', { textContent: 'REALVN Scene' }), el('div', { className: 'inline-drawer-icon fa-solid fa-circle-chevron-down down' })),
    body);
  document.getElementById('extensions_settings2').append(drawer);
  addon.apply();
}

const ready = () => document.getElementById('extensions_settings2');
if (ready()) init(); else SillyTavern.getContext().eventSource.on(SillyTavern.getContext().eventTypes.APP_READY, init);
