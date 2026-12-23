'use strict';

(() => {
  if (globalThis.smPlatform) return;
  const resizeEvent = 'resize';
  const defaults = {tunnel: '', key: '', mode: 'vn'};
  const settings = {...defaults};
  const frameURL = chrome.runtime.getURL('frame.html');
  const chub = location.hostname === 'chub.ai';
  const callbacks = new Set(), cleanup = new Set(), handlers = new Map();
  const pending = new Map();
  let frame, channel, resolveConnection, rejectConnection, disposed = false, wantsOpen = false;
  const connected = new Promise((resolve, reject) => {
    resolveConnection = resolve;
    rejectConnection = reject;
  });
  // A page may leave before it makes any requests.
  connected.catch(() => {});
  let serial = 0;

  const send = (message) => { if (channel) channel.postMessage(message); };
  const viewport = () => send({type: 'viewport', width: innerWidth, height: innerHeight});
  const toggle = () => {
    if (channel) send({type: 'toggle'});
    else wantsOpen = !wantsOpen;
  };
  const storageChanged = (changes, area) => {
    if (area !== 'local' || !changes.smSettings) return;
    Object.assign(settings, defaults, changes.smSettings.newValue);
    for (const callback of callbacks) callback(settings);
  };
  const toolbar = (message, sender, respond) => {
    if (!chub && message.type === 'sm-toggle') { toggle(); respond(true); }
  };
  const dispose = () => {
    if (disposed) return;
    disposed = true;
    const error = new Error('Janitor page closed');
    rejectConnection(error);
    for (const request of pending.values()) request.reject(error);
    pending.clear();
    for (const callback of cleanup) callback();
    channel?.disconnect();
    frame?.remove();
    removeEventListener(resizeEvent, viewport);
    chrome.storage.onChanged.removeListener(storageChanged);
    chrome.runtime.onConnect.removeListener(bind);
    chrome.runtime.onMessage.removeListener(toolbar);
  };

  function bind(port) {
    if (disposed || channel || port.name !== 'scene-memory-frame' || port.sender?.url !== frameURL) return;
    channel = port;
    port.onMessage.addListener(async (message) => {
      if (message.type === 'response') {
        const request = pending.get(message.id);
        if (!request) return;
        pending.delete(message.id);
        if (message.error) request.reject(new Error(message.error));
        else request.resolve(message.value);
      } else if (message.type === 'bounds' && !chub) {
        for (const key of ['left', 'top', 'width', 'height']) {
          frame.style[key] = message[key] + 'px';
        }
        frame.style.right = 'auto';
        frame.style.clipPath = message.collapsed ? 'circle(50%)' : 'none';
        if (message.focus && document.activeElement !== frame) frame.focus({preventScroll: true});
      } else if (message.type === 'call') {
        try {
          const handler = handlers.get(message.op);
          if (!handler) throw new Error('Operation unavailable on this page');
          send({type: 'reply', id: message.id, value: await handler(...message.args)});
        } catch (error) { send({type: 'reply', id: message.id, error: error.message, status: error.status}); }
      } else if (message.type === 'selection-reply') {
        const request = pending.get(message.id);
        if (!request) return;
        pending.delete(message.id);
        if (message.error) request.reject(new Error(message.error));
        else request.resolve(message.value);
      }
    });
    port.onDisconnect.addListener(dispose);
    send({type: 'attached', chub, open: wantsOpen, width: innerWidth, height: innerHeight});
    resolveConnection();
  }

  const ready = chrome.storage.local.get('smSettings').then(({smSettings}) => {
    Object.assign(settings, smSettings);
    frame = document.createElement('iframe');
    frame.title = 'REALVN Scene backstage';
    frame.style.cssText = 'position:fixed;z-index:2147483647;top:8px;right:8px;width:44px;height:44px;border:0;background:transparent;clip-path:circle(50%)';
    frame.src = frameURL;
    if (chub) frame.style.display = 'none';
    document.body.append(frame);
    if (!chub) chrome.runtime.sendMessage({type: 'sm-ready'}).then(message => {
      if (message?.open) {
        if (channel) send({type: 'open'});
        else wantsOpen = true;
      }
    }).catch(console.warn);
  });
  chrome.runtime.onConnect.addListener(bind);
  chrome.runtime.onMessage.addListener(toolbar);
  chrome.storage.onChanged.addListener(storageChanged);
  addEventListener(resizeEvent, viewport);
  addEventListener('pagehide', event => { if (!event.persisted) dispose(); });

  globalThis.smPlatform = {
    start(callback) { ready.then(() => { if (!disposed) callback(); }).catch(console.warn); },
    settings,
    onSettings(callback) { callbacks.add(callback); },
    onDispose(callback) { cleanup.add(callback); },
    on(op, handler) { handlers.set(op, handler); },
    emit(op, value) { send({type: 'notice', op, value}); },
    async selection(action, value) {
      await connected;
      if (disposed) throw new Error('Janitor page closed');
      return new Promise((resolve, reject) => {
        const id = ++serial;
        pending.set(id, {resolve, reject});
        try { send({type: 'selection', id, action, value}); }
        catch (error) { pending.delete(id); reject(error); }
      });
    },
    async request(request) {
      await connected;
      if (disposed) throw new Error('Janitor page closed');
      const id = ++serial;
      const data = {...request};
      if (request.card) {
        const bytes = new Uint8Array(await request.card.arrayBuffer()), chunks = [];
        for (let i = 0; i < bytes.length; i += 0x8000) {
          chunks.push(btoa(String.fromCharCode(...bytes.subarray(i, i + 0x8000))));
        }
        data.card = {chunks, name: request.card.name, type: request.card.type};
      }
      return new Promise((resolve, reject) => {
        pending.set(id, {resolve, reject});
        try { send({type: 'request', id, request: data}); }
        catch (error) { pending.delete(id); reject(error); }
      });
    },
  };
})();
