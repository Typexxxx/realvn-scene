'use strict';

// Worker side of the Civitai badges: public API lookups only.
(() => {
  // Generation data (checkpoint, LoRAs, meta) needs the signed-in session; any failure falls back to the public API.
  async function fetchGeneration(id) {
    try {
      const input = encodeURIComponent(JSON.stringify({json: {id: Number(id)}}));
      const response = await fetch(`https://civitai.com/api/trpc/image.getGenerationData?input=${input}`,
        {credentials: 'include', headers: {Accept: 'application/json'}});
      if (!response.ok) return null;
      return smCivitai.fromGeneration((await response.json())?.result?.data?.json);
    } catch { return null; }
  }

  async function fetchItem(id) {
    const generated = await fetchGeneration(id);
    if (generated) return generated;
    const response = await fetch(`https://civitai.com/api/v1/images?imageId=${id}&nsfw=X&withMeta=true`,
      {credentials: 'omit'});
    if (response.status === 429) throw new Error('Civitai is busy. Scroll again in a minute.');
    if (!response.ok) throw new Error(`Civitai answered HTTP ${response.status}.`);
    const item = (await response.json()).items?.find(i => String(i.id) === id);
    if (!item) throw new Error('Civitai has no public data for this picture.');
    return item;
  }

  const lookup = smCivitai.createLookup({fetchItem, max: 4});

  const handlers = {
    'sm-civitai-info': async (id) => ({summary: await lookup.info(id)}),
  };

  chrome.runtime.onMessage.addListener((message, sender, respond) => {
    const handle = handlers[message?.type];
    if (!handle) return;
    const run = /^\d{1,12}$/.test(message.id) ? handle(message.id) : Promise.reject(new Error('Not an image id.'));
    run.then(respond, error => respond({error: error.message}));
    return true;
  });
})();
