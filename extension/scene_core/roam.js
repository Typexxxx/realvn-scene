// Free roam screen: walk room to room in painted places. Spliced by build.py after core.js into the same scope.
// Host: {load(), moved(placeId), follow(names), travel(areaId, exitIndex), talk(name, placeId), leave()}; load, moved, follow and travel resolve to {areas, here, people, ready, time}.
const SceneRoam = (() => {
  const DIRS = {
    ArrowUp: 'north', w: 'north', W: 'north',
    ArrowRight: 'east', d: 'east', D: 'east',
    ArrowDown: 'south', s: 'south', S: 'south',
    ArrowLeft: 'west', a: 'west', A: 'west',
    PageUp: 'up',
    PageDown: 'down',
  };

  const typing = (target) => {
    const tag = target && target.tagName ? String(target.tagName).toUpperCase() : '';
    return tag === 'INPUT' || tag === 'TEXTAREA' || !!(target && target.isContentEditable);
  };

  const step = (area, here, key, target) => {
    if (typing(target)) return null;
    const dir = DIRS[key];
    if (!dir) return null;
    const place = area && area.places && area.places[here];
    const links = place && place.links;
    const next = links && links[dir];
    if (!next || !area.places[next]) return null;
    return next;
  };

  const tint = (partOfDay) => {
    const p = String(partOfDay || '').toLowerCase();
    if (/\b(night|midnight|tonight)\b/.test(p)) return 'brightness(.55) saturate(.8) sepia(.35) hue-rotate(180deg)';
    if (p.includes('evening') || p.includes('dusk') || p.includes('sunset')) return 'sepia(.35) saturate(1.2) brightness(.85)';
    return '';
  };

  // The exits of an area, only at its entrance (the place with out: true). Index = position in area.exits.
  const exitsAt = (area, here) => {
    const place = area && area.places && area.places[here];
    return place && place.out && Array.isArray(area.exits) ? area.exits : [];
  };

  const exitLabel = (exit, area) => {
    const name = String((exit && exit.name) || (area && area.name) || 'Outside');
    const state = exit && exit.state;
    if (state === 'writing') return name + ' (writing...)';
    if (state === 'painting') return name + ' (painting)';
    if (state === 'failed') return name + ' (could not write, try again)';
    if (state === 'full') return 'No room for more places';
    return name;
  };

  const progressText = (area) => {
    const places = Object.values((area && area.places) || {});
    const ready = places.filter((p) => p && p.picture === 'ready').length;
    return `${ready} of ${places.length} rooms ready`;
  };

  const peopleHere = (data, here) => {
    const all = ((data && data.people) || []).filter((p) => p && here && p.place === here);
    return [...all.filter((p) => p.follows), ...all.filter((p) => !p.follows)];
  };

  const canFollow = (host) => !!host && typeof host.follow === 'function';
  const leaveLabel = (host) => (host && typeof host.leaveLabel === 'string' && host.leaveLabel) || 'BACK TO STORY';

  const ARROWS = { north: '↑', east: '→', south: '↓', west: '←', up: '⇡', down: '⇣' };
  const SLIDE = { north: ['Y', -8], south: ['Y', 8], east: ['X', 8], west: ['X', -8], up: ['Y', -8], down: ['Y', 8] };
  const BTN = 'padding:.3em .8em;border:1px solid rgba(255,255,255,.2);border-radius:6px;background:rgba(122,63,108,.35);color:inherit;font:clamp(12px,1.2vw,17px) system-ui;cursor:pointer';
  const CSS = `
.smv-roam{position:absolute;inset:0;z-index:2;overflow:hidden;background:#000;color:#f4eee6;font:clamp(14px,1.5vw,22px)/1.5 Georgia,serif}
.smv-roam-body{position:absolute;inset:0}
.smv-roam button{${BTN}}
.smv-roam button:hover{background:rgba(122,63,108,.6)}
.smv-roam button:disabled{opacity:.4;cursor:not-allowed}
.smv-roam-pic{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.smv-roam-paint,.smv-roam-load{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;background:#000}
.smv-roam-title{position:absolute;top:0;left:0;max-width:40%;padding:.4em .9em;background:rgba(20,12,28,.82)}
.smv-roam-name{font-weight:bold;letter-spacing:.2em;color:#e9b6d6}
.smv-roam-prog{font-size:.85em;opacity:.85}
.smv-roam-dir{position:absolute}
.smv-roam-dir-north{top:.6em;left:50%;transform:translateX(-50%)}
.smv-roam-dir-south{bottom:3.4em;left:50%;transform:translateX(-50%)}
.smv-roam-dir-west{left:.6em;top:50%;transform:translateY(-50%)}
.smv-roam-dir-east{right:.6em;top:50%;transform:translateY(-50%)}
.smv-roam-exits{position:absolute;top:.6em;right:.6em;z-index:3;display:flex;flex-direction:column;gap:.4em;align-items:flex-end}
.smv-roam-vert{position:absolute;right:.6em;bottom:3.4em;display:flex;flex-direction:column;gap:.4em}
.smv-roam-bar{position:absolute;left:0;bottom:0;z-index:4;display:flex;gap:.5em;padding:.4em .6em;background:rgba(20,12,28,.82)}
.smv-roam-bar button{letter-spacing:.05em}
.smv-roam-map{position:absolute;inset:0;z-index:3;overflow:auto;padding:1em 1em 4em;background:rgba(10,6,16,.94)}
.smv-roam-area{font-weight:bold;letter-spacing:.2em;color:#e9b6d6;margin:.6em 0 .3em}
.smv-roam-places{display:flex;flex-wrap:wrap;gap:.4em}
.smv-roam .smv-roam-here{border-color:#7a3f6c}
.smv-roam-sprites{position:absolute;inset:0;display:flex;align-items:flex-end;justify-content:space-evenly;pointer-events:none}
.smv-roam-person{position:relative;pointer-events:auto;cursor:pointer}
.smv-roam-sprites .smv-roam-person{height:92%}
.smv-roam-person img{display:block;height:100%;width:auto;object-fit:contain}
.smv-roam-tags{position:absolute;left:.6em;bottom:3.4em;max-width:40%;display:flex;flex-wrap:wrap;gap:.3em;pointer-events:none}
.smv-roam-tag{padding:.1em .5em;border-radius:999px;background:rgba(122,63,108,.6);font-size:.85em}
.smv-roam-bang{position:absolute;top:0;right:0;z-index:5;min-width:1.2em;text-align:center;border-radius:999px;background:#7a3f6c;font-weight:bold;font-size:.85em}
.smv-roam-bubble{position:absolute;bottom:100%;left:50%;transform:translateX(-50%);z-index:5;width:max-content;max-width:30vw;padding:.3em .6em;border:1px solid #7a3f6c;border-radius:8px;background:rgba(20,12,28,.82);font-size:.85em;cursor:pointer}
.smv-roam-sprites .smv-roam-bubble{bottom:auto;top:4%}
.smv-roam-menu{position:absolute;bottom:100%;left:50%;transform:translateX(-50%);z-index:6;display:flex;flex-direction:column;gap:.3em;padding:.3em;border-radius:8px;background:rgba(20,12,28,.82);white-space:nowrap}
.smv-roam-sprites .smv-roam-menu{bottom:50%}
.smv-roam-note{position:absolute;top:8px;left:8px;right:8px;z-index:5;padding:4px 8px;border-radius:6px;background:rgba(0,0,0,.75);color:#f7a8c4;font:12px sans-serif}`;

  const mount = (root, host) => {
    const doc = root.ownerDocument;
    const el = (tag, cls, text) => {
      const e = doc.createElement(tag);
      if (cls) e.className = cls;
      if (text !== undefined) e.textContent = text;
      return e;
    };
    const view = el('div', 'smv-roam');
    view.appendChild(el('style', '', CSS));
    const body = el('div', 'smv-roam-body');
    view.appendChild(body);
    root.appendChild(view);

    let data = null;
    let here = null;
    let mapOpen = false;
    let errMsg = '';
    let dead = false;
    let menu = null;
    let shown = {};
    const broken = new Set();

    const call = (f) => new Promise((resolve) => resolve(f()));
    const areaOf = (id) => Object.values((data && data.areas) || {}).find((a) => a.places && a.places[id]);
    const people = () => (data && data.people) || [];
    const curArea = () => (here ? areaOf(here) : undefined);
    const dirTo = (area, from, id) => {
      const links = (area && area.places[from] && area.places[from].links) || {};
      return Object.keys(links).find((k) => links[k] === id) || null;
    };
    const fail = (err) => {
      if (dead) return;
      errMsg = 'Not done: ' + (err && err.message ? err.message : String(err));
      draw();
    };
    const guard = (f) => (...args) => { try { f(...args); } catch (err) { fail(err); } };
    const bar = (label, onClick) => {
      const b = el('button', '', label);
      b.type = 'button';
      b.addEventListener('click', guard(onClick));
      return b;
    };

    const slide = (dir) => {
      const t = SLIDE[dir];
      const target = body.querySelector('.smv-roam-pic') || body;
      if (!t || !target.animate) return;
      target.animate(
        [{ transform: `translate${t[0]}(${t[1]}%)`, opacity: 0.3 }, { transform: 'none', opacity: 1 }],
        { duration: 300, easing: 'ease-out' },
      );
    };

    const move = (id, dir) => {
      here = id;
      mapOpen = false;
      menu = null;
      shown = {};
      for (const p of people()) if (p.follows) p.place = id;
      draw();
      if (dir) slide(dir);
      call(() => host.moved(id)).then((d) => {
        if (dead) return;
        errMsg = '';
        data = d;
        if (here === id) {
          for (const p of peopleHere(d, id)) if (p.bang) shown[p.name] = p.bang;
          draw();
        }
        schedule();
      }, fail);
    };

    // An exit: new or failed asks the proxy to write the area behind it; ready walks to that area's entrance.
    const exitButton = (area, ex, i) => {
      const b = bar(exitLabel(ex, area), () => {
        if (ex.state === 'ready') {
          const target = (data.areas || {})[ex.to];
          if (target && target.entrance) move(target.entrance, null);
          return;
        }
        const prev = ex.state;
        ex.state = 'writing';
        draw();
        call(() => host.travel(area.id, i)).then((d) => {
          if (dead) return;
          errMsg = '';
          data = d;
          draw();
          schedule();
        }, (err) => {
          ex.state = prev;
          draw();
          fail(err);
        });
      });
      b.disabled = ex.state === 'writing' || ex.state === 'painting' || ex.state === 'full';
      if (ex.state === 'painting') b.title = 'The way out is still being painted';
      else if (ex.state === 'writing') b.title = 'The place is being written';
      else if (ex.state === 'full') b.title = 'This chat has no room for more places';
      return b;
    };

    const setFollow = (names) => {
      const prev = new Map(people().map((p) => [p.name, p.follows]));
      for (const p of people()) p.follows = names.includes(p.name);
      menu = null;
      draw();
      call(() => host.follow(names)).then((d) => {
        if (dead) return;
        errMsg = '';
        data = d;
        draw();
      }, (err) => {
        for (const p of people()) if (prev.has(p.name)) p.follows = prev.get(p.name);
        fail(err);
      });
    };

    const menuEl = (p) => {
      const m = el('div', 'smv-roam-menu');
      m.addEventListener('click', (e) => e.stopPropagation()); // a menu click must not reach the person, which would open the menu again
      const followers = people().filter((q) => q.follows).map((q) => q.name);
      m.appendChild(bar('Talk', () => {
        menu = null;
        draw();
        call(() => host.talk(p.name, here)).catch(fail);
      }));
      m.appendChild(bar('Greet and walk on', () => { menu = null; delete shown[p.name]; draw(); }));
      if (canFollow(host) && !p.follows && followers.length < 3) m.appendChild(bar('Ask to come along', () => setFollow([...followers, p.name])));
      if (canFollow(host) && p.follows) m.appendChild(bar('Part ways', () => setFollow(followers.filter((n) => n !== p.name))));
      return m;
    };

    const personEl = (p, sprite) => {
      const w = el('div', sprite ? 'smv-roam-person' : 'smv-roam-person smv-roam-tag');
      if (sprite) {
        const img = el('img');
        img.alt = '';
        img.src = p.sprite;
        img.addEventListener('error', () => { broken.add(p.name); draw(); });
        w.appendChild(img);
      } else {
        w.textContent = p.name;
      }
      const toggle = guard((e) => {
        e.stopPropagation();
        menu = menu === p.name ? null : p.name;
        draw();
      });
      w.tabIndex = 0;
      w.setAttribute('role', 'button');
      if (sprite) w.setAttribute('aria-label', p.name);
      w.addEventListener('click', toggle);
      w.addEventListener('keydown', (e) => {
        if (e.target !== w || (e.key !== 'Enter' && e.key !== ' ')) return;
        e.preventDefault();
        toggle(e);
      });
      if (shown[p.name]) {
        w.appendChild(el('span', 'smv-roam-bang', '!'));
        const bubble = el('div', 'smv-roam-bubble', p.name + ': ' + shown[p.name]);
        bubble.addEventListener('click', guard((e) => { e.stopPropagation(); delete shown[p.name]; draw(); }));
        w.appendChild(bubble);
      }
      if (menu === p.name) w.appendChild(menuEl(p));
      return w;
    };

    const drawPeople = () => {
      const all = peopleHere(data, here);
      const sprites = all.filter((p) => p.sprite && !broken.has(p.name)).slice(0, 3);
      const tags = all.filter((p) => !sprites.includes(p));
      if (sprites.length) {
        const box = el('div', 'smv-roam-sprites');
        for (const p of sprites) box.appendChild(personEl(p, true));
        body.appendChild(box);
      }
      if (tags.length) {
        const row = el('div', 'smv-roam-tags');
        for (const p of tags) row.appendChild(personEl(p, false));
        body.appendChild(row);
      }
    };

    const dirButton = (area, place, dir) => {
      const next = area.places[place.links[dir]];
      if (!next) return null;
      const ready = next.picture === 'ready';
      const failed = next.picture === 'failed';
      const b = bar(ARROWS[dir] + ' ' + (ready ? next.name : failed ? 'could not paint' : 'painting'), () => move(next.id, dir));
      if (!ready) {
        b.disabled = true;
        b.title = next.name + (failed ? ' could not be painted' : ' is still being painted');
      }
      b.classList.add('smv-roam-dir', 'smv-roam-dir-' + dir);
      return b;
    };

    const drawMap = (area) => {
      const map = el('div', 'smv-roam-map');
      map.addEventListener('click', (e) => { if (!e.target.closest('button')) { mapOpen = false; draw(); } });
      for (const a of Object.values(data.areas || {})) {
        map.appendChild(el('div', 'smv-roam-area', a.name));
        const list = el('div', 'smv-roam-places');
        for (const p of Object.values(a.places || {})) {
          const isHere = p.id === here;
          const ready = p.picture === 'ready';
          const b = bar(p.name + ' (' + (isHere ? 'here' : ready ? 'ready' : p.picture === 'failed' ? 'could not paint' : 'painting') + ')', () => move(p.id, null));
          b.disabled = isHere || !ready || a !== area;
          if (isHere) b.classList.add('smv-roam-here');
          list.appendChild(b);
        }
        map.appendChild(list);
      }
      return map;
    };

    function draw() {
      if (dead) return;
      body.textContent = '';
      if (errMsg) body.appendChild(el('div', 'smv-roam-note', errMsg));
      if (!data) {
        if (!errMsg) body.appendChild(el('div', 'smv-roam-load', 'Loading the rooms...'));
        return;
      }
      const area = curArea();
      const place = area && area.places[here];
      if (place && place.url && !broken.has(place.url)) {
        const img = el('img', 'smv-roam-pic');
        img.alt = '';
        img.addEventListener('error', () => { broken.add(place.url); draw(); }); // keyed by url: a repainted room has a new url
        img.src = place.url;
        img.style.filter = tint(data.time);
        body.appendChild(img);
      } else {
        const why = place && place.url ? 'picture missing' : place && place.picture === 'failed' ? 'Could not paint this room' : 'This room is still being painted';
        body.appendChild(el('div', 'smv-roam-paint', why));
      }
      if (place) {
        drawPeople();
        const title = el('div', 'smv-roam-title');
        title.appendChild(el('div', 'smv-roam-name', place.name));
        title.appendChild(el('div', 'smv-roam-prog', progressText(area)));
        body.appendChild(title);
        const vert = el('div', 'smv-roam-vert');
        for (const dir of ['north', 'west', 'east', 'south', 'up', 'down']) {
          if (!place.links || !place.links[dir]) continue;
          const b = dirButton(area, place, dir);
          if (!b) continue;
          if (dir === 'up' || dir === 'down') {
            b.classList.remove('smv-roam-dir', 'smv-roam-dir-' + dir);
            vert.appendChild(b);
          } else {
            body.appendChild(b);
          }
        }
        if (vert.firstChild) body.appendChild(vert);
      }
      const barEl = el('div', 'smv-roam-bar');
      const exits = exitsAt(area, here);
      if (exits.some(Boolean)) {
        const col = el('div', 'smv-roam-exits');
        exits.forEach((ex, i) => { if (ex && typeof ex === 'object') col.appendChild(exitButton(area, ex, i)); });
        body.appendChild(col);
      }
      barEl.appendChild(bar('MAP', () => { mapOpen = !mapOpen; draw(); }));
      barEl.appendChild(bar(leaveLabel(host), () => host.leave()));
      if (mapOpen) body.appendChild(drawMap(area));
      body.appendChild(barEl);
    }

    const take = (d) => {
      const keep = here;
      data = d;
      here = (keep && areaOf(keep) ? keep : null) || d.here || null;
      if (!here) {
        const first = Object.values(d.areas || {})[0];
        here = first ? first.entrance : null;
      }
    };
    // Poll the proxy: every 5 s while an exit here is being written or painted, else every 20 s.
    let timer = null;
    const busy = () => exitsAt(curArea(), here).some((e) => e && (e.state === 'writing' || e.state === 'painting'));
    function schedule() {
      if (dead) return;
      clearTimeout(timer);
      timer = setTimeout(() => load().then(schedule), busy() ? 5000 : 20000);
    }
    function load() {
      return call(() => host.load()).then((d) => {
        if (dead) return;
        errMsg = '';
        take(d);
        draw();
      }, fail);
    }

    body.addEventListener('click', (e) => {
      if (menu && !e.target.closest('.smv-roam-menu')) { menu = null; draw(); }
    });

    const onKey = (e) => {
      try {
        if (e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
        if (e.key === 'Escape') {
          if (typing(e.target)) return;
          if (menu) { menu = null; draw(); } else host.leave();
          return;
        }
        const area = curArea();
        const id = step(area, here, e.key, e.target);
        if (id && area.places[id].picture === 'ready') {
          e.preventDefault();
          move(id, dirTo(area, here, id));
        }
      } catch (err) { fail(err); }
    };
    doc.addEventListener('keydown', onKey);

    draw();
    load().then(schedule);

    return {
      destroy() {
        dead = true;
        clearTimeout(timer);
        doc.removeEventListener('keydown', onKey);
        view.remove();
      },
    };
  };

  return { step, tint, progressText, peopleHere, exitsAt, exitLabel, canFollow, leaveLabel, mount };
})();
if (typeof module !== 'undefined') module.exports = SceneRoam;
