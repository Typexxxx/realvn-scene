// Story game screen: the MENU panel, odds on risky answers, notices, THINK. Spliced by build.py after roam.js into the same scope.
// host: {ask(path, body, ms) -> Promise<{status, j}>, toast(text, ms), addText(line), changed(), shown(open: bool), writeAgain(), has(method)}.
const SceneGame = (() => {
  const CSS = `
.smv-game{position:absolute;inset:0;z-index:4;overflow:auto;box-sizing:border-box;padding:16px 5%;background:rgba(10,6,16,.97);color:#f4eee6;font:16px/1.5 "Segoe UI",system-ui,sans-serif;text-align:left;outline:none}
.smv-game[hidden]{display:none}
.smv-gbox{max-width:760px;margin:0 auto}
.smv-gtabs,.smv-grow{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:0 0 8px}
.smv-gtabs{margin-bottom:16px}
.smv-gclose{margin-left:auto}
.smv-game button,.smv-game input,.smv-game select{padding:4px 10px;border:1px solid rgba(255,255,255,.35);border-radius:6px;background:#2a1d38;color:inherit;font:inherit}
.smv-game button{cursor:pointer}
.smv-game button:disabled{opacity:.4;cursor:wait}
.smv-game .smv-gtab.smv-active{background:#7a3f6c}
.smv-game input[type=checkbox]{width:18px;height:18px}
.smv-game h3{margin:18px 0 6px;font-size:1.05em;color:#e9b6d6}
.smv-game p{margin:0 0 8px;overflow-wrap:anywhere}
.smv-ghint{opacity:.75;font-size:.9em}
.smv-gharsh{color:#f7a8c4}
.smv-odds{opacity:.85}`;
  const STATS = ['Strength', 'Agility', 'Wits', 'Charm', 'Nerve', 'Senses'];
  const LEVELS = ['Much less', 'Less', 'Normal', 'More', 'Much more'];
  // one line per setting, by its key; a setting not listed here shows the bridge's own `help` text or the general line
  const HINTS = {
    game: 'The master switch. Off: no notes to the model, no dice, no memory of days or people.',
    time: 'Counts days and hours. You can correct the clock or skip ahead.',
    places: 'Tells you when the story names a new place, and remembers how it looks.',
    codex: 'Remembers facts from the story and reminds the model when they come up.',
    recap: 'A short "story so far" after a long break, or when you ask.',
    people: 'Remembers who you meet and how they feel about you.',
    bonds: 'Friend, dating, partner or rival: it changes only when the story earns it.',
    gossip: 'Now and then someone tells another person what they saw.',
    breakup: 'Someone you date can leave you after being hurt, with a warning first.',
    jealousy: 'People who care about you can get jealous and act on it.',
    hard: 'Rolls are harder and hurt takes twice as long to heal.',
    stats: 'Six skills from 1 to 5 that change your dice odds.',
    dice: 'Risky things can fail: dice decide, and the model has to follow.',
    goals: 'Keeps a list of goals and promises from the story and from you.',
    statuses: 'States like tired or drunk that wear off after a while.',
    pace: 'How fast the story moves.',
    romance: 'How much romance there is.',
    drama: 'How much drama there is.',
    danger: 'How much danger there is.',
    humour: 'How much humour there is.',
    length: 'How long the replies are.',
  };
  const FILLS = {
    now: 'Nothing yet. This page fills after your next reply through the bridge.',
    people: 'Nobody yet. People appear here once the story has shown them in two scenes or said how they feel.',
    goals: 'No goals yet. They appear when the story sets one, or type your own above.',
    codex: 'Nothing yet. Facts and places appear here when the story names them.',
    news: 'No news yet. Notices and recaps appear here as the story goes on.',
    settings: 'No settings yet. They appear after your next reply through the bridge.',
  };

  function create(host) {
    const mk = (tag, cls = '', text = '') => Object.assign(document.createElement(tag), { className: cls, textContent: text });
    const el = mk('div', 'smv-game');
    el.hidden = true;
    el.tabIndex = -1;
    const style = mk('style', '', CSS);
    const button = mk('button', 'smv-gamebtn', 'MENU');
    button.title = 'The story game: day, people, goals and settings';
    const think = mk('button', 'smv-think', 'THINK');
    think.title = 'Write this reply again, thinking longer first';
    button.hidden = think.hidden = true;
    let data = null, news = [], seen = new Set(), first = true, tab = 'now', told = 0, queue = [], showing = null, timers = [];
    let seq = 0, applied = 0, epoch = 0, asking = false, again = false, busy = false, thinking = false, drawn = '';
    const drafts = {}; // what is typed in a field survives a redraw
    const ui = { el, style, button, think, extra: [] }; // extra: more buttons that show and hide with MENU (the stage's rail)

    const showNext = () => {
      if (showing || !queue.length) return;
      const [text, ms] = queue.shift();
      host.toast(text, ms);
      showing = setTimeout(() => { showing = null; showNext(); }, ms + 200);
    };
    const take = (j) => {
      data = j;
      for (const n of Array.isArray(j.notices) ? j.notices : []) {
        if (!n || seen.has(n.id)) continue;
        seen.add(n.id);
        news.push(n);
        // a recap is up to 90 words: it stays longer
        if (!first && told < 2) { told++; queue.push([String(n.text), n.kind === 'recap' ? 20000 : 4000]); }
      }
      news = news.slice(-20);
      first = false;
      showNext();
    };
    const sync = () => {
      const have = !!data && (data.on !== false || !!(data.settings && data.settings.length));
      for (const b of [button, ...ui.extra]) b.hidden = !have;
      think.hidden = !have || !host.has('regenerate');
      if (!el.hidden) draw();
      host.changed();
    };
    // one request: the answer is used only when nothing newer has been used and the chat is still the same
    const request = async (path, body, ms) => {
      const n = ++seq, e = epoch;
      const r = await host.ask(path, body, ms);
      const ok = r.status === 200 && !!r.j && 'on' in r.j;
      if (ok && e === epoch && n > applied) { applied = n; take(r.j); sync(); }
      return { ...r, ok, stale: e !== epoch };
    };
    const refresh = async () => {
      if (asking) { again = true; return; }
      asking = true;
      try { await request('/v1/scene/game', {}, 10000); } catch { /* no answer: the page keeps what it has */ }
      asking = false;
      if (again) { again = false; refresh(); }
    };
    const act = async (body, ms = 10000) => {
      const r = await request('/v1/scene/game/act', body, ms);
      if (!r.ok) throw new Error(r.j && r.j.error && r.j.error.message || 'the bridge did not take it (HTTP ' + r.status + ')');
      return r;
    };
    const rollWords = (r) => 'Rolled ' + r.rolled + ', needed ' + r.chance + ': ' + (r.ok ? 'works' : 'fails');
    const doAct = async (body) => { // a click in the menu: one at a time
      if (busy) return;
      busy = true;
      el.classList.add('smv-gbusy');
      try {
        const r = await act(body);
        if (r.j.roll) host.toast(rollWords(r.j.roll), 6000);
        if (r.j.line && !r.stale) { host.addText(String(r.j.line)); host.toast('Added to your message. Press Enter to send it.', 4000); }
      } catch (e) { host.toast('Not done: ' + (e && e.message || 'no answer'), 5000); }
      busy = false;
      el.classList.remove('smv-gbusy');
      drawn = '';
      if (!el.hidden) draw();
    };

    // ---- the pages
    const b = (label, go, cls = '') => { const x = mk('button', cls, label); x.onclick = go; return x; };
    const row = (...kids) => { const r = mk('div', 'smv-grow'); r.append(...kids); return r; };
    const p = (text, cls = '') => mk('p', cls, text);
    const h = (text) => mk('h3', '', text);
    const select = (cls, options, value) => {
      const s = mk('select', cls);
      s.append(...options.map(([v, label]) => Object.assign(mk('option', '', label), { value: v })));
      s.value = value;
      return s;
    };
    const field = (cls, name, hint, value = '') => {
      const i = Object.assign(mk('input', cls), { type: 'text', placeholder: hint, value: name in drafts ? drafts[name] : value });
      i.setAttribute('aria-label', hint);
      i.dataset.draft = name;
      i.oninput = () => { drafts[name] = i.value; };
      return i;
    };
    const list = (v) => (Array.isArray(v) ? v : []);
    const value = (k) => (list(data.settings).find((s) => s.key === k) || {}).value;
    const PAGES = {
      now(v) {
        const n = v.now;
        if (!n) return [p(FILLS.now)];
        const out = [p(n.place ? 'Place: ' + n.place : 'Place: not named yet')];
        if (n.day !== null) { // day and time switched on
        out.unshift(p('Day ' + n.day + ', ' + n.weekday + ', ' + n.clock + ' (' + n.part + ')'));
        const day = field('smv-gday', 'day', 'Day', String(n.day)), clock = field('smv-gclock', 'clock', 'Clock, like 18:40', n.clock);
        day.size = 4;
        clock.size = 6;
        out.push(row(mk('span', '', 'Day'), day, mk('span', '', 'Time'), clock, b('Set time', () => {
          const d = parseInt(day.value, 10);
          delete drafts.day;
          delete drafts.clock;
          if (d > 0) doAct({ act: 'time', day: d, clock: clock.value.trim() });
        })), row(b('Skip 2 hours', () => doAct({ act: 'time', skip: '+2h' })), b('Next morning', () => doAct({ act: 'time', skip: 'next morning' }))));
        }
        if (list(v.statuses).length) out.push(h('States'), ...v.statuses.map((s) => p(s.who + ': ' + s.text + (s.left ? ' (' + s.left + ' left)' : ''))));
        if (value('dice') !== false) {
          out.push(h('Dice'));
          if (n.roll) out.push(p('Waiting for your next message: ' + (n.roll.text || n.roll.stat) + '. ' + rollWords(n.roll)));
          const stats = list(v.stats).length ? v.stats.map((s) => [s.key, s.label]) : STATS.map((s) => [s.toLowerCase(), s]);
          const stat = select('smv-groll-stat', stats, drafts.stat || stats[0][0]);
          const level = select('smv-groll-level', ['easy', 'normal', 'hard', 'extreme'].map((l) => [l, l]), drafts.level || 'normal');
          stat.onchange = () => { drafts.stat = stat.value; };
          level.onchange = () => { drafts.level = level.value; };
          const what = field('smv-groll-text', 'rolltext', 'What you try (optional)');
          out.push(row(stat, level, what, b('Roll', () => {
            const text = what.value.trim();
            delete drafts.rolltext;
            doAct({ act: 'roll', stat: stat.value, level: level.value, text });
          }, 'smv-groll')), p('The result is used by your next message.', 'smv-ghint'));
        }
        if (list(v.stats).length) {
          out.push(h('Your stats (1 to 5)'), row(...v.stats.flatMap((s) => {
            const sel = select('', [1, 2, 3, 4, 5].map((x) => [String(x), String(x)]), String(s.value));
            sel.dataset.stat = s.key;
            sel.setAttribute('aria-label', s.label);
            sel.onchange = () => doAct({ act: 'stat', key: s.key, value: Number(sel.value) });
            return [mk('span', '', s.label), sel];
          })), p('A higher stat makes rolls that use it easier.', 'smv-ghint'));
        }
        return out;
      },
      people(v) {
        if (!list(v.people).length) return [p(FILLS.people)];
        return v.people.flatMap((x) => [h(x.name + (x.main ? ' (main character)' : '')),
          ...[x.stands && 'Where you stand: ' + x.stands, x.impression && 'Impression: ' + x.impression,
            list(x.axes).map((a) => a.label + ': ' + a.value).join(', '), x.likes && 'Likes: ' + x.likes, x.note].filter(Boolean).map((t) => p(t))]);
      },
      goals(v) {
        const add = field('smv-gadd', 'goal', 'A goal of your own');
        const send = () => {
          const text = add.value.trim();
          if (!text) return;
          delete drafts.goal;
          add.value = '';
          doAct({ act: 'goal', text });
        };
        add.onkeydown = (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); send(); } };
        const goals = list(v.goals);
        return [row(add, b('Add', send)), ...(goals.length ? goals.flatMap((g) => [
          p((g.kind === 'promise' ? 'Promise: ' : '') + g.text + (g.state === 'open' ? '' : ' (' + g.state + ')')),
          row(...(g.state === 'open' ? [b('Done', () => doAct({ act: 'goal', id: g.id, state: 'done' })), b('Failed', () => doAct({ act: 'goal', id: g.id, state: 'failed' }))] : []),
            b('Remove', () => doAct({ act: 'goal', id: g.id, remove: true })))]) : [p(FILLS.goals)])];
      },
      codex(v) {
        const facts = list(v.codex), places = list(v.places);
        if (!facts.length && !places.length) return [p(FILLS.codex)];
        return [...(facts.length ? [h('Facts')] : []), ...facts.map((f) => row(mk('span', '', f.subject + ': ' + f.text),
          b('Remove', () => doAct({ act: 'fact', subject: f.subject, remove: true })))),
          ...(places.length ? [h('Places')] : []), ...places.map((x) => p(x.name + ': ' + x.text))];
      },
      news(v) {
        const out = [];
        if (v.recap !== null) out.push(h('Recap'), p(v.recap || 'No recap yet.'), row(b('Recap now', () => doAct({ act: 'recap' }))),
          p('A short "story so far". It can take a moment to appear.', 'smv-ghint'));
        out.push(h('Notices'), ...(news.length ? [...news].reverse().flatMap((n) => [p(n.text),
          ...(list(n.actions).length ? [row(...n.actions.map(({ label, ...body }) => b(label, () => doAct(body))))] : [])]) : [p(FILLS.news)]));
        return out;
      },
      settings() {
        const all = list(data.settings);
        if (!all.length) return [p(FILLS.settings)];
        const out = [h('Presets'), row(...['Relaxed', 'Normal', 'Hard'].map((name) => b(name, () => doAct({ act: 'preset', name })))),
          p('Relaxed: no breakups, no jealousy. Normal: both on. Hard: both on and Hard mode (can make the story harder).', 'smv-ghint')];
        let group = null;
        for (const s of all) {
          if (s.group !== group) { group = s.group; out.push(h(group)); }
          let c;
          if (s.kind === 'level') {
            c = select('', LEVELS.map((l, i) => [String(i), l]), String(s.value));
            c.onchange = () => doAct({ act: 'setting', key: s.key, value: Number(c.value) });
          } else {
            c = Object.assign(mk('input'), { type: 'checkbox', checked: !!s.value });
            c.onchange = () => doAct({ act: 'setting', key: s.key, value: c.checked });
          }
          c.dataset.set = s.key;
          const label = mk('label');
          label.append(c, ' ' + s.label);
          if (s.harsh) label.append(mk('span', 'smv-gharsh', ' (can make the story harder)'));
          const set = mk('div', 'smv-gset');
          set.append(row(label), p(s.help || HINTS[s.key] || (s.kind === 'level' ? 'Normal leaves it to the story; the other choices ask for more or less of it.' : 'On: this is part of the game.'), 'smv-ghint'));
          out.push(set);
        }
        return out;
      },
    };
    const NAMES = { now: 'Now', people: 'People', goals: 'Goals', codex: 'Codex', news: 'News', settings: 'Settings' };
    const EMPTY_VIEW = { people: [], goals: [], codex: [], recap: null }; // nothing known for this chat yet
    function draw() {
      const view = data && data.view;
      const off = { now: view && view.now === null, people: view && view.people === null, goals: view && view.goals === null, codex: view && view.codex === null && view.places === null };
      const ids = data && data.on === false ? ['settings'] : Object.keys(NAMES).filter((k) => !off[k]);
      if (!ids.includes(tab)) tab = ids[0];
      const now = JSON.stringify([tab, data && data.on, view, data && data.settings, news]);
      if (now === drawn) return; // the same answer again: leave the page (and the cursor) alone
      drawn = now;
      const active = el.contains(document.activeElement) ? document.activeElement.dataset.draft : null;
      const tabs = row(...ids.map((k) => {
        const t = b(NAMES[k], () => { tab = k; draw(); el.focus(); }, 'smv-gtab' + (k === tab ? ' smv-active' : ''));
        t.setAttribute('aria-pressed', String(k === tab));
        return t;
      }), b('Close', () => ui.close(), 'smv-gclose'));
      tabs.className = 'smv-gtabs';
      const body = mk('div', 'smv-gbody');
      body.append(...(data ? PAGES[tab](view || EMPTY_VIEW) : [p(FILLS.now)]));
      const box = mk('div', 'smv-gbox');
      box.append(tabs, body);
      el.replaceChildren(box);
      if (active) { const back = el.querySelector('[data-draft=' + active + ']'); if (back) back.focus(); }
      else if (!el.contains(document.activeElement)) el.focus();
    }

    // keys typed here are for the menu only: neither the story nor the site gets them
    el.onkeydown = (e) => { e.stopPropagation(); if (e.key === 'Escape') ui.close(); };
    el.onkeyup = el.onkeypress = (e) => e.stopPropagation();
    el.onclick = (e) => e.stopPropagation(); // nor do clicks move the story on

    Object.assign(ui, {
      isOpen: () => !el.hidden,
      open(to) {
        if (to) tab = to;
        el.hidden = false;
        drawn = '';
        draw();
        el.focus();
        host.shown(true);
        refresh();
      },
      close() { if (el.hidden) return; el.hidden = true; host.shown(false); },
      reply() { // a reply finished (or the chat loaded): ask now, and twice more so late answers show
        told = 0;
        timers.forEach(clearTimeout);
        timers = [];
        if (data) { data.odds = {}; if (data.view) data.view.odds = {}; host.changed(); } // the odds belonged to the last reply's answers
        const n = ++epoch;
        refresh().then(() => { if (data && n === epoch) timers = [4000, 12000].map((ms) => setTimeout(refresh, ms)); });
      },
      reset() { // another chat, or the screen is gone
        epoch++;
        timers.forEach(clearTimeout);
        clearTimeout(showing);
        timers = []; showing = null; queue = []; news = []; seen = new Set(); first = true; data = null; drawn = '';
        for (const k of Object.keys(drafts)) delete drafts[k];
        ui.close();
        sync();
      },
      odds(n) { // the words on a risky answer, '' when it is not one
        const o = data && ((data.odds && data.odds[n]) || (data.view && data.view.odds && data.view.odds[n])); // the route's, else the view's
        if (!o) return '';
        const stat = list(data.view && data.view.stats).find((s) => s.key === o.stat);
        return o.chance + '% ' + (stat ? stat.label : String(o.stat).replace(/^./, (c) => c.toUpperCase()));
      },
      canRoll: () => !!data && data.on !== false && !!data.view && value('dice') !== false,
      // a risky answer: the roll first, then (the caller) sends it. Resolves false when the chat changed meanwhile: then nothing is sent.
      async pick(n, text) {
        const e = epoch;
        let limit, r = null;
        try {
          r = await Promise.race([act({ act: 'pick', n, text }, 5000), new Promise((_, no) => { limit = setTimeout(() => no(new Error('no answer')), 5000); })]);
        } catch { host.toast('The dice did not reach the bridge. Your answer is sent without a roll.', 6000); }
        clearTimeout(limit);
        if (r && r.j.roll) host.toast(rollWords(r.j.roll), 6000);
        return e === epoch;
      },
    });
    button.onclick = () => (el.hidden ? ui.open() : ui.close());
    think.onclick = async () => {
      if (thinking) return;
      thinking = true;
      let ok = false;
      try { ok = (await host.ask('/v1/scene/think', {}, 5000)).status === 200; } catch { /* said below */ }
      if (ok) await host.writeAgain();
      else host.toast('The bridge did not answer, so the reply was not written again.', 5000);
      thinking = false;
    };
    return ui;
  }
  return { create };
})();
