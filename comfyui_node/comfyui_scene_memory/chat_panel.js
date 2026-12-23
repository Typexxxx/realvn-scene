(() => {
  // Kept until the server answers, so a lost reply or a reload cannot render the same message twice.
  const pendingKey = 'sceneMemoryChatPending';
  const stored = () => JSON.parse(localStorage.getItem(pendingKey) || 'null');
  // Unfinished renders, so a reload can pick them up again.
  const renderKey = 'sceneMemoryChatRenders';
  const rendering = () => JSON.parse(localStorage.getItem(renderKey) || '[]');
  const keep = identities => localStorage.setItem(renderKey, JSON.stringify(identities));
  const finished = identity => keep(rendering().filter(other => other !== identity));

  function say(who, text) {
    const line = document.createElement('p');
    line.textContent = who + ': ' + text;
    field('chatLog').append(line);
    return line;
  }

  async function showImage(identity, line, modelB) {
    const again = text => {
      line.textContent = 'Writer: ' + text;
      setTimeout(() => showImage(identity, line, modelB), 2000);
    };
    let result;
    try { result = await read('recipes/' + identity + '/render'); }
    catch (error) {
      if (!(error.status >= 400 && error.status < 500)) return again(error.message + ' · Still checking…');
      finished(identity);
      line.textContent = 'Writer: ' + error.message;
      return;
    }
    if (result.state === 'queued') return again('Waiting in the queue…');
    if (result.state === 'rendering') return again('Generating…');
    finished(identity);
    line.textContent = result.state === 'complete' ? 'Writer: Here is your image.'
      : 'Writer: No image was saved. Check the ComfyUI history.';
    for (const file of result.images || []) {
      const parts = file.replaceAll('\\', '/').split('/');
      const name = parts.pop();
      const image = document.createElement('img');
      image.src = '/view?' + new URLSearchParams({filename:name, subfolder:parts.join('/'), type:'output'});
      image.alt = 'Generated image';
      image.style = 'max-width:100%';
      line.after(image);
      if (window.SceneMemoryRating) window.SceneMemoryRating.mount(field('chatLog'), {image_name: name, subfolder: parts.join('/'), recipe_id: identity, model_b: modelB});
    }
  }

  async function send() {
    let pending = stored();
    if (!pending) {
      const idea = field('chatInput').value.trim();
      if (!idea) return;
      const selection = await window.sceneMemoryWriterSelection();
      // Another tab may have sent while the selection was loading.
      pending = stored();
      if (!pending) {
        const bytes = crypto.getRandomValues(new Uint8Array(16));
        pending = {idea, request_id:[...bytes].map(value => value.toString(16).padStart(2, '0')).join('')};
        if (selection) pending.render_selection = selection;
        localStorage.setItem(pendingKey, JSON.stringify(pending));
        field('chatInput').value = '';
      }
    }
    const answered = () => { if (stored()?.request_id === pending.request_id) localStorage.removeItem(pendingKey); };
    say('You', pending.idea);
    const line = say('Writer', 'Writing the prompt…');
    try {
      const result = await read('make', pending);
      answered();
      keep([...rendering().filter(other => other !== result.recipe_id), result.recipe_id]);
      const tier = result.tier ? ' (' + result.tier + ')' : '';
      const why = result.reason ? ' — chosen because ' + result.reason : '';
      line.textContent = 'Writer: ' + result.checkpoint + tier + why + '\n' + result.prompt;
      await showImage(result.recipe_id, say('Writer', 'Waiting in the queue…'), result.second_model);
    } catch (error) {
      if (error.status >= 400 && error.status < 500) {
        answered();
        field('chatInput').value ||= pending.idea;
        line.textContent = 'Writer: ' + error.message;
      } else {
        line.textContent = 'Writer: ' + error.message +
          ' · Press Make image to check on it; it will not be rendered twice. Discard drops it.';
      }
    }
  }

  field('chatSend').onclick = async () => {
    field('chatSend').disabled = true;
    try { await send(); }
    catch (error) { say('Writer', error.message); }
    finally { field('chatSend').disabled = false; }
  };
  field('chatDiscard').onclick = () => {
    localStorage.removeItem(pendingKey);
    say('Writer', 'Dropped the unconfirmed request.');
  };
  for (const identity of rendering()) showImage(identity, say('Writer', 'Checking your last image…'));
  if (localStorage.getItem(pendingKey)) {
    say('Writer', 'Your last request was not confirmed. Press Make image to check on it.');
  }
})();
