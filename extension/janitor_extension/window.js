'use strict';

globalThis.smWindow = {
  create({root, seal, place, save, change = () => {}}) {
    const defaults = {x: null, y: null, width: 380, height: 520, tab: 'characters', collapsed: true};
    const tabs = [...root.querySelectorAll('[role="tab"]')];
    const title = root.querySelector('#window-title');
    const move = root.querySelector('#move');
    const resize = root.querySelector('#resize');
    let state = {...defaults};
    let viewport = {width: 380, height: 520};
    let gesture;

    function bounds() {
      const width = Math.min(viewport.width, Math.max(280, state.width));
      const height = Math.min(viewport.height, Math.max(300, state.height));
      return {
        left: Math.max(0, Math.min(state.x ?? viewport.width - width - 8, viewport.width - width)),
        top: Math.max(0, Math.min(state.y ?? 8, viewport.height - height)),
        width, height,
      };
    }

    function paint(focus = false) {
      const box = state.collapsed ? {
        left: Math.max(0, viewport.width - 52), top: Math.min(8, Math.max(0, viewport.height - 44)),
        width: Math.min(44, viewport.width), height: Math.min(44, viewport.height),
      } : bounds();
      root.hidden = state.collapsed;
      seal.hidden = !state.collapsed;
      place({...box, focus, collapsed: state.collapsed});
    }

    function select(name, notify = true, persist = true) {
      const selected = tabs.find(tab => tab.dataset.tab === name) || tabs[0];
      state.tab = selected.dataset.tab;
      title.textContent = state.tab === 'characters' ? 'Backstage' : selected.textContent;
      for (const tab of tabs) {
        const active = tab === selected;
        tab.setAttribute('aria-selected', String(active));
        tab.tabIndex = active ? 0 : -1;
        document.getElementById(tab.getAttribute('aria-controls')).hidden = !active;
      }
      if (persist) save({...state});
      if (notify) change({...state});
    }

    function show(collapsed, focus = true) {
      state.collapsed = collapsed;
      paint(focus);
      save({...state});
      change({...state});
      if (focus) {
        const next = collapsed ? seal : tabs.find(tab => tab.dataset.tab === state.tab);
        next.focus({preventScroll: true});
      }
    }

    function updateGesture(kind, from, dx, dy) {
      if (kind === 'move') {
        state.x = from.left + dx;
        state.y = from.top + dy;
      } else {
        state.x = from.left;
        state.y = from.top;
        state.width = Math.max(Math.min(280, viewport.width), Math.min(from.width + dx, viewport.width - from.left));
        state.height = Math.max(Math.min(300, viewport.height), Math.min(from.height + dy, viewport.height - from.top));
      }
      const fit = bounds();
      Object.assign(state, {x: fit.left, y: fit.top, width: fit.width, height: fit.height});
      paint();
    }

    for (const [handle, kind] of [[move, 'move'], [resize, 'resize']]) {
      handle.onpointerdown = event => {
        if (event.button !== 0) return;
        const {pointerId, screenX, screenY} = event;
        gesture = {pointerId, screenX, screenY, from: bounds()};
        handle.setPointerCapture(pointerId);
      };
      handle.onpointermove = event => {
        if (gesture?.pointerId !== event.pointerId) return;
        updateGesture(kind, gesture.from, event.screenX - gesture.screenX, event.screenY - gesture.screenY);
      };
      handle.onlostpointercapture = () => {
        if (!gesture) return;
        gesture = null;
        save({...state});
      };
      handle.onkeydown = event => {
        const vector = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[event.key];
        if (!vector || !Array.isArray(vector)) return;
        event.preventDefault();
        const step = event.shiftKey ? 24 : 8;
        updateGesture(kind, bounds(), vector[0] * step, vector[1] * step);
        save({...state});
      };
    }

    for (const [index, tab] of tabs.entries()) {
      tab.onclick = () => select(tab.dataset.tab);
      tab.onkeydown = event => {
        let next;
        if (event.key === 'ArrowRight') next = tabs[(index + 1) % tabs.length];
        if (event.key === 'ArrowLeft') next = tabs[(index + tabs.length - 1) % tabs.length];
        if (event.key === 'Home') next = tabs[0];
        if (event.key === 'End') next = tabs.at(-1);
        if (!next) return;
        event.preventDefault();
        select(next.dataset.tab);
        next.focus();
      };
    }
    seal.onclick = () => show(false);
    root.querySelector('#collapse').onclick = () => show(true);
    root.addEventListener('keydown', event => {
      if (event.key === 'Escape' && !event.defaultPrevented && !root.querySelector('dialog[open]')) show(true);
    });

    return {
      open(tab) { if (tab) select(tab, false, false); show(false); },
      collapse() { show(true); },
      toggle() { show(!state.collapsed); },
      restore(saved, size, open = false) {
        state = {...defaults, ...saved};
        viewport = size;
        if (open) state.collapsed = false;
        select(state.tab, false, false);
        paint(open);
        change({...state});
        if (open) tabs.find(tab => tab.dataset.tab === state.tab).focus();
      },
      fit(size) { viewport = size; paint(); },
      resetGeometry() {
        Object.assign(state, {x: defaults.x, y: defaults.y, width: defaults.width, height: defaults.height});
        paint();
        save({...state});
      },
    };
  },
};
