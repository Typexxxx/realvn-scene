'use strict';

// Civitai gallery tiles: a small info strip per picture, filled in when the tile scrolls into view.
(() => {
  const link = (id) => `https://civitai.com/images/${id}`;
  const states = new WeakMap();

  const el = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const chip = (text, ok, title) => {
    const node = el('span', 'sm-cv-chip' + (ok === false ? ' sm-cv-no' : ''), text);
    if (title) node.title = title;
    return node;
  };
  const mark = (ok) => ok ? '✓' : '✗';

  function chips(summary) {
    const {prompt, meta, checkpoint, base, loras, usable} = summary;
    const baseChip = chip(`Base: ${base.name ?? 'unknown'}`, base.name ? true : false, 'Base model of the picture');
    if (base.ok) baseChip.classList.add('sm-cv-hot');
    return [
      chip(`Prompt ${mark(prompt)}`, prompt, 'The picture shares its prompt'),
      chip(`Metadata ${mark(meta)}`, meta, 'Sampler, steps and CFG are listed'),
      chip(`Checkpoint ${mark(checkpoint)}`, checkpoint, 'The checkpoint is named'),
      chip(loras.total ? `LoRAs: ${loras.total}` : 'LoRAs ✗', loras.total > 0, 'LoRAs listed by the picture'),
      baseChip,
      ...(usable ? [chip('Usable', true, 'Prompt, metadata, checkpoint and LoRA info are all present')] : []),
    ];
  }

  async function ask(message) {
    try { return await chrome.runtime.sendMessage(message) ?? {error: 'No answer from the extension.'}; }
    catch (error) { return {error: error.message}; }
  }

  function buildStrip(id, host) {
    const strip = el('div', 'sm-cv');
    strip.setAttribute('role', 'group');
    strip.setAttribute('aria-label', 'REALVN Scene: what this picture shares');
    const info = el('span', 'sm-cv-info');
    const status = el('span', 'sm-cv-chip sm-cv-status');
    status.setAttribute('role', 'status');
    const button = (act, label) => {
      const node = el('button', 'sm-cv-btn', label);
      node.type = 'button';
      node.dataset.act = act;
      return node;
    };
    const copy = button('copy', 'Copy link');
    const say = (text, bad) => { status.textContent = text; status.classList.toggle('sm-cv-no', Boolean(bad)); };
    let timer;
    copy.addEventListener('click', async () => {
      try { await navigator.clipboard.writeText(link(id)); say('Copied'); }
      catch { say('Copy failed', true); }
      clearTimeout(timer);
      timer = setTimeout(() => say(''), 2000);
    });
    strip.addEventListener('click', event => { event.preventDefault(); event.stopPropagation(); });
    strip.append(info, status, copy);
    host.append(strip);
    return {strip, info};
  }

  async function load(anchor, state) {
    const {id, info} = state;
    info.replaceChildren(chip('Checking'));
    const reply = await ask({type: 'sm-civitai-info', id});
    if (states.get(anchor) !== state) return;
    if (reply.error) {
      state.loaded = false;
      info.replaceChildren(chip('No data', false, reply.error));
      return;
    }
    info.replaceChildren(...chips(reply.summary));
    state.host.classList.toggle('sm-cv-full', reply.summary.usable);
  }

  const seen = new IntersectionObserver(entries => {
    for (const {target, isIntersecting} of entries) {
      const state = states.get(target);
      if (isIntersecting && state && !state.loaded) { state.loaded = true; load(target, state); }
    }
  }, {rootMargin: '200px'});

  function adopt(anchor) {
    const id = smCivitai.imageId(anchor.getAttribute('href'));
    const host = anchor.parentElement;
    if (!id || !host || !anchor.querySelector('img, video')) return;
    const old = states.get(anchor);
    if (old?.id === id) return;
    if (old) { old.strip.remove(); old.host.classList.remove('sm-cv-full'); }
    if (getComputedStyle(host).position === 'static') host.classList.add('sm-cv-anchor');
    const state = {id, host, loaded: false, ...buildStrip(id, host)};
    states.set(anchor, state);
    seen.observe(anchor);
  }

  let queued = false;
  function scan() {
    queued = false;
    for (const anchor of document.querySelectorAll('a[href*="/images/"]')) adopt(anchor);
  }
  new MutationObserver(() => { if (!queued) { queued = true; setTimeout(scan, 150); } })
    .observe(document.body, {childList: true, subtree: true});
  scan();
})();
