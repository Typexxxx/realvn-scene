'use strict';

// The extension-origin frame stays alive while backstage is collapsed.
const smTransport = (() => {
  const localBridge = 'http://127.0.0.1:8790';
  const frameOrigin = chrome.runtime.getURL('').replace(/\/$/, '');

  function mediaURL(value) {
    const url = new URL(value);
    if (url.protocol !== 'https:' ||
        !(url.hostname === 'janitorai.com' || url.hostname.endsWith('.janitorai.com') ||
          url.hostname === 'avatars.charhub.io')) throw new Error('Unsupported image address');
    return url.href;
  }
  function decodeChunks(chunks) {
    return chunks.map(chunk => Uint8Array.from(atob(chunk), char => char.charCodeAt(0)));
  }
  function encodeChunks(buffer) {
    const bytes = new Uint8Array(buffer);
    const chunks = [];
    for (let i = 0; i < bytes.length; i += 0x8000) {
      chunks.push(btoa(String.fromCharCode(...bytes.subarray(i, i + 0x8000))));
    }
    return chunks;
  }
  async function requestOptions(request) {
    if (request.kind === 'media') {
      return [mediaURL(request.url), {method: 'GET', credentials: 'omit'}, true];
    }
    if (request.kind !== 'bridge') throw new Error('Unknown request');
    const {smSettings = {}} = await chrome.storage.local.get('smSettings');
    const base = smSettings.tunnel || localBridge;
    const url = new URL(request.path, base);
    if (url.origin !== base || !url.pathname.startsWith('/v1/')) throw new Error('Unsupported bridge route');
    const headers = new Headers({Authorization: 'Bearer ' + (smSettings.key || '')});
    let body;
    if (request.card) {
      const card = request.card;
      body = new FormData();
      body.append('card', new Blob(decodeChunks(card.chunks), {type: card.type}), card.name);
    } else if (request.body !== undefined) {
      body = request.body;
      headers.set('Content-Type', 'application/json');
    }
    return [url.href, {method: request.method, headers, credentials: 'omit', body}, request.binary];
  }
  return async function requestFromFrame(request) {
    const [url, options, binary] = await requestOptions(request);
    const signal = AbortSignal.timeout(request.timeout || 60000);
    try {
      const response = await fetch(url, {...options, signal, redirect: 'error'});
      const mime = response.headers.get('Content-Type') || '';
      const result = {status: response.status, mime};
      if (binary) result.chunks = encodeChunks(await response.arrayBuffer());
      else result.text = await response.text();
      return result;
    } catch {
      const reason = signal.aborted ? 'Request timed out' : 'Request failed';
      throw new Error(reason + ' from ' + frameOrigin + ' to ' + url);
    }
  };
})();
