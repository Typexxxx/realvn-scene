'use strict';

const smFrame = (() => {
  const seal = document.getElementById('seal'), hub = document.getElementById('hub');
  const handlers = new Map(), pending = new Map();
  let port, tabId, serial = 0, attached = false, viewport = {width: 380, height: 520};
  let watching = false;
  let restored = false;
  const windowActions = [];
  let selectionAccess = Promise.resolve();
  const library = import('./library.js').then(() => smLibrary.createAccount(
    (...args) => call(...args), progress => handlers.get('chat-count')?.(progress),
  ));
  const request = smTransport;
  const bridge = smBridge.create(request, data => handlers.get('bridge-status')?.(data));

  const send = (message) => port?.postMessage(message);
  function call(op, ...args) {
    if (!attached) return Promise.reject(new Error('Janitor page unavailable'));
    return new Promise((resolve, reject) => {
      const id = ++serial;
      pending.set(id, {resolve, reject});
      send({type: 'call', id, op, args});
    });
  }

  async function selection(action, value) {
    const key = 'smSelection:' + tabId;
    if (action === 'save') {
      await chrome.storage.session.set({[key]: value});
      return value;
    }
    const stored = (await chrome.storage.session.get(key))[key];
    if (action === 'peek') return stored;
    if (action === 'take' && stored?.nonce === value) {
      await chrome.storage.session.remove(key);
      return stored;
    }
    return null;
  }

  async function bundles() {
    const response = await request({kind: 'bridge', method: 'GET', path: '/v1/export'});
    if (response.status !== 200) throw Object.assign(new Error('Bridge HTTP ' + response.status), {status: response.status});
    return JSON.parse(response.text).exports;
  }
  const shell = smWindow.create({
    root: hub, seal,
    place: bounds => send({type: 'bounds', ...bounds}),
    save: smWindow => chrome.storage.local.set({smWindow}).catch(console.warn),
    change: state => {
      const watch = !state.collapsed && ['bridge', 'pictures'].includes(state.tab);
      if (watch !== watching) {
        watching = watch;
        if (watch) bridge.start();
        else bridge.stop();
      }
      handlers.get('window-change')?.(state);
    },
  });

  async function messageReceived(message) {
    if (message.type === 'request') {
      try { send({type: 'response', id: message.id, value: await request(message.request)}); }
      catch (error) { send({type: 'response', id: message.id, error: error.message}); }
    } else if (message.type === 'selection') {
      const next = selectionAccess.then(() => selection(message.action, message.value));
      selectionAccess = next.catch(() => {});
      try { send({type: 'selection-reply', id: message.id, value: await next}); }
      catch (error) { send({type: 'selection-reply', id: message.id, error: error.message}); }
    } else if (message.type === 'attached') {
      attached = true;
      viewport = message;
      if (!message.chub) {
        const saved = await chrome.storage.local.get('smWindow');
        shell.restore(saved.smWindow, viewport, message.open);
        restored = true;
        for (const action of windowActions.splice(0)) action();
      }
    } else if (message.type === 'viewport') {
      viewport = message;
      shell.fit(viewport);
    } else if (message.type === 'open' || message.type === 'toggle') {
      const action = () => message.type === 'open' ? shell.open() : shell.toggle();
      if (restored) action();
      else windowActions.push(action);
    } else if (message.type === 'reply') {
      const call = pending.get(message.id);
      if (!call) return;
      pending.delete(message.id);
      if (message.error) call.reject(Object.assign(new Error(message.error), {status: message.status}));
      else call.resolve(message.value);
    } else if (message.type === 'notice') {
      if (message.op === 'account-changed') (await library).reset();
      handlers.get(message.op)?.(message.value);
    }
  }
  return {
    request,
    shell,
    bridge,
    bundles,
    library,
    on(op, handler) { handlers.set(op, handler); },
    call,
    async start() {
      const identity = await chrome.runtime.sendMessage({type: 'sm-frame'});
      if (!identity) return;
      tabId = identity.id;
      port = chrome.tabs.connect(tabId, {name: 'scene-memory-frame', frameId: 0});
      port.onMessage.addListener(messageReceived);
      port.onDisconnect.addListener(() => {
        bridge.stop();
        handlers.get('dispose')?.();
        attached = false;
        port = null;
        for (const call of pending.values()) call.reject(new Error('Janitor page closed'));
        pending.clear();
      });
    },
  };
})();
const panels = smPanels.create({
  account: smFrame.library,
  bundles: smFrame.bundles,
  call: smFrame.call,
  request: smFrame.request,
  bridge: smFrame.bridge,
  shell: smFrame.shell,
  storage: chrome.storage.local,
  permissions: chrome.permissions,
  icons: chrome.runtime.getURL('icons.svg'),
});
smFrame.on('window-change', panels.change);
smFrame.on('bridge-status', panels.setBridge);
smFrame.on('chat-count', panels.setCount);
smFrame.on('export-result', panels.setExportResult);
smFrame.on('export-complete', panels.setExportResult);
smFrame.on('account-changed', panels.accountChanged);
smFrame.on('dispose', panels.dispose);
smFrame.start().catch(console.warn);
