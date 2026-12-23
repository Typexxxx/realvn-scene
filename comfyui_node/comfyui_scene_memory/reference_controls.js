/* Reference import controls. Imported content is displayed as text. */
(() => {
  const element = id => document.getElementById(id);
  const root = '/scene-memory/writer/';
  let batch = localStorage.getItem('sceneMemoryImportBatch') || '';
  let timer;
  let selectedReference = '';
  let references = [], installed = [], unresolved = [], inventoryRevision = null;
  let requirementsLoaded = false, requirementsRequest, inventoryView = 'installed', withoutMetadata = 0;
  let visionTimer, observationRevision = null, notesDirty = false;
  async function api(path, options = {}) {
    const response = await fetch(root + path, options);
    if (!response.ok) throw new Error(await response.text());
    return response.json();
  }
  function message(text) { element('importStatus').textContent = text; }
  async function showReference(id) {
    selectedReference = id;
    notesDirty = false;
    clearTimeout(visionTimer);
    element('visualNotes').value = '';
    const record = await api('references/' + encodeURIComponent(id));
    if (id !== selectedReference) return;
    element('teachFromReference').onclick = () => window.dispatchEvent(new CustomEvent('scene-reference-teach',
      {detail:{id, label:record.source_url || 'the selected image'}}));
    element('exampleStatus').textContent = '';
    element('saveReferenceExample').disabled = !record.normalized.positive;
    element('saveReferenceExample').onclick = () => window.dispatchEvent(new CustomEvent('scene-reference-example',
      {detail:{id, prompt:record.normalized.positive}}));
    element('referenceDetail').hidden = false;
    element('referenceImage').hidden = !record.asset_sha256;
    element('referenceImage').src = root + 'references/' + id + '/image';
    element('referenceSource').textContent = (record.source_url || record.source) + ' · ' + record.status + (record.error ? ' · ' + record.error : '');
    element('referenceRecipe').textContent = JSON.stringify(record.normalized, null, 2);
    element('referenceRaw').textContent = JSON.stringify({metadata:record.raw_metadata, sources:record.provenance}, null, 2);
    await Promise.all([showResources(id),showObservations(id)]);
  }
  async function showObservations(id) {
    clearTimeout(visionTimer);
    const data=await api('references/'+id+'/observations');
    if(id!==selectedReference)return;
    if(!notesDirty) observationRevision=data.review ? data.review.id : null;
    element('visionStatus').textContent=data.status+(data.error ? ' · '+data.error : '')+(data.seconds ? ' · '+Math.round(data.seconds)+' seconds' : '');
    if(!notesDirty){element('visualNotes').value=data.review ? data.review.notes : data.observations || '';element('acceptVisualNotes').checked=Boolean(data.review?.accepted);}
    if(['pending','running'].includes(data.status))visionTimer=setTimeout(()=>showObservations(id).catch(error=>message(error.message)),2000);
  }
  element('visualNotes').oninput=()=>{notesDirty=true;};
  element('acceptVisualNotes').onchange=()=>{notesDirty=true;};
  element('analyzeReference').onclick=async()=>{
    try{const data=await api('references/'+selectedReference+'/analyze',{method:'POST'});element('visionStatus').textContent=data.error || data.status;if(data.status!=='unavailable')await showObservations(selectedReference);}catch(error){element('visionStatus').textContent=error.message;}
  };
  element('saveVisualNotes').onclick=async()=>{
    try{await api('references/'+selectedReference+'/observations',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({notes:element('visualNotes').value,accepted:element('acceptVisualNotes').checked,revision:observationRevision})});notesDirty=false;await showObservations(selectedReference);}catch(error){element('visionStatus').textContent=error.message;}
  };
  async function showResources(id) {
    element('resourceStatus').textContent = 'Checking local resources. First hash checks can take time.';
    element('referenceResources').replaceChildren();
    try {
      const report = await api('references/' + encodeURIComponent(id) + '/resources');
      if (id !== selectedReference) return;
      element('resourceStatus').textContent = report.resources.length ?
        report.resources.length + ' resource declarations checked.' : report.metadata_status;
      if (!report.inventory_revision) element('resourceStatus').textContent += ' Refresh model inventory first.';
      for (const resource of report.resources) {
        const section = document.createElement('div');
        const label = document.createElement('p');
        const needed = resource.requirement;
        label.textContent = (needed.name || needed.version_id || needed.sha256 || 'Unidentified resource') +
          ' · ' + resource.status + ' · ' + (resource.match || 'no confirmed match');
        section.append(label);
        if (resource.source_url) {
          const link = document.createElement('a');
          link.href = resource.source_url;
          link.textContent = 'Source version';
          link.target = '_blank';
          link.rel = 'noopener noreferrer';
          section.append(link);
        }
        resource.candidates.forEach((candidate, index) => {
          const text = document.createElement('p');
          text.textContent = candidate.path + ' · family compatibility ' + resource.compatibility[index] +
            (candidate.excluded ? ' · excluded from automatic selection' : '');
          section.append(text);
          if (needed.name && !needed.sha256 && !needed.version_id && resource.status === 'uncertain') {
            const button = document.createElement('button');
            button.textContent = 'Confirm this file for this name';
            button.onclick = async () => {
              button.disabled = true;
              try {
                await api('inventory/alias', {method:'POST', headers:{'Content-Type':'application/json'},
                  body:JSON.stringify({alias:needed.name,path:candidate.path})});
                await showResources(id);
              } catch (error) { element('resourceStatus').textContent = error.message; button.disabled = false; }
            };
            section.append(button);
          }
        });
        if (resource.warnings.length) {
          const warning = document.createElement('p');
          warning.textContent = resource.warnings.join('\n');
          section.append(warning);
        }
        element('referenceResources').append(section);
      }
      if (report.warnings.length) element('resourceStatus').textContent += ' Inventory warnings · ' + report.warnings.join('\n');
    } catch (error) { if (id === selectedReference) element('resourceStatus').textContent = error.message; }
  }
  element('refreshInventory').onclick = async () => {
    element('refreshInventory').disabled = true;
    element('inventoryStatus').textContent = 'Scanning configured model folders…';
    try {
      const result = await api('inventory/refresh', {method:'POST'});
      element('inventoryStatus').textContent = result.count + ' installed files indexed.' +
        (result.warnings.length ? ' ' + result.warnings.join('\n') : '');
      requirementsLoaded = false;
      await loadInventory();
      if (selectedReference) await showResources(selectedReference);
    } catch (error) { element('inventoryStatus').textContent = error.message; }
    finally { element('refreshInventory').disabled = false; }
  };
  const typeLabels = {lora:'LoRA',checkpoint:'Checkpoint',diffusion:'Diffusion model',vae:'VAE',encoder:'Text encoder',unknown:'Unknown type'};
  const typeOf = row => ['unet', 'diffusion_models'].includes(row.category) ? 'diffusion' : row.kind;
  window.sceneMemoryModelPreview = (local, versionId) => {
      const version = versionId || local.version_id;
      const remote = /^\d+$/.test(version || '') ? root + 'model-preview/' + version : '';
      const preview = typeof local.preview === 'string' ? local.preview : '';
      const path = preview.startsWith('/api/lm/previews?') ?
        new URL(preview, location.origin).searchParams.get('path') || '' : preview;
      const localPreview = /^(?:[a-z]:[\\/]|\/[^/])/i.test(path) &&
        /\.(png|jpe?g|webp|gif|avif|mp4|webm)$/i.test(path) ? '/api/lm/previews?' + new URLSearchParams({path}) : '';
      if (localPreview || remote) {
        const isVideo = localPreview && /\.(mp4|webm)$/i.test(path);
        const media = document.createElement(isVideo ? 'video' : 'img');
        media.src = localPreview || remote;
        if (isVideo) { media.preload = 'metadata'; media.muted = true; }
        else {
          media.loading = 'lazy';
          media.alt = '';
        }
        media.onerror = () => {
          if (!remote || !localPreview) { media.remove(); return; }
          const image = document.createElement('img');
          image.alt = '';
          image.loading = 'lazy';
          image.src = remote;
          image.onerror = () => image.remove();
          media.replaceWith(image);
        };
        return media;
      }
      return null;
  };
  function inventoryLink(url) {
    try {
      const parsed = new URL(url);
      if (parsed.protocol !== 'https:' || !['civitai.com','www.civitai.com','civitai.red','civitai.green'].includes(parsed.hostname)) return null;
      const link = document.createElement('a');
      link.href = parsed.href;
      link.textContent = parsed.pathname.startsWith('/api/') ? 'View Civitai version metadata' : 'Open on Civitai';
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      return link;
    } catch {
      return null;
    }
  }
  function renderInventory() {
    const view = inventoryView;
    const kind = element('inventoryKind').value;
    const search = element('inventorySearch').value.trim().toLowerCase();
    const results = element('inventoryResults');
    results.replaceChildren();
    const rows = view === 'local' ? installed : unresolved.filter(row => row.status === view);
    const filtered = rows.filter(row => {
      const model = row.requirement || row;
      return (!kind || typeOf(model) === kind) &&
        [model.name, model.path, model.base_model, model.version_id].join(' ').toLowerCase().includes(search);
    });
    const labels = {installed:'Have',missing:'Missing',uncertain:'Needs confirmation',local:'All local files'};
    for (const button of element('inventoryTabs').querySelectorAll('button')) {
      const group = button.dataset.view;
      const count = group === 'local' ? installed.length : unresolved.filter(row => row.status === group).length;
      button.textContent = labels[group] + (requirementsLoaded || group === 'local' ? ' (' + count + ')' : '');
      button.setAttribute('aria-pressed', String(group === view));
    }
    element('inventorySummary').textContent = !inventoryRevision ? 'Refresh model inventory to index your files.'
      : view !== 'local' && !requirementsLoaded ? 'Checking reference requirements…'
      : (filtered.length ? filtered.length + ' matching files or requirements.' : 'No matches for these filters.') +
        (view !== 'local' && withoutMetadata ? ' ' + withoutMetadata + ' references did not declare any model files.' : '');
    for (const row of filtered) {
      const model = row.requirement || row;
      const local = row.candidates?.[0] || model;
      const entry = document.createElement('details');
      entry.className = 'model-card';
      const title = document.createElement('summary');
      title.className = 'model-cover';
      const media = window.sceneMemoryModelPreview(local, model.version_id);
      if (media) title.append(media);
      const badge = document.createElement('span');
      badge.className = 'cover-type';
      badge.textContent = typeLabels[typeOf(model)] || 'Unknown type';
      const caption = document.createElement('span');
      caption.className = 'cover-caption';
      const name = document.createElement('strong');
      name.textContent = model.name || (model.version_id && 'Version ' + model.version_id) || model.sha256 || 'Unidentified file';
      const subtitle = document.createElement('small');
      subtitle.textContent = model.base_model || local.base_model || '';
      caption.append(name, subtitle);
      title.append(badge, caption);
      entry.append(title);
      const details = document.createElement('div');
      details.className = 'model-details';
      const text = document.createElement('p');
      text.textContent = [model.path, model.base_model, Array.isArray(model.triggers) && model.triggers.length ? 'Trigger words: ' + model.triggers.join(', ') : '',
        row.candidates?.length ? 'Possible local files: ' + row.candidates.map(candidate => candidate.path).join(', ') : ''].filter(Boolean).join(' · ') ||
        'Open the reference to review its metadata.';
      details.append(text);
      const link = inventoryLink(row.source_url || local.source_url);
      if (link) details.append(link);
      entry.append(details);
      results.append(entry);
    }
  }
  async function loadInventory() {
    const data = await api('inventory');
    installed = data.files || [];
    inventoryRevision = data.revision;
    await updateInventoryView();
  }
  async function updateInventoryView() {
    renderInventory();
    if (element('models').hidden || requirementsLoaded || requirementsRequest || !inventoryRevision) return;
    requirementsRequest = api('inventory/requirements');
    try {
      const data = await requirementsRequest;
      unresolved = data.resources;
      withoutMetadata = data.without_metadata;
      requirementsLoaded = true;
      renderInventory();
    } catch (error) {
      element('inventorySummary').textContent = error.message;
    } finally {
      requirementsRequest = null;
    }
  }
  for (const button of element('inventoryTabs').querySelectorAll('button')) {
    button.onclick = () => {
      inventoryView = button.dataset.view;
      updateInventoryView();
    };
  }
  async function showPanel() {
    const panels = [...document.querySelectorAll('nav a[data-panel]')];
    const selected = panels.some(link => link.hash === location.hash) ? location.hash : '#write';
    for (const link of panels) {
      const active = link.hash === selected;
      element(link.hash.slice(1)).hidden = !active;
      if (active) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    }
    if (selected === '#models') {
      await loadInventory();
      if (!inventoryRevision && !element('refreshInventory').disabled) await element('refreshInventory').onclick();
    }
  }
  function navigate() {
    showPanel().catch(error => { element('inventoryStatus').textContent = error.message; });
  }
  window.addEventListener('hashchange', navigate);
  navigate();
  element('inventoryKind').onchange = renderInventory;
  element('inventorySearch').oninput = renderInventory;
  function renderReferences() {
    const search = element('referenceSearch').value.trim().toLowerCase();
    element('referenceList').replaceChildren();
    for (const record of references) {
      if (![record.source_url, record.normalized.positive].join(' ').toLowerCase().includes(search)) continue;
      const button = document.createElement('button');
      button.textContent = record.status + ' · ' + (record.source_url || record.normalized.positive || 'Local image').slice(0, 100);
      button.onclick = () => showReference(record.id).catch(error => message(error.message));
      element('referenceList').append(button);
    }
  }
  async function refresh() {
    const data = await api('references');
    references = data.references;
    renderReferences();
    requirementsLoaded = false;
    await updateInventoryView();
  }
  element('referenceSearch').oninput = renderReferences;
  async function poll() {
    clearTimeout(timer);
    if (!batch) return;
    try {
      const data = await api('imports/' + batch);
      const running = data.items.some(item => ['queued', 'importing'].includes(item.status));
      element('importProgress').textContent = data.items.map((item, i) =>
        (i + 1) + '. ' + item.status + ' · ' + item.source + (item.error ? '\n' + item.error : '')).join('\n');
      element('retryImports').disabled = running || !data.items.some(item => ['partial', 'failed'].includes(item.status));
      const completed = data.items.filter(item => !['queued', 'importing'].includes(item.status)).length;
      message(running ? 'Importing references · ' + completed + '/' + data.items.length
        : 'Import finished · ' + completed + ' checked. Open a reference or the import log.');
      if (running) timer = setTimeout(poll, 1500);
      else await refresh();
    } catch (error) { message(error.message); }
  }
  function watch(id) {
    batch = id;
    localStorage.setItem('sceneMemoryImportBatch', batch);
    poll();
  }
  function imageLinks(text) {
    const links = new Map();
    const pattern = /https:\/\/(?:www\.)?(civitai\.(?:com|red|green))\/images\/(\d+)(?=[/?#\s"'<>),.;\]]|$)/gi;
    for (const match of text.matchAll(pattern)) {
      if (!links.has(match[2])) links.set(match[2], 'https://' + match[1].toLowerCase() + '/images/' + match[2]);
    }
    return [...links.values()];
  }
  element('bookmarkFile').onchange = async () => {
    const file = element('bookmarkFile').files[0];
    if (!file) return;
    if (file.size > 10 * 1024 * 1024) return message('Choose a bookmark export smaller than 10 MB.');
    try {
      const links = imageLinks(await file.text());
      if (!links.length) return message('No Civitai image links found in this bookmark export.');
      element('referenceLinks').value = links.join('\n');
      message('Found ' + links.length + ' unique image links. Review the list, then click Import links.');
    } catch (error) { message(error.message); }
    finally { element('bookmarkFile').value = ''; }
  };
  element('importLinks').onclick = async () => {
    element('importLinks').disabled = true;
    try {
      const input = element('referenceLinks').value;
      const sources = [...new Set([...imageLinks(input), ...input.split(/\r?\n/).map(line => line.trim())
        .filter(line => /^https:\/\/image\.civitai\.com\/\S+$/i.test(line))])];
      if (!sources.length || sources.length > 500) return message('Paste 1–500 Civitai image links.');
      const data = await api('imports', {method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({sources, analyze:sources.length === 1})});
      watch(data.batch_id);
    } catch (error) { message(error.message); }
    finally { element('importLinks').disabled = false; }
  };
  element('retryImports').onclick = async () => {
    try { watch((await api('imports/' + batch + '/retry', {method:'POST'})).batch_id); }
    catch (error) { message(error.message); }
  };
  element('importFiles').onclick = async () => {
    const files = Array.from(element('referenceFiles').files);
    if (!files.length) return message('Choose at least one image.');
    const metadata = element('referenceMetadata').files[0];
    const prompt = element('referencePrompt').value;
    if (files.length > 1 && (metadata || prompt.trim())) return message('Import one image at a time when attaching metadata or a prompt.');
    element('importFiles').disabled = true;
    try {
      for (let i = 0; i < files.length; i++) {
        message('Importing ' + (i + 1) + '/' + files.length + ' · ' + files[i].name);
        try {
          const form = new FormData();
          form.append('image', files[i]);
          if (metadata) form.append('metadata', await metadata.text());
          if (prompt.trim()) form.append('prompt', prompt);
          const record = await api('import-file', {method:'POST', body:form});
          await showReference(record.id);
          element('importProgress').textContent += '\n' + files[i].name + ' · ' + record.status + (record.error ? ' · ' + record.error : '');
        } catch (error) { element('importProgress').textContent += '\n' + files[i].name + ' · ' + error.message; }
      }
      await refresh();
      message('File imports finished. Open each reference to inspect its metadata.');
    } finally { element('importFiles').disabled = false; }
  };
  element('refreshReferences').onclick = () => refresh().catch(error => message(error.message));
  window.addEventListener('scene-reference-open', event => {
    location.hash = 'references';
    showReference(event.detail).then(() => element('referenceDetail').scrollIntoView()).catch(error => message(error.message));
  });
  refresh().catch(error => message(error.message));
  if (batch) poll();
})();
