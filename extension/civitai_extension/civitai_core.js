'use strict';

// Civitai badge logic shared by the content script and the worker: no DOM, no chrome.* calls.
(() => {
  const BASES = [['Anima', /anima(?!g|l|t)/i], ['Krea', /krea/i], ['MOSS', /moss/i]];
  const LORA_TYPE = /lora|lycoris|locon|dora/i;
  const CHECKPOINT_TYPE = /checkpoint|diffusionmodel|^model$/i;

  const imageId = (href) => {
    try {
      const url = new URL(href, 'https://civitai.com/');
      if (!/^(www\.)?civitai\.(com|red|green)$/.test(url.hostname)) return null;
      return /^\/images\/(\d{1,12})\/?$/.exec(url.pathname)?.[1] ?? null;
    } catch { return null; }
  };

  const present = (value) => value !== undefined && value !== null && value !== '';
  const norm = (value) => String(value ?? '').toLowerCase().replace(/\.[a-z]{3,11}$/, '').replace(/[^a-z0-9]/g, '');
  const prefix = (hash) => { const h = String(hash ?? '').toLowerCase(); return /^[0-9a-f]{8,64}$/.test(h) ? h.slice(0, 10) : ''; };
  const family = (text) => BASES.find(([, pattern]) => pattern.test(String(text ?? '')))?.[0] ?? null;

  function readResources(item, meta) {
    const loras = [], checkpoints = [];
    const add = (list, {version, hash, name}) => {
      const entry = {v: present(version) ? String(version) : '', h: prefix(hash), n: norm(name)};
      const same = list.find(e => (entry.v && e.v === entry.v) || (entry.h && e.h === entry.h) || (entry.n && e.n === entry.n));
      if (same) { same.v ||= entry.v; same.h ||= entry.h; same.n ||= entry.n; } else list.push(entry);
    };
    for (const r of Array.isArray(meta.civitaiResources) ? meta.civitaiResources : []) {
      const target = LORA_TYPE.test(r?.type) ? loras : CHECKPOINT_TYPE.test(r?.type) ? checkpoints : null;
      if (target) add(target, {version: r.modelVersionId});
    }
    for (const r of Array.isArray(meta.resources) ? meta.resources : []) {
      const target = LORA_TYPE.test(r?.type) ? loras : CHECKPOINT_TYPE.test(r?.type) ? checkpoints : null;
      if (target) add(target, {version: r.modelVersionId, hash: r.hash, name: r.name});
    }
    const hashes = meta.hashes && typeof meta.hashes === 'object' ? meta.hashes : {};
    for (const [key, hash] of Object.entries(hashes)) {
      if (/^lora:/i.test(key)) add(loras, {hash, name: key.slice(5)});
      else if (key === 'model') add(checkpoints, {hash, name: meta.Model});
    }
    for (const key of Object.keys(meta)) {
      const slot = /^lora_(\d+) hash$/i.exec(key);
      if (slot) add(loras, {hash: meta[key], name: meta[`Lora_${slot[1]} name`]});
    }
    if (present(meta['Model hash'])) add(checkpoints, {hash: meta['Model hash'], name: meta.Model});
    return {loras, checkpoints};
  }

  function summarize(item) {
    const raw = item?.meta && typeof item.meta === 'object' ? item.meta : {};
    const meta = raw.meta && typeof raw.meta === 'object' ? raw.meta : raw;
    const {loras, checkpoints} = readResources(item ?? {}, meta);
    const name = present(item?.baseModel) ? String(item.baseModel) : null;
    const prompt = typeof meta.prompt === 'string' && meta.prompt.trim() !== '';
    const sampling = present(meta.sampler) && present(meta.steps) && present(meta.cfgScale);
    const checkpoint = checkpoints.length > 0 || present(meta.Model);
    const total = loras.length;
    return {
      prompt, meta: sampling, checkpoint, loras: {total},
      base: {name, ok: Boolean(family(name))},
      usable: prompt && sampling && checkpoint && total > 0,
    };
  }

  // image.getGenerationData payload -> the item shape summarize() reads; null when it carries no facts.
  function fromGeneration(gen) {
    const list = Array.isArray(gen?.resources) ? gen.resources.filter(r => r && typeof r === 'object') : [];
    const meta = gen?.meta && typeof gen.meta === 'object' ? gen.meta : {};
    if (!list.length && !present(meta.prompt)) return null;
    const resources = list.map(r => ({type: r.modelType, modelVersionId: r.modelVersionId ?? r.versionId, name: r.modelName ?? r.name}));
    const ckpt = list.find(r => CHECKPOINT_TYPE.test(r.modelType) && present(r.baseModel));
    return {baseModel: ckpt?.baseModel ?? null, meta: {...meta, resources: [...resources, ...(Array.isArray(meta.resources) ? meta.resources : [])]}};
  }

  function createLookup({fetchItem, max = 4}) {
    const done = new Map();
    const waiting = [];
    let running = 0;

    const pump = () => {
      while (running < max && waiting.length) {
        const job = waiting.shift();
        running++;
        job.run().then(job.resolve, job.reject).finally(() => { running--; pump(); });
      }
    };
    const limited = (run) => new Promise((resolve, reject) => { waiting.push({run, resolve, reject}); pump(); });

    function info(id) {
      if (!done.has(id)) {
        const job = limited(() => fetchItem(id)).then(summarize);
        done.set(id, job);
        job.catch(() => done.delete(id));
      }
      return done.get(id);
    }
    return {info};
  }

  globalThis.smCivitai = {imageId, summarize, fromGeneration, createLookup};
})();
