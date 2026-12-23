// Lore editor page: edits one story's lorebook through the bridge's /play/api/stories/<folder>/lore routes.
// Plain classic script (no imports). lore.html loads home.js first: makeSettings, KEY_NAME, KEY_TEXT, UNREACHABLE and homeErrorText come from there.

// A new entry starts from these; it has no id until the bridge saves it.
const NEW_ENTRY = {
  label: '', keys: [], secondary_keys: [], logic: 0, content: '', enabled: true, constant: false, order: 0, position: 'after', depth: 4,
  role: 'system', sticky: 0, cooldown: 0, delay: 0, probability: 100, case_sensitive: false, whole_words: true, regex: false,
  scan_depth: null, exclude_recursion: false, prevent_recursion: false, use_probability: false,
};
const WHERE_OPTIONS = [['before', 'Before the character'], ['after', 'After the character'], ['depth', 'In the chat']];
const ROLE_OPTIONS = [['system', 'a note to the AI'], ['user', 'the player'], ['assistant', 'the character']];
const RULE_OPTIONS = [
  [0, 'At least one of them must also come up'], [3, 'All of them must also come up'],
  [1, 'At least one of them must be missing'], [2, 'None of them may come up'],
];

// The lore routes answer {"error": {"message": "text"}} (other shapes still read), like the other play routes.
function loreErrorText(json, status) {
  return json && typeof json.error === 'string' && json.error ? json.error : homeErrorText(json, status);
}

// Options exist for tests: fetchFn, storage, loc ({origin, search}).
function startLorePage({ fetchFn = (...a) => fetch(...a), storage = localStorage, loc = location } = {}) {
  const $ = (id) => document.getElementById(id);
  const settings = makeSettings(storage, loc);
  const folder = new URLSearchParams(loc.search || '').get('story') || '';
  const list = $('entries');
  let book = { scan_depth: 2, recursive: true }, entries = [], fired = [], loaded = false, busy = false;

  const el = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  };
  const say = (text, isError) => { const m = $('message'); m.textContent = text; m.classList.toggle('err', !!isError); };
  const askKey = (on) => { $('key-form').hidden = !on; };
  const enable = (on) => { $('save').disabled = $('add').disabled = !on; };

  async function call(method, body) {
    let r;
    try {
      r = await fetchFn(settings.origin + '/play/api/stories/' + encodeURIComponent(folder) + '/lore', {
        method,
        headers: { Authorization: 'Bearer ' + settings.key, 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch (e) { throw new Error(UNREACHABLE); }
    let json = null;
    try { json = JSON.parse(await r.text()); } catch (e) { /* not JSON */ }
    if (r.status === 401) { askKey(true); throw new Error(KEY_TEXT); }
    if (r.status < 200 || r.status >= 300) throw new Error(loreErrorText(json, r.status));
    return json || {};
  }

  // ---- one control per editable field; a field the player does not touch goes back to the bridge as it came ----
  const area = (entry, prop, rows, read, write, onEdit) => {
    const c = el(rows ? 'textarea' : 'input');
    if (rows) c.rows = rows; else c.type = 'text';
    c.dataset.field = prop;
    c.value = read();
    c.addEventListener('input', () => { write(c.value); onEdit(); });
    return c;
  };
  const text = (entry, prop, rows, onEdit = () => {}) => area(entry, prop, rows, () => String(entry[prop] ?? ''), (v) => { entry[prop] = v; }, onEdit);
  // one item per line
  const lines = (entry, prop, rows, onEdit = () => {}) => area(entry, prop, rows, () => (Array.isArray(entry[prop]) ? entry[prop] : []).join('\n'),
    (v) => { entry[prop] = v.split('\n').map((s) => s.trim()).filter(Boolean); }, onEdit);
  function number(entry, prop, { min, max, step = 1, shown = () => entry[prop], set = (v) => { entry[prop] = v; } }, onEdit = () => {}) {
    const c = el('input');
    c.type = 'number';
    c.dataset.field = prop;
    if (min !== undefined) c.min = min;
    if (max !== undefined) c.max = max;
    c.step = step;
    c.value = shown();
    c.addEventListener('input', () => {
      const v = c.valueAsNumber;
      if (!Number.isFinite(v) || v < min || v > max || (step === 1 && !Number.isInteger(v))) return;
      set(v);
      onEdit();
    });
    return c;
  }
  function check(entry, prop, onEdit = () => {}) {
    const c = el('input');
    c.type = 'checkbox';
    c.dataset.field = prop;
    c.checked = !!entry[prop];
    c.addEventListener('change', () => { entry[prop] = c.checked; onEdit(); });
    return c;
  }
  function pick(entry, prop, options, onEdit = () => {}) {
    const c = el('select');
    c.dataset.field = prop;
    options.forEach(([value, label]) => { const o = el('option', '', label); o.value = String(value); c.append(o); });
    c.value = String(entry[prop]);
    c.addEventListener('change', () => { entry[prop] = options.find(([value]) => String(value) === c.value)[0]; onEdit(); });
    return c;
  }
  const field = (name, control, hint) => {
    const l = el('label', 'field'), n = el('span', 'field-name', name);
    if (hint) n.append(' ', el('span', 'hint', hint));
    l.append(n, control);
    return l;
  };
  const inline = (...parts) => { const l = el('label', 'field inline'); l.append(...parts); return l; };

  function entryItem(entry, isOpen) {
    const li = el('li'), details = el('details', 'entry'), summary = el('summary');
    const name = el('span', 'entry-name'), keys = el('span', 'entry-keys'), state = el('span', 'entry-state');
    summary.append(name, keys, state);
    if (fired.includes(String(entry.id))) summary.append(el('span', 'badge', 'Fired last turn'));
    const refresh = () => {
      const given = Array.isArray(entry.keys) ? entry.keys : [];
      name.textContent = entry.label || given[0] || 'New entry';
      keys.textContent = entry.constant ? 'Always on' : given.join(', ') || 'No words yet';
      state.textContent = entry.enabled ? 'On' : 'Off';
    };
    const where = el('div', 'where-depth');
    const syncWhere = () => { where.hidden = entry.position !== 'depth'; };
    where.append(inline('Put it ', number(entry, 'depth', { min: 0 }), ' messages back, as ', pick(entry, 'role', ROLE_OPTIONS)));
    const more = el('details', 'more');
    more.append(el('summary', '', 'More'),
      inline(check(entry, 'case_sensitive'), 'Match capital letters exactly'),
      inline(check(entry, 'whole_words'), 'Match whole words only'),
      inline(check(entry, 'exclude_recursion'), 'Other entries cannot bring this one in'),
      inline(check(entry, 'prevent_recursion'), 'This one cannot bring other entries in'));
    const del = el('button', 'ghost delete', 'Delete this entry');
    del.type = 'button';
    del.addEventListener('click', () => {
      const flags = openFlags(), at = entries.indexOf(entry);
      entries.splice(at, 1);
      flags.splice(at, 1);
      drawEntries(flags);
    });
    const form = el('div', 'entry-form');
    form.append(
      field('Name', text(entry, 'label', 0, refresh)),
      inline(check(entry, 'enabled', refresh), 'This entry is on'),
      inline(check(entry, 'constant', refresh), 'Always on (no words needed)'),
      field('Fires when these words come up', lines(entry, 'keys', 3, refresh), 'one per line'),
      field('Also needs', lines(entry, 'secondary_keys', 2), 'optional, one per line'),
      inline('For the extra words: ', pick(entry, 'logic', RULE_OPTIONS)),
      field('What it adds to the story', text(entry, 'content', 5)),
      inline('Where it goes ', pick(entry, 'position', WHERE_OPTIONS, syncWhere)),
      where,
      inline('Order ', number(entry, 'order', { step: 'any' }), el('span', 'hint', 'Higher keeps its place when space runs short.')),
      inline('Stays on for ', number(entry, 'sticky', { min: 0 }), ' messages'),
      inline('Rests for ', number(entry, 'cooldown', { min: 0 }), ' messages'),
      inline('Waits until message ', number(entry, 'delay', { min: 0 })),
      inline('Chance ', number(entry, 'probability', { min: 0, max: 100, shown: () => (entry.use_probability ? entry.probability : 100),
        set: (v) => { entry.probability = v; entry.use_probability = true; } }), ' %'),
      more, del);
    refresh();
    syncWhere();
    details.open = !!isOpen;
    details.append(summary, form);
    li.append(details);
    return li;
  }

  const openFlags = () => [...list.querySelectorAll(':scope > li > details')].map((d) => d.open);
  function drawEntries(flags = openFlags()) {
    list.replaceChildren(...(entries.length ? entries.map((e, i) => entryItem(e, flags[i])) : [el('li', 'empty', 'No entries yet.')]));
  }

  function take(answer) {
    book = { scan_depth: Number.isInteger(answer.scan_depth) ? answer.scan_depth : 2, recursive: answer.recursive !== false };
    entries = Array.isArray(answer.entries) ? answer.entries.filter((e) => e && typeof e === 'object').map((e) => ({ ...e })) : [];
    fired = Array.isArray(answer.fired) ? answer.fired.map(String) : [];
    $('scan-depth').value = book.scan_depth;
    $('recursive').checked = book.recursive;
    const chars = Number(answer.budget_chars);
    $('budget').textContent = chars > 0
      ? 'Lore can use about ' + chars + ' characters in each turn' + (answer.token_budget ? '; this book asks for less, ' + answer.token_budget + ' tokens' : '') + '.'
      : '';
    drawEntries();
    loaded = true;
    enable(true);
  }

  async function reload() {
    say('');
    $('story-name').textContent = folder;
    if (!folder) { say('No story was chosen. Go back to your stories and press Lore on one.', true); return; }
    if (!settings.key) { say(KEY_TEXT, true); askKey(true); return; }
    try { take(await call('GET')); askKey(false); } catch (e) { say(e.message || 'The lore could not be loaded.', true); }
  }

  async function save() {
    if (!loaded || busy) return;
    busy = true;
    $('save').disabled = true;
    say('Saving.');
    try {
      take(await call('POST', { scan_depth: book.scan_depth, recursive: book.recursive, entries }));
      say('Saved.');
    } catch (e) { say(e.message || 'The lore could not be saved.', true); }
    busy = false;
    $('save').disabled = false;
  }

  $('scan-depth').addEventListener('input', () => { const v = $('scan-depth').valueAsNumber; if (Number.isInteger(v) && v >= 0) book.scan_depth = v; });
  $('recursive').addEventListener('change', () => { book.recursive = $('recursive').checked; });
  $('add').addEventListener('click', () => {
    if (!loaded) return;
    const flags = openFlags();
    entries.push(structuredClone(NEW_ENTRY));
    flags.push(true);
    drawEntries(flags);
    const name = list.querySelector(':scope > li:last-child [data-field="label"]');
    name.focus();
    name.scrollIntoView({ block: 'nearest' });
  });
  $('save').addEventListener('click', save);
  $('key-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const value = $('key').value.trim();
    if (!value) return;
    try { storage.setItem(KEY_NAME, value); } catch (err) { say('This browser would not keep the key.', true); return; }
    $('key').value = '';
    if (loaded) { askKey(false); say('Key saved. Press Save to try again.'); } else reload(); // loaded edits must not be thrown away
  });
  enable(false);
  return { reload, save };
}
