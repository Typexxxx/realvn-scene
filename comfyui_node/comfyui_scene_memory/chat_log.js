(() => {
  // Dev view: what the writer picked for each chat picture. Text only (textContent), cards keep their open state.
  const box = document.getElementById('chatLogDev');
  const status = document.getElementById('chatLogDevStatus');
  if (!box) return;
  const cards = new Map();

  function make(tag, text, parent) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (parent) parent.append(node);
    return node;
  }

  function imageUrl(file) {
    const parts = file.replaceAll('\\', '/').split('/');
    const name = parts.pop();
    return '/view?' + new URLSearchParams({filename: name, subfolder: parts.join('/'), type: 'output'});
  }

  function fill(card, entry) {
    const keepExcluded = card.querySelector('.excluded')?.open;
    const body = card.querySelector('.body');
    body.replaceChildren();
    const state = entry.render?.state || 'unknown';
    make('p', 'Render: ' + state, body);
    for (const file of entry.render?.images || []) {
      const image = make('img', undefined, body);
      image.src = imageUrl(file);
      image.alt = 'Generated image';
      image.style = 'max-width:200px;max-height:260px;margin:.2rem .4rem .2rem 0';
    }
    make('p', 'Checkpoint: ' + entry.checkpoint + ' (seed ' + entry.seed + ')', body);
    make('p', 'Why: ' + [entry.reason, entry.recipe_reason].filter(Boolean).join(' / '), body);
    const table = make('table', undefined, body);
    const head = make('tr', undefined, table);
    for (const name of ['LoRA', 'Strength', 'Why (words)', 'Score', 'Stage']) make('th', name, head);
    for (const lora of entry.loras) {
      const row = make('tr', undefined, table);
      for (const cell of [lora.file, lora.strength, (lora.why || []).join(', '), lora.score, lora.stage]) make('td', String(cell ?? ''), row);
    }
    if (!entry.loras.length) make('p', 'No LoRAs.', body);
    const excluded = make('details', undefined, body);
    excluded.className = 'excluded';
    excluded.open = Boolean(keepExcluded);
    make('summary', 'Excluded LoRAs (' + entry.excluded.length + ')', excluded);
    for (const row of entry.excluded) make('p', row.file + ': ' + row.reason, excluded);
    make('p', 'Idea', body).style = 'font-weight:600';
    make('pre', entry.idea || '(not saved for this older request)', body);
    make('p', 'Prompt', body).style = 'font-weight:600';
    make('pre', entry.positive, body);
    make('p', 'Negative: ' + entry.negative, body);
    make('p', 'Settings: ' + JSON.stringify(entry.settings), body);
  }

  async function refresh() {
    if (document.hidden) return;
    try {
      const reply = await fetch('/scene-memory/writer/chat-log?limit=20');
      if (!reply.ok) throw new Error('HTTP ' + reply.status);
      const {entries} = await reply.json();
      status.textContent = entries.length ? '' : 'No chat renders yet.';
      entries.forEach((entry, index) => {
        let card = cards.get(entry.id);
        if (!card) {
          card = make('details');
          card.open = index === 0;
          make('summary', '', card);
          make('div', undefined, card).className = 'body';
          cards.set(entry.id, card);
        }
        const signature = JSON.stringify(entry);
        if (card.dataset.signature !== signature) {
          card.dataset.signature = signature;
          card.querySelector('summary').textContent = entry.created.replace('T', ' ') + ' · ' + (entry.idea || entry.positive).slice(0, 80);
          fill(card, entry);
        }
        if (box.children[index] !== card) box.insertBefore(card, box.children[index] || null);
      });
      for (const [id, card] of cards) if (!entries.some(entry => entry.id === id)) { card.remove(); cards.delete(id); }
    } catch (error) {
      status.textContent = 'Could not load the chat log: ' + error.message;
    }
  }

  refresh();
  setInterval(refresh, 5000);
  document.addEventListener('visibilitychange', refresh);
})();
