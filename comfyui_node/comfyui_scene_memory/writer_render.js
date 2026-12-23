(() => {
  const selected = new Map();
  let adapters = [], renderTimer, adapterRequest, testedProfile;
  const storageKey = 'sceneMemoryLastTestRender';
  const pendingKey = 'sceneMemoryUnconfirmedRender';
  let models, loading, currentProfile;
  const inputs = {sampler:'writerSampler',scheduler:'writerScheduler',steps:'writerSteps',
                  cfg:'writerCfg',width:'writerWidth',height:'writerHeight'};

  function setOptions(id, values) {
    field(id).replaceChildren(...values.map(([title,value]) => new Option(title,value)));
  }

  function findModel() {
    return models.assets.find(asset => String(asset.id) === field('writerPrimary').value);
  }

  function showStatus(message) {
    field('writerProfileStatus').textContent = message;
  }

  function updateModel(useSaved = true) {
    const selectedModel = findModel();
    const auto = field('writerPrimary').value === 'auto';
    const included = auto || selectedModel?.installed;
    const saved = useSaved && models.profiles.find(profile => profile.enabled && profile.preferred && profile.checkpoint_id === selectedModel?.id);
    const family = saved?.family || selectedModel?.family;
    const available = models.families.includes(family);
    field('writerLoaderFamily').value = available ? family : '';
    const encoder = family === 'Anima' ? 'anima' : family === 'Krea 2' ? 'krea2' : '';
    const vae = family === 'General still' ? 'sd4' : 'wan16';
    field('writerEncoder').value = saved?.components.text_encoders || models.assets.find(asset => asset.component === encoder)?.name || '';
    field('writerVae').value = saved?.components.vae || models.assets.find(asset => asset.component === vae && asset.name === 'qwen_image_vae.safetensors')?.name ||
      models.assets.find(asset => asset.component === vae)?.name || '';
    for (const [key,id] of Object.entries(inputs)) {
      const defaults = {sampler:'euler',scheduler:'simple',steps:20,cfg:4,width:832,height:1216};
      field(id).value = saved?.settings[key] ?? defaults[key];
    }
    currentProfile = saved || null;
    for (const id of ['writerLoaderFamily','writerEncoder','writerVae',...Object.values(inputs),'saveWriterProfile']) {
      field(id).disabled = auto || !included;
    }
    if (available && !auto) field('profile').value = family;
    showStatus(auto ? 'AI chooses an installed compatible model for the selected prompt family.'
      : selectedModel?.reason || (saved?.validated ? 'Validated' : 'Unvalidated'));
  }

  async function loadModels(refreshInventory = false, preserve = false) {
    const value = field('writerPrimary').value;
    if (refreshInventory) await read('inventory/refresh', {});
    models = await read('model-catalog');
    const primary = models.assets.filter(asset => ['checkpoints','diffusion_models'].includes(asset.category));
    setOptions('writerPrimary', [['AI chooses a compatible model','auto'], ...primary.map((asset,index) => [
      (asset.id ? '#' + asset.id + ' · ' : '') + asset.name + ' · ' + (asset.family || 'Unavailable') +
      (asset.category === 'diffusion_models' ? ' · diffusion' : ' · checkpoint'), asset.id ?? 'unavailable-'+index])]);
    setOptions('writerLoaderFamily', [['Choose a loader family',''],...models.families.map(name=>[name,name])]);
    for (const [id,category] of [['writerEncoder','text_encoders'],['writerVae','vae']]) {
      setOptions(id,[['Embedded component when supported',''],...models.assets.filter(asset => asset.category===category).map(asset => [
        asset.name + (asset.installed ? '' : ' · unavailable'),asset.name])]);
    }
    setOptions('writerSampler', models.samplers.map(name=>[name,name]));
    setOptions('writerScheduler', models.schedulers.map(name=>[name,name]));
    const preferred = primary.find(asset => asset.category === 'checkpoints' && asset.family === 'Anima')
      || primary.find(asset => models.families.includes(asset.family));
    const remembered = preserve ? value : localStorage.getItem('sceneMemoryWriterModel');
    const valid = [...field('writerPrimary').options].some(option => option.value === remembered);
    field('writerPrimary').value = valid ? remembered : String(preferred?.id || 'auto');
    updateModel();
  }

  async function saveWriterProfile() {
    await loading;
    const model = findModel();
    if (!model) throw new Error('Choose an installed checkpoint or diffusion model.');
    const family = field('writerLoaderFamily').value;
    const settings = {};
    for (const [key,id] of Object.entries(inputs)) {
      settings[key] = field(id).type === 'number' ? Number(field(id).value) : field(id).value;
    }
    const value = await read('model-profiles',{checkpoint_id:model.id,family,settings,
      vae:field('writerVae').value,text_encoders:field('writerEncoder').value});
    currentProfile = value;
    field('profile').value = value.family;
    localStorage.setItem('sceneMemoryWriterModel', String(model.id));
    models.profiles = [value, ...models.profiles.filter(item => item.checkpoint_id !== model.id)];
    showStatus(value.validated ? 'Validated' : 'Unvalidated · Generate test image to validate this revision.');
    return value;
  }

  field('writerPrimary').onchange = () => {
    updateModel();
    localStorage.setItem('sceneMemoryWriterModel', field('writerPrimary').value);
  };
  field('writerLoaderFamily').onchange = () => {
    if (field('writerLoaderFamily').value) field('profile').value = field('writerLoaderFamily').value;
    showStatus('Unvalidated settings');
  };
  for (const id of ['writerVae','writerEncoder',...Object.values(inputs)]) {
    field(id).onchange = () => showStatus('Unsaved settings');
  }
  field('saveWriterProfile').onclick = async () => {
    try { await saveWriterProfile(); } catch (error) { showStatus(error.message); }
  };
  field('refreshWriterInventory').onclick = () => {
    loading = loadModels(true,true);
    loading.catch(error => showStatus(error.message));
  };
  loading = loadModels();
  loading.catch(error => showStatus(error.message));
  window.sceneMemoryWriterSelection = async () => {
    // Text only: no loader template exists, and saving a model here would change the family.
    if (['MOSS-Image','Wan 2.2','Other video'].includes(field('profile').value)) return null;
    await loading;
    return field('writerPrimary').value === 'auto'
      ? {writer_auto:true} : {writer_profile:(await saveWriterProfile()).id};
  };

  async function loadAdapters(refresh = false) {
    field('adapterStatus').textContent = 'Loading local LoRAs…';
    try {
      let inventory = await read('inventory');
      if (refresh || !inventory.revision) {
        await read('inventory/refresh', {});
        inventory = await read('inventory');
      }
      adapters = inventory.files.filter(row => row.kind === 'lora' && row.file);
      showAdapters();
    } catch (error) {
      field('adapterStatus').textContent = error.message;
    }
  }

  function showAdapters() {
    const search = field('adapterSearch').value.trim().toLowerCase();
    const cards = field('adapterCards');
    const matches = adapters.filter(row => [row.name, row.file, row.base_model].join(' ').toLowerCase().includes(search));
    field('adapterStatus').textContent = matches.length + ' shown · ' + selected.size + ' selected';
    cards.replaceChildren();
    for (const row of matches) {
      const card = document.createElement('div');
      card.className = 'model-card';
      const cover = document.createElement('div');
      cover.className = 'model-cover';
      const media = window.sceneMemoryModelPreview(row);
      if (media) cover.append(media);
      const label = document.createElement('label');
      label.className = 'cover-caption';
      const check = document.createElement('input');
      check.type = 'checkbox';
      check.checked = selected.has(row.file);
      label.append(document.createTextNode(row.name || row.file), check);
      cover.append(label);
      const words = document.createElement('input');
      words.placeholder = 'Optional trigger selection';
      words.setAttribute('aria-label', 'Trigger words for ' + (row.name || row.file));
      words.value = selected.get(row.file) || '';
      words.disabled = !check.checked;
      const metadata = document.createElement('small');
      metadata.textContent = [row.base_model, Array.isArray(row.triggers) && row.triggers.length
        ? 'Trained words: ' + row.triggers.join(', ') : ''].filter(Boolean).join(' · ');
      check.onchange = () => {
        if (check.checked) {
          selected.set(row.file, words.value);
          field('manualAdapters').checked = true;
        } else selected.delete(row.file);
        words.disabled = !check.checked;
        field('adapterStatus').textContent = matches.length + ' shown · ' + selected.size + ' selected';
      };
      words.oninput = () => selected.set(row.file, words.value);
      card.append(cover, metadata, words);
      cards.append(card);
    }
  }
  field('adapterPicker').ontoggle = () => {
    if (field('adapterPicker').open && !adapterRequest) adapterRequest = loadAdapters();
  };
  field('adapterRefresh').onclick = async () => {
    field('adapterRefresh').disabled = true;
    adapterRequest = loadAdapters(true);
    await adapterRequest;
    field('adapterRefresh').disabled = false;
  };
  field('adapterSearch').oninput = showAdapters;

  function showRecipe(recipe) {
    testedProfile = recipe.profile_id;
    const stack = recipe.stack.map(item => item.file +
      (item.triggers.length ? '\n  Triggers: ' + item.triggers.join(', ') : '')).join('\n');
    field('recipeResult').textContent = recipe.profile_id + '\n' + (stack || 'No LoRAs selected.') +
      '\n\nFinal prompt\n' + recipe.positive;
    const feedback = field('adapterFeedback');
    feedback.replaceChildren();
    for (const item of recipe.stack) {
      const form = document.createElement('form');
      const name = document.createElement('strong');
      name.textContent = item.file;
      const label = document.createElement('label');
      label.textContent = 'How well did this LoRA fit? (1–10)';
      const rating = document.createElement('input');
      Object.assign(rating,{type:'number',min:'1',max:'10',required:true});
      rating.value = recipe.adapter_feedback?.[item.sha256]?.rating || '';
      label.append(rating);
      const noteLabel = document.createElement('label');
      noteLabel.textContent = 'What worked or what would you change?';
      const note = document.createElement('textarea');
      note.rows = 2;
      note.maxLength = 1500;
      note.value = recipe.adapter_feedback?.[item.sha256]?.note || '';
      noteLabel.append(note);
      const button = document.createElement('button');
      button.textContent = 'Save LoRA feedback';
      const result = document.createElement('p');
      result.setAttribute('role','status');
      form.onsubmit = async event => {
        event.preventDefault();
        button.disabled = true;
        try {
          await read('recipes/' + recipe.id + '/adapter-feedback', {file:item.file,rating:Number(rating.value),note:note.value});
          result.textContent = 'Saved for ' + recipe.profile_id + '.';
        } catch (error) { result.textContent = error.message; }
        finally { button.disabled = false; }
      };
      form.append(name, label, noteLabel, button, result);
      feedback.append(form);
    }
  }

  async function plan() {
    await loading;
    let profile;
    if (field('writerPrimary').value === 'auto') {
      if (!draftRenderProfile.startsWith('writer-')) throw new Error('Preview a draft so AI can select a Writer profile, or choose a model.');
      profile = draftRenderProfile;
    } else {
      profile = (await saveWriterProfile()).id;
    }
    const payload = {scene:field('draft').value, writer_profile:profile,
      mode:field('recipeMode').value,seed:Number(field('seed').value),max_loras:Number(field('recipeLimit').value),
      modality:'image'};
    if (draftId && payload.scene === draftOriginal.replace(/\r\n?/g, '\n')) {
      payload.scene = draftOriginal;
      payload.draft_id = draftId;
    }
    if (field('manualAdapters').checked) {
      payload.adapters = [...selected].map(([file, text]) => {
        const triggers = text.split(',').map(word => word.trim()).filter(Boolean);
        return triggers.length ? {file,triggers} : {file};
      });
    }
    const recipe = await read('plan-recipe', payload);
    showRecipe(recipe);
    return recipe;
  }

  async function watchRender(identity) {
    try {
      const result = await read('recipes/' + identity + '/render');
      const messages = {queued:'Waiting in the ComfyUI queue…',rendering:'ComfyUI is generating your test image…',
        complete:'Test image saved.',failed:'ComfyUI finished without a saved image. Check the ComfyUI history.',
        'not queued':localStorage.getItem(pendingKey) === identity
          ? 'Your last submit was not confirmed. Click Generate test image to send it again.'
          : 'This recipe has no queued render.'};
      // Any state but "not queued" shows the server has this render.
      if (result.state !== 'not queued' && localStorage.getItem(pendingKey) === identity) localStorage.removeItem(pendingKey);
      field('renderStatus').textContent = messages[result.state] || result.state;
      if (result.state === 'queued' || result.state === 'rendering') {
        renderTimer = setTimeout(() => watchRender(identity), 2000);
        return;
      }
      field('renderImages').replaceChildren();
      if (result.state === 'complete') {
        await loading;
        const latest = await read('model-catalog');
        models.profiles = latest.profiles;
        const tested = models.profiles.find(item => item.id === testedProfile);
        if (tested?.validated && (!currentProfile || currentProfile.id === tested.id)) showStatus('Validated by successful test render');
      }
      for (const file of result.images || []) {
        const parts = file.replaceAll('\\','/').split('/');
        const url = '/view?' + new URLSearchParams({filename:parts.pop(),subfolder:parts.join('/'),type:'output'});
        const link = document.createElement('a');
        link.href = url;
        link.target = '_blank';
        link.rel = 'noopener';
        const image = document.createElement('img');
        image.src = url;
        image.alt = 'ComfyUI test image';
        link.append(image);
        field('renderImages').append(link);
      }
    } catch (error) { field('renderStatus').textContent = error.message; }
    field('generateImage').disabled = false;
  }

  // The ID is stored before sending: the server ignores a repeat of the same ID.
  async function submitRender(identity) {
    localStorage.setItem(storageKey, identity);
    localStorage.setItem(pendingKey, identity);
    try { await read('recipes/' + identity + '/render', {}); }
    catch (error) {
      // An error reply means the server is done with it. After a 5xx, ask whether anything was queued.
      if (error.status && (error.status < 500
          || (await read('recipes/' + identity + '/render').catch(() => ({}))).state === 'not queued')) {
        localStorage.removeItem(pendingKey);
      }
      throw error;
    }
    localStorage.removeItem(pendingKey);
  }

  field('planRecipe').onclick = async () => {
    field('planRecipe').disabled = true;
    try { await plan(); }
    catch (error) { field('recipeResult').textContent = error.message; }
    finally { field('planRecipe').disabled = false; }
  };
  field('generateImage').onclick = async () => {
    clearTimeout(renderTimer);
    field('generateImage').disabled = true;
    field('renderImages').replaceChildren();
    const unconfirmed = localStorage.getItem(pendingKey);
    field('renderStatus').textContent = unconfirmed ? 'Checking your earlier submit…' : 'Planning your test render…';
    try {
      const identity = unconfirmed || (await plan()).id;
      await submitRender(identity);
      if (unconfirmed) showRecipe(await read('recipes/' + identity));
      await watchRender(identity);
    } catch (error) {
      field('renderStatus').textContent = error.status || !localStorage.getItem(pendingKey) ? error.message
        : error.message + ' · Click Generate test image to check; it will not be queued twice.';
      field('generateImage').disabled = false;
    }
  };
  const prior = localStorage.getItem(storageKey);
  if (/^[a-f0-9]{32}$/.test(prior || '')) {
    field('generateImage').disabled = true;
    read('recipes/' + prior).then(recipe => {
      showRecipe(recipe);
      return watchRender(prior);
    }).catch(() => { field('generateImage').disabled = false; });
  }
})();
