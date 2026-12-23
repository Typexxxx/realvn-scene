// REALVN Scene viewer 0.13.0. See the Janitor adapter for attribution.
globalThis.smPlatform.start(() => {
  'use strict';
  const platform = globalThis.smPlatform;
  const settings = platform.settings;
  // ---- reference collection: read the character page and send its picture + text to the proxy ----
  const IMG_TYPES = ['image/png', 'image/jpeg', 'image/webp'];
  const MAX_BYTES = 10 * 1024 * 1024;
  const txt = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
  const first = (doc, selector, skip) => [...doc.querySelectorAll(selector)].find((el) => !el.closest(skip));
  const JANITOR_SKIP = '[class*="_carouselSlide_"]'; // chat thumbnails, not character art
  const CHUB_SKIP = '.char-card-class';              // related creators' cards: other bots

  function readJanitorPage(doc) {
    const name = txt(first(doc, '.character-card-box h2, h2[class*="_title_"]', JANITOR_SKIP));
    const desc = first(doc, '.character-card-box [class*="_description_"]', JANITOR_SKIP);
    const cardText = desc ? [...desc.querySelectorAll('p')].map(txt).filter(Boolean).join('\n') || txt(desc) : '';
    const avatar = first(doc, 'img.avatar-image', JANITOR_SKIP);
    const images = avatar && avatar.src ? [{ url: avatar.src, nearbyText: name }] : [];
    return { name, cardText, images };
  }

  function readChubPage(doc) {
    const name = txt(first(doc, 'h3.ant-typography', CHUB_SKIP));
    const cardText = txt(first(doc, '.ant-card-meta-description', CHUB_SKIP));
    const avatar = first(doc, '.ant-image-img', CHUB_SKIP);
    const images = avatar && avatar.src ? [{ url: avatar.src, nearbyText: [name, cardText].filter(Boolean).join(': ') }] : [];
    return { name, cardText, images };
  }
  // Swipes: every alternative reply sits in one slider; translateX(-N00%) shows alternative N+1.
  function shownSwipe(li) {
    const slider = li.closest('[class*="_botChoicesSlider_"]');
    if (!slider) return li;
    const shift = /translateX\((-?[\d.]+)%\)/.exec(slider.style.transform);
    return slider.children[shift ? Math.round(-shift[1] / 100) : 0] || li;
  }
  // Janitor chat page: the newest bot message as VN lines. Only bot messages carry the "Character Icon" badge.
  // <em> is narration, <strong> a thought, anything else speech.
  function readJanitorChat(doc) {
    let li = [...doc.querySelectorAll('li[class*="_messageDisplayWrapper_"]')]
      .filter((m) => m.querySelector('img[alt="Character Icon"]')).pop();
    if (!li) return null;
    li = shownSwipe(li);
    // A paragraph can mix them: each run of one kind becomes its own line; bits with no letters (", ") stay with the run before.
    const lines = [];
    for (const p of li.querySelectorAll('[class*="_messageBody_"] p')) {
      let run = null;
      for (const n of p.childNodes) {
        const text = n.textContent.replace(/\s+/g, ' ').trim();
        if (!text) continue;
        const kind = n.nodeName === 'EM' ? 'narration' : n.nodeName === 'STRONG' ? 'thought' : 'speech';
        if (run && (kind === run.kind || !/\p{L}/u.test(text))) run.text += (/^[,.;:!?…]/.test(text) ? '' : ' ') + text;
        else lines.push(run = { kind, text });
      }
    }
    // Creator pictures (e.g. a CHAPTER banner) in the body, and the message avatar: janitorai.com hosts only (not our /img/ links).
    const own = (img) => { try { const u = new URL(img.src); return u.hostname.endsWith('janitorai.com') && !/\.svg$/i.test(u.pathname) && img.alt !== 'Character Icon'; } catch { return false; } }; // not the logo badge
    const pictures = [...li.querySelectorAll('[class*="_messageBody_"] img')].filter(own).map((i) => i.src);
    const av = li.querySelector('img[class*="_messageAvatarImage_"]');
    return { speaker: txt(li.querySelector('[class*="_nameText_"]')), lines, pictures, avatar: av && own(av) ? av.src : '' };
  }
  // Chat page look references: the head's description meta holds the creator page (HTML) with its images and text.
  const said = new Set();
  const why = (reason) => { if (!said.has(reason)) { said.add(reason); console.log('REALVN Scene ref: ' + reason); } }; // each reason once per page load
  function readChatReference(doc) {
    const chat = readJanitorChat(doc);
    if (!chat) { why('no bot message'); return null; }
    const av = doc.querySelectorAll('img[class*="_messageAvatarImage_"]'); if (!chat.avatar && av.length) why('avatar not used: ' + av[av.length - 1].src);
    const meta = doc.querySelector('meta[property="og:description"], meta[name="description"]');
    const page = new DOMParser().parseFromString(meta ? meta.content : '', 'text/html');
    const urls = [...chat.pictures, chat.avatar, ...[...page.querySelectorAll('img')].map((i) => i.src)];
    const ok = (u) => { try { return u && new URL(u).hostname.endsWith('janitorai.com'); } catch { return false; } };
    if (!urls.some(ok)) why(`no images found (counts: pictures=${chat.pictures.length} avatar=${chat.avatar ? 1 : 0} meta=${page.querySelectorAll('img').length})`);
    return { name: chat.speaker, cardText: txt(page.body), images: [...new Set(urls.filter(ok))].map((url) => ({ url, nearbyText: chat.speaker })) };
  }
  // Every message item in page order (shown swipe only), and the text of one.
  const shownMessages = (doc) => [...doc.querySelectorAll('li[class*="_messageDisplayWrapper_"]')].filter((li) => shownSwipe(li) === li);
  const bodyText = (li) => txt(li.querySelector('[class*="_messageBody_"]'));
  // Every message in page order (shown swipe only) for the VN screen's LOG.
  function readJanitorHistory(doc) {
    return shownMessages(doc)
      .map((li) => ({ speaker: txt(li.querySelector('[class*="_nameText_"]')), text: bodyText(li), char: !!li.querySelector('img[alt="Character Icon"]') }))
      .filter((e) => e.text)
      .slice(-200);
  }
  window.smReaders = { readJanitorPage, readChubPage, readJanitorChat, readJanitorHistory };

  const bridge = (method, path, fields = {}) => platform.request({kind: 'bridge', method, path, ...fields});
  async function media(url) {
    const result = await platform.request({kind: 'media', url});
    const chunks = (result.chunks || []).map(chunk => atob(chunk));
    return {...result, bytes: Uint8Array.from(chunks.join(''), char => char.charCodeAt(0))};
  }
  const b64 = (buffer) => {
    const bytes = new Uint8Array(buffer);
    let out = '';
    for (let i = 0; i < bytes.length; i += 0x8000) out += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    return btoa(out);
  };
  const endpoint = () => {
    const {tunnel, key} = settings;
    return key ? {base: tunnel || 'http://127.0.0.1:8790', headers: {Authorization: 'Bearer ' + key}} : null;
  };

  async function sendReference(source, page) {
    const images = [];
    for (const img of page.images) {
      try {
        const fetched = await media(img.url);
        const r = {...fetched, response: fetched.bytes};
        const mime = (r.mime || '').split(';', 1)[0].trim().toLowerCase();
        if (r.status !== 200 || !IMG_TYPES.includes(mime) || r.response.byteLength > MAX_BYTES) {
          why(`image skipped: status ${r.status}, mime ${mime || 'none'}, ${r.response ? r.response.byteLength : 0} bytes, ${img.url}`);
          continue;
        }
        images.push({ b64: b64(r.response), mime, nearby_text: img.nearbyText, url: img.url });
      } catch (e) { console.warn('REALVN Scene: image not fetched', img.url, e.message); }
    }
    if (!images.length) { why('no image could be fetched'); return; }
    const r = await bridge('POST', '/v1/scene/reference', {
      body: JSON.stringify({source, source_url: location.href, character: page.name || null, card_text: page.cardText, images}),
    });
    console.log('REALVN Scene: reference upload', r.status);
    why('POST status ' + r.status);
  }

  const site = location.hostname.endsWith('janitorai.com') ? 'janitor' : location.hostname === 'chub.ai' ? 'chub' : '';
  if (site) {
    const sent = new Set();
    let last = ''; // name + avatar of the last page sent: after a URL change the old page may still be on screen
    const sentImg = new Set(); // chat pages: each image URL once per page load
    const checkChat = () => {
      const page = readChatReference(document);
      if (!page) return;
      if (!endpoint()) return;
      page.images = page.images.filter((i) => !sentImg.has(i.url));
      if (!page.images.length) { why('no new images (already sent or none found)'); return; }
      page.images.forEach((i) => sentImg.add(i.url));
      sendReference(site, page).catch((e) => console.warn('REALVN Scene: reference upload failed', e.message));
    };
    const check = () => {
      if (site === 'janitor' && /^\/chats\//.test(location.pathname)) { checkChat(); return; }
      if (!endpoint() || !/^\/characters\//.test(location.pathname) || sent.has(location.href)) return;
      const page = (site === 'janitor' ? readJanitorPage : readChubPage)(document);
      if (!page.images.length) return; // page not rendered yet, or no character on it: look again next tick
      const seen = page.name + '|' + page.images[0].url;
      if (seen === last) return;
      last = seen;
      sent.add(location.href);
      sendReference(site, page).catch((e) => console.warn('REALVN Scene: reference upload failed', e.message));
    };
    const referencePoll = setInterval(check, 1500); // single-page site: the address changes without a reload
    check();

    const zone = document.createElement('div');
    zone.textContent = 'Drop card PNG';
    zone.style.cssText = 'position:fixed;left:16px;top:96px;z-index:10000;display:none;padding:6px 10px;border:1px dashed #888;border-radius:6px;font:12px sans-serif;color:#ccc;background:rgba(0,0,0,.5)';
    const wide = matchMedia('(min-width:1300px)');
    const place = () => { zone.style.display = wide.matches ? 'block' : 'none'; };
    wide.addEventListener('change', place);
    place();
    zone.ondragover = (e) => e.preventDefault();
    zone.ondrop = async (e) => {
      e.preventDefault();
      const file = [...e.dataTransfer.files].find((f) => /\.png$/i.test(f.name));
      if (!file || file.size > MAX_BYTES) { zone.textContent = 'Use a .png under 10 MB'; return; }
      if (!endpoint()) return;
      try {
        const r = await bridge('POST', '/v1/scene/reference', {card: file});
        zone.textContent = r.status === 200 ? 'Card sent' : 'Card refused (' + r.status + ')';
      } catch (err) { zone.textContent = 'Card not sent'; }
    };
    document.body.append(zone);
    platform.onDispose(() => {
      clearInterval(referencePoll);
      wide.removeEventListener('change', place);
      zone.remove();
    });
  }
  if (site === 'chub') return; // the scene viewer below is for Janitor chats (and the local test harness)
  // 127.0.0.1:8799 is a test page
  const RE = /^(https:\/\/[^/?#]+\.(trycloudflare\.com|ts\.net)|http:\/\/127\.0\.0\.1:(8790|8799))(\/[^?#]*)?\/img\/[A-Za-z0-9_-]{20,}(\.png)?$/;
  // <scene_core>
// Shared scene core: full-window VN screen, regen button, scene polling. Site-independent: no site selectors, no GM_* calls.
// Adapter (given by each site):
//   lastCharacterMessage(): {speaker, text, avatarUrl, lines?: [{kind, text}], pictures?: [url]} | null
//   onNewMessage(cb): unsubscribe fn      mount(el) / unmount()
//   request({method, url, headers, body}): Promise<{status, text}>
//   settings: {origin, key, mode: 'chat'|'vn'}   (read on every use; origin/key may be empty until set)
//   backgroundEl?(): element that gets the picture as its background in 'chat' mode (restored on leaving the mode / stop)
//   Optional (the core hides a control when its method is missing):
//   send(text): Promise   swipe('left'|'right'): Promise   regenerate(): Promise   hostChat(hidden: bool)
//   selfTest(): Promise<[{name, ok}]>   (the status dot: green when all ok, red with the failing names on hover)
//   history(): [{speaker, text}]   (oldest first; the LOG view and the MAP's marks)      openSettings(): void | Promise   (the gear)
//   canExport(): boolean | Promise<boolean>   exportToSt(): Promise<string>   (the notice to show after exporting)
//   canBranch(mark): true | string (why not)   branch(mark): Promise<{ok: boolean, reason?: string}>   (the MAP's "Go back here": the site's own
//   branch chat, made at the reply whose smvFingerprint(text) is mark; canBranch is optional, a site without branch cannot go back)
//   onStage(cb): unsubscribe fn   the host composes the stage itself and calls cb({scene, sprite}) (picture addresses, '' = none), the first
//   time at once. The core then never asks the proxy for pictures, and PIC and MAP stay hidden. With it, optionally:
//     onStageError(url)   a stage picture did not load      mountOverlay(el)   an element over the picture that belongs to the host
//   The play screen (layout: 'stage', not hosted): rewind(index), listSaves(), saveNow(name), loadSave(id), branchSave(id), album() -> [{url}]; history() entries may carry
//   index. The Save and Album rail buttons show only when listSaves / album exist. Localstorage keys: smv-text-speed, smv-auto-speed, smv-font-scale, smv-outline,
//   smv-panel-opacity (reading settings), smv-motion (auto | on | off).
//   A lastCharacterMessage() with an id is a saved row: it shows at once, and the same words under a new id are a new reply.
// hostChat(true) is called while the VN screen is open (the site's own chat is hidden behind it), hostChat(false) otherwise.
// Returns {start, stop, setMode, setOpen(bool), setScene(url), zoom(url), regen(), showPlaces(places, onPick), toast(text, ms = 2000)}.
// <help>
const SMV_HELP = {"title":"How to play","controls":[
{"id":"read","label":"Click or Space","text":"Shows the next line of the reply."},
{"id":"choices","label":"1 2 3","text":"Picks one of the choices shown when a reply ends and sends it as your line."},
{"id":"type","label":"Say something","text":"Type your own line at the bottom and press Enter to send it."},
{"id":"strip","label":"Top bar","text":"Shows the place, the time, the chapter and who is here; click the place to see where you can go."},
{"id":"auto","label":"AUTO","text":"Reads on by itself and stops when you can choose."},
{"id":"skip","label":"SKIP","text":"Shows the rest of the reply at once."},
{"id":"log","label":"LOG","text":"Shows the lines so far, with a Go back here button on each character reply."},
{"id":"map","label":"MAP","text":"Shows the story so far and lets you go back to an earlier scene."},
{"id":"act","label":"ACT","text":"Opens quick actions: talk to someone, look around, wait, skip to evening or morning, or leave."},
{"id":"menu","label":"MENU","text":"Opens the story game: the day, people, goals, facts, news and its settings. Needs the bridge."},
{"id":"explore","label":"Explore","text":"In ACT and on the MAP: walk room to room with the arrow keys or WASD. Walking sends nothing to the chat. It lights up once the room you are in and three more are painted."},
{"id":"pic","label":"PIC","text":"Draws a new picture for this scene."},
{"id":"hide","label":"HIDE","text":"Hides the text box; a click brings it back."},
{"id":"swipe","label":"◀ ▶","text":"Switch between versions of the last reply; ▶ on the newest one asks for a new one (Janitor only does this from the newest version)."},
{"id":"redo","label":"↻","text":"Writes the last reply again."},
{"id":"think","label":"THINK","text":"Writes the last reply again, thinking longer first. Needs the bridge."},
{"id":"settings","label":"⚙","text":"Opens the REALVN Scene settings."},
{"id":"close","label":"✕","text":"Closes this screen; the Scene button brings it back."},
{"id":"dot","label":"●","text":"Green when the site's buttons are found, red when the site has changed."},
{"id":"reading","label":"Reading","text":"Sets the text speed, the AUTO delay and the text size."},
{"id":"export","label":"Export to ST","text":"Saves this character for SillyTavern (Janitor only)."},
{"id":"lights","label":"Lights","text":"Chat model, Bridge, Pictures: green works, red has a problem, grey is not known yet. Click one to see what to do."}],
"bridge":"Choices, the top bar, places, chapter titles and Explore need the bridge model: in a chat that uses Janitor's own model they stay empty, but ACT and typing still work.",
"tour":["Click anywhere or press Space to read on.","When a reply ends, pick a choice here (or press 1, 2 or 3), or type your own line.","This bar shows where you are, what time it is and who is with you. Click it to see the places.","MAP shows the story so far and lets you go back to an earlier scene.","Press ? any time to see what every button does."],
"again":"Show the tour again","choices":"Choices","hint":"Let characters point out where to go","paint":"Paint rooms in the background","posed":"Posed pictures","ahead":"Paint the next place and outfit ahead","same":"Same look all chat","newLook":"New look","roamBridge":"Free roam needs the bridge model",
"lights":"Connection lights",
"conn":{"title":"Connection","retry":"Try again","all":"All three work.",
"name":{"model":"Chat model","bridge":"Bridge","pictures":"Pictures"},
"state":{"ok":"works","failed":"problem","unknown":"not known yet"},
"unknown":{"model":"Not known yet. It shows after your next reply through the bridge.","bridge":"Checking...","pictures":"Not known yet. It shows after the next picture."},
"behind":"Not known until the bridge answers.",
"model":{"key":"The model service refused the key. Check the OpenRouter key in the bridge's config.json on your main PC, then restart the bridge.",
"credit":"The model account has no credit left. Add credit at OpenRouter, then send your message again.",
"limit":"The model is getting too many requests. Wait a minute, then send your message again.",
"timeout":"The model took too long to answer. Send your message again.",
"down":"The model service did not answer. Check the internet on your main PC, then send your message again.",
"other":"The model refused the last message. Look at the bridge window on your main PC."},
"bridge":{"down":"The bridge does not answer. On your main PC run Start Janitor Bridge.cmd. If you play on another PC, check that Tailscale is on.",
"key":"The bridge key is wrong. Copy the key from your main PC into the settings here, then press Try again."},
"pictures":{"down":"No answer from ComfyUI. Start ComfyUI on your main PC, then press Try again.",
"busy":"ComfyUI is still busy with another picture. Wait a minute, then press PIC.",
"restart":"ComfyUI is running an old copy of the picture part. Restart ComfyUI on your main PC, then press PIC.",
"failed":"The last picture failed. Look at the ComfyUI window on your main PC, then press PIC."}}};
// </help>
createSceneCore.help = SMV_HELP;
function createSceneCore(adapter) {
  const hosted = typeof adapter.onStage === 'function';
  const extras = !hosted;
  const staged = extras && adapter.layout === 'stage'; // the play screen's own skin: rail, side panel, status, pill (the Janitor overlay has no layout)
  const CSS = `
.smv-root{display:contents}.smv-root[hidden]{display:none}
.smv-root[data-mode=chat] .smv-panel{display:none!important}
.smv-img{display:block;max-width:100%;border-radius:8px;margin:8px 0;cursor:zoom-in}
.smv-gone{opacity:.6;font-size:.85em}
.smv-over{position:fixed;inset:0;z-index:2147483647;background:rgba(0,0,0,.92);display:flex;align-items:center;justify-content:center;cursor:zoom-out}
.smv-over img{max-width:100vw;max-height:100vh;object-fit:contain}
.smv-panel{position:fixed;inset:0;z-index:2147483000;display:none;overflow:hidden;overflow:clip;background:#000}
.smv-panel.smv-on{display:block}
.smv-panel[hidden]{display:none!important}
.smv-blur{position:absolute;inset:-60px;background:center/cover;filter:blur(28px) brightness(.45)}
.smv-panel>img:not(.smv-sprite){position:absolute;inset:0;width:100%;height:100%;object-fit:contain;animation:smvkb 24s ease-in-out infinite alternate}
@keyframes smvkb{from{transform:scale(1)}to{transform:scale(1.08)}}
@keyframes smvshake{0%,100%{translate:0}20%{translate:-8px 3px}40%{translate:7px -3px}60%{translate:-5px 2px}80%{translate:4px -1px}}
@keyframes smvbounce{0%,100%{translate:0}40%{translate:0 -12px}70%{translate:0 3px}}
@keyframes smvspin{to{transform:rotate(1turn)}}
.smv-shake>img:not(.smv-sprite){animation:smvkb 24s ease-in-out infinite alternate,smvshake .5s}
.smv-bounce>img:not(.smv-sprite){animation:smvkb 24s ease-in-out infinite alternate,smvbounce .5s}
.smv-shake>.smv-cast{animation:smvshake .5s}
.smv-bounce>.smv-cast{animation:smvbounce .5s}
.smv-waiting>img:not(.smv-sprite){filter:blur(12px) brightness(.7)}
.smv-waiting .smv-blur[hidden]{display:block}
.smv-waiting .smv-blur{background-color:#1b1428;background-image:radial-gradient(circle at 50% 40%,#3a2a52,#120c1c)}
.smv-ring{display:none;z-index:1;position:absolute;top:12px;right:12px;width:22px;height:22px;box-sizing:border-box;border:3px solid rgba(255,255,255,.25);border-top-color:#e9b6d6;border-radius:50%;animation:smvspin 1s linear infinite}
.smv-waiting .smv-ring{display:block}
.smv-rail .smv-ring{position:static;flex:none;margin:0 0 6px}
.smv-cast{--smv-area:100%;position:absolute;inset:0;pointer-events:none}
.smv-cast[hidden]{display:none}
.smv-cast .smv-sprite{--s:1;left:calc(var(--smv-area)*.5);max-width:38%;transform:translateX(-50%) scale(var(--s));transform-origin:50% 100%;transition:filter .3s,transform .3s}
.smv-cast .smv-at-left{left:calc(var(--smv-area)*.24)}
.smv-cast .smv-at-right{left:calc(var(--smv-area)*.76)}
.smv-cast .smv-speaking{--s:1.04}
.smv-cast .smv-dim{filter:brightness(.55)}
.smv-weather{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.smv-weather[data-fx=""]{display:none}
.smv-tint{position:absolute;inset:0;pointer-events:none;transition:background .8s}
.smv-tint[data-tint=night]{background:rgba(30,50,150,.35)}
.smv-tint[data-tint=dusk]{background:rgba(255,140,40,.2)}
.smv-tint[data-tint=dawn]{background:rgba(255,150,190,.15)}
/* smv-calm is set by the core: the Motion setting (Auto follows prefers-reduced-motion) */
.smv-calm>img:not(.smv-sprite),.smv-calm.smv-shake>img:not(.smv-sprite),.smv-calm.smv-bounce>img:not(.smv-sprite),.smv-calm>.smv-cast,.smv-calm .smv-ring{animation:none}
.smv-calm .smv-cast .smv-sprite{transition:none}
.smv-stage .smv-cast .smv-sprite{pointer-events:auto;cursor:pointer}
.smv-toasts{position:fixed;top:12px;right:64px;z-index:2147483100;display:flex;flex-direction:column;align-items:flex-end;gap:6px;pointer-events:none}
.smv-toast{padding:.4em .9em;border:1px solid rgba(255,255,255,.2);border-radius:8px;background:rgba(12,9,18,.92);color:#f4eee6;font:14px/1.4 "Segoe UI",system-ui,sans-serif}
.smv-charcard{position:absolute;z-index:2;left:50%;top:50%;transform:translate(-50%,-50%);min-width:220px;max-width:min(360px,90%);box-sizing:border-box;padding:1em 1.2em;display:flex;flex-direction:column;gap:.3em;border:1px solid rgba(255,255,255,.2);border-radius:12px;background:rgba(12,9,18,.92);color:#f4eee6;font:15px/1.4 "Segoe UI",system-ui,sans-serif;cursor:pointer}
.smv-charcard[hidden],.smv-cardrows[hidden]{display:none}
.smv-cardname{font-size:1.25em;font-weight:700}
.smv-slider{display:grid;grid-template-columns:minmax(10em,18em) minmax(8em,24em) 4em;align-items:center;gap:.8em;margin:.3em 0;font:clamp(12px,1.2vw,17px) system-ui}
.smv-sliderval{opacity:.8}
.smv-story-settings[hidden]{display:none}
.smv-quicksave{margin:0 0 .8em;padding:.3em 1em;border:1px solid rgba(255,255,255,.3);border-radius:6px;background:#7a3f6c;color:inherit;font:inherit;cursor:pointer}
.smv-savegrid,.smv-albumgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:12px}
.smv-save{display:flex;flex-direction:column;gap:.3em;padding:.5em;border:1px solid rgba(255,255,255,.25);border-radius:8px;background:rgba(20,12,28,.82);font:clamp(12px,1.2vw,16px) system-ui}
.smv-savepic,.smv-albumpic{display:block;width:100%;aspect-ratio:3/2;object-fit:cover;border-radius:6px}
.smv-albumpic{cursor:zoom-in}
.smv-savename{font-weight:700}
.smv-savewhen,.smv-savedate{opacity:.8;font-size:.9em}
.smv-saveacts{display:flex;gap:.5em}
.smv-saveacts button,.smv-redofrom,.smv-logback{padding:.1em .7em;border:1px solid rgba(255,255,255,.3);border-radius:6px;background:rgba(122,63,108,.5);color:inherit;font:inherit;cursor:pointer}
.smv-redofrom,.smv-logback{margin-left:.8em;font-size:.7em}
.smv-logback:disabled{opacity:.4;cursor:not-allowed}
.smv-panel>img.smv-fill{object-fit:cover}
.smv-sprite{position:absolute;left:50%;bottom:0;height:92%;width:auto;max-width:100%;transform:translateX(-50%);object-fit:contain;pointer-events:none;transition:opacity .4s}.smv-sprite[hidden]{display:none}
.smv-overlay{position:absolute;left:0;right:0;top:0}
.smv-note{position:absolute;z-index:3;left:8px;right:8px;top:8px;padding:4px 8px;border-radius:6px;background:rgba(0,0,0,.75);color:#f7a8c4;font:12px sans-serif}
.smv-box{position:absolute;left:4%;right:4%;bottom:12%;height:27%;box-sizing:border-box;padding:1.3em 3% 2.6em;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;text-align:center;color:#fff;font:600 calc(clamp(15px,1.8vw,27px)*var(--smv-fs,1))/1.45 "Segoe UI","Helvetica Neue",Arial,sans-serif;text-shadow:var(--smv-shadow,0 0 4px #000,0 2px 6px #000);cursor:pointer;user-select:none}
.smv-box.smv-cg{cursor:default}
.smv-cg .smv-name,.smv-cg .smv-text,.smv-cg .smv-more{display:none}
.smv-name{flex:0 0 auto;margin-bottom:.2em;padding:.05em .8em;border:1px solid currentColor;border-radius:999px;background:#7a3f6c;color:#f0a6ca;font-size:.7em;font-weight:700;letter-spacing:.03em;white-space:nowrap;text-shadow:none}
.smv-text{flex:0 1 auto;width:100%;min-height:0;max-height:100%;overflow:auto}
.smv-narration{font-style:italic;color:#c8c8c8}
.smv-thought{font-style:italic;color:#9fd0ff}
.smv-more{position:absolute;right:3%;bottom:2.4em;animation:smvb 1s infinite}
@keyframes smvb{50%{transform:translateY(3px)}}
.smv-menu{position:absolute;left:3%;right:3%;bottom:.5em;display:flex;flex-wrap:wrap;justify-content:flex-end;gap:.2em 1em;font:clamp(10px,.9vw,13px) system-ui;letter-spacing:.05em;opacity:.75}
.smv-menu button{padding:0;border:none;background:none;color:inherit;font:inherit;letter-spacing:inherit;cursor:pointer}
.smv-menu button:hover{color:#fff}
.smv-menu button:disabled{opacity:.35;cursor:wait}
.smv-dot{cursor:help}
.smv-dot.smv-good{color:#4c4}.smv-dot.smv-bad{color:#e55}
.smv-toggle{position:fixed;left:16px;top:64px;z-index:2147483600;display:none;cursor:pointer;opacity:.7}
.smv-root[data-mode=vn] .smv-panel:not([hidden]):not(.smv-on)~.smv-toggle{display:block}
.smv-menu .smv-active{color:#f0b6cf}
.smv-boxoff .smv-box{display:none}
.smv-bar{position:absolute;left:4%;right:4%;bottom:2%;display:flex;gap:.6em;box-sizing:border-box;padding:.4em .6em;border:1px solid rgba(255,255,255,.25);border-radius:8px;background:rgba(20,12,28,.82);color:#f4eee6;font:calc(clamp(14px,1.5vw,22px)*var(--smv-fs,1)) Georgia,serif}
.smv-bar[hidden]{display:none}
.smv-send{padding:.2em 1em;border:1px solid rgba(255,255,255,.3);border-radius:6px;background:#7a3f6c;color:inherit;font:inherit;cursor:pointer}
.smv-send:disabled{opacity:.5;cursor:wait}
.smv-in{flex:1;min-width:0;box-sizing:border-box;padding:.3em .6em;border:1px solid rgba(255,255,255,.3);border-radius:6px;background:rgba(0,0,0,.35);color:inherit;font:inherit;user-select:text}
.smv-in:disabled{opacity:.5}
.smv-logview{position:absolute;inset:0;overflow:auto;padding:4% 8%;background:rgba(10,6,16,.94);color:#f4eee6;font:clamp(14px,1.5vw,22px)/1.5 Georgia,serif;cursor:pointer}
.smv-logline{margin:0 0 .7em}
.smv-logname{margin-right:.6em;font-weight:bold;color:#e9b6d6}
.smv-mapview{position:absolute;inset:0;z-index:1;overflow:auto;box-sizing:border-box;padding:3% 5%;background:rgba(10,6,16,.94);color:#f4eee6;font:clamp(14px,1.5vw,22px)/1.5 Georgia,serif}
.smv-maptitle{display:flex;justify-content:space-between;align-items:center;margin:0 0 .8em;font-weight:bold;letter-spacing:.2em;color:#e9b6d6}
.smv-mapclose{padding:0 .4em;border:none;background:none;color:inherit;font:inherit;cursor:pointer}
.smv-mapclose:hover{color:#fff}
.smv-groups{display:flex;align-items:flex-start;gap:2em}
.smv-group{flex:0 0 auto}
.smv-chapter{margin:0 0 .6em;padding-bottom:.2em;border-bottom:2px solid #7a3f6c;font-weight:bold;white-space:nowrap;color:#e9b6d6}
.smv-row{display:flex;align-items:flex-start;gap:.8em}
.smv-scene,.smv-nextidea,.smv-plan{flex:0 0 auto;box-sizing:border-box;width:clamp(150px,16vw,240px);padding:.5em;border-radius:8px;font:inherit;color:inherit;text-align:left}
.smv-scene{display:block;border:1px solid rgba(255,255,255,.25);background:rgba(20,12,28,.82);cursor:pointer}
.smv-scene.smv-now{border-color:#7a3f6c;box-shadow:0 0 0 2px #7a3f6c}
.smv-scene>span{display:block}
.smv-roompic{display:block;width:100%;aspect-ratio:3/2;object-fit:cover;border-radius:6px;margin-bottom:.4em}
.smv-scenetitle{font-weight:bold}
.smv-scenesum{font-size:.85em;opacity:.85}
.smv-ideas{display:flex;flex-direction:column;gap:.5em}
.smv-nextidea{border:1px dashed #7a3f6c;background:none;cursor:pointer}
.smv-nextidea:enabled:hover{background:rgba(122,63,108,.35)}
.smv-nextidea:disabled{opacity:.4;cursor:default}
.smv-plans{display:flex;flex-wrap:wrap;align-items:center;gap:.6em;margin-top:1.2em}
.smv-planhead{opacity:.7}
.smv-plan{border:1px dashed rgba(255,255,255,.3);opacity:.45;font-size:.85em}
.smv-scenecard,.smv-notice,.smv-confirm{position:fixed;inset:0;z-index:2;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:.6em;box-sizing:border-box;padding:5%;background:rgba(10,6,16,.92);text-align:center}
.smv-scenecard[hidden],.smv-notice[hidden],.smv-confirm[hidden]{display:none}
.smv-notice,.smv-confirm{z-index:3}
.smv-cardpic{max-width:min(90%,640px);max-height:45vh;border-radius:8px}
.smv-why{color:#f7a8c4}
.smv-scenecard button,.smv-notice button,.smv-confirm button{padding:.2em 1em;border:1px solid rgba(255,255,255,.3);border-radius:6px;background:#7a3f6c;color:inherit;font:inherit;cursor:pointer}
.smv-scenecard button:disabled{opacity:.4;cursor:not-allowed}
.smv-noticebtns{display:flex;gap:.8em}
.smv-strip{position:absolute;left:0;right:0;top:0;z-index:1;display:flex;align-items:center;gap:.6em;box-sizing:border-box;padding:.45em 64px .45em 1em;background:linear-gradient(rgba(10,6,16,.75),rgba(10,6,16,0));color:#f4eee6;font:clamp(11px,1.1vw,15px) system-ui;letter-spacing:.04em}
.smv-where{padding:.15em .6em;border:1px solid rgba(255,255,255,.25);border-radius:6px;background:rgba(20,12,28,.82);color:inherit;font:inherit;cursor:pointer}
.smv-where[hidden]{display:none}
.smv-people{display:flex;flex-wrap:wrap;gap:.4em}
.smv-person{padding:.1em .5em;border-radius:999px;background:rgba(122,63,108,.6)}
.smv-lights{display:flex;flex-wrap:wrap;gap:.4em;margin-left:auto;font:13px system-ui}
.smv-lights[hidden],.smv-lightcard[hidden]{display:none}
.smv-light{padding:0 .4em;border:0;background:none;color:#f4eee6;font:inherit;cursor:pointer}
.smv-light::first-letter{color:#999}.smv-light[data-state=ok]::first-letter{color:#4c4}.smv-light[data-state=failed]::first-letter{color:#e55}
.smv-lights:not([hidden])+.smv-help{margin-left:0}
.smv-lightcard{position:absolute;left:50%;top:3.5em;transform:translateX(-50%);z-index:6;width:min(90%,420px);box-sizing:border-box;padding:.8em 1em;border:1px solid rgba(255,255,255,.3);border-radius:8px;background:rgba(10,6,16,.96);color:#f4eee6;font:15px/1.4 system-ui}
.smv-lightcard button{margin-right:.6em}
.smv-help{margin-left:auto;padding:0 .55em;border:1px solid rgba(255,255,255,.25);border-radius:999px;background:none;color:inherit;font:inherit;cursor:pointer}
.smv-choices{position:absolute;left:4%;right:4%;bottom:41%;display:flex;flex-direction:column;align-items:flex-start;gap:.4em;font:clamp(13px,1.5vw,22px) Georgia,serif}
.smv-choices[hidden]{display:none}
.smv-choice{padding:.35em .8em;border:1px solid #7a3f6c;border-radius:8px;background:rgba(20,12,28,.85);color:#f4eee6;font:inherit;text-align:left;cursor:pointer}
.smv-choice:hover{background:rgba(122,63,108,.5)}
.smv-chapcard{position:fixed;inset:0;z-index:5;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:.5em;background:rgba(10,6,16,.92);color:#f4eee6;font:clamp(18px,2.4vw,36px) Georgia,serif;text-align:center;cursor:pointer}
.smv-chapcard[hidden]{display:none}
.smv-chapnum{font-size:.65em;letter-spacing:.2em;color:#e9b6d6}
.smv-chapnum[hidden],.smv-chapname[hidden]{display:none}
.smv-actmenu{position:absolute;right:0;bottom:2.2em;z-index:4;display:flex;flex-direction:column;align-items:stretch;gap:.25em;padding:.4em;border:1px solid rgba(255,255,255,.25);border-radius:8px;background:rgba(20,12,28,.96);color:#f4eee6;font:clamp(12px,1.2vw,17px) system-ui}
.smv-actmenu[hidden]{display:none}
.smv-actitem{padding:.3em .8em;border:1px solid rgba(255,255,255,.2);border-radius:6px;background:rgba(122,63,108,.35);color:inherit;font:inherit;text-align:left;cursor:pointer}
.smv-actitem:hover{background:rgba(122,63,108,.6)}
.smv-actitem:disabled{opacity:.4;cursor:wait}
.smv-placesview{position:absolute;inset:0;z-index:1;overflow:auto;box-sizing:border-box;padding:3% 5%;background:rgba(10,6,16,.94);color:#f4eee6;font:clamp(14px,1.5vw,22px)/1.5 Georgia,serif}
.smv-placesview[hidden]{display:none}
.smv-placesview .smv-scene:disabled{opacity:.4;cursor:wait}
.smv-helpview,.smv-pane{position:absolute;inset:0;z-index:1;overflow:auto;box-sizing:border-box;padding:3% 5%;background:rgba(10,6,16,.94);color:#f4eee6;font:clamp(14px,1.5vw,22px)/1.5 Georgia,serif}
.smv-helpview[hidden],.smv-pane[hidden]{display:none}
.smv-helpbody{max-width:900px}
.smv-helpdl{display:grid;grid-template-columns:max-content 1fr;gap:.25em .8em;margin:0 0 1em}
.smv-helpdl dt{font-weight:bold;color:#e9b6d6}
.smv-helpdl dd{margin:0}
.smv-helpsay{margin:0 0 1em;opacity:.9}
.smv-helpgroup{display:flex;flex-wrap:wrap;align-items:center;gap:.4em;margin:.5em 0;font:clamp(12px,1.2vw,17px) system-ui}
.smv-helphead{min-width:5em;font-weight:bold;color:#e9b6d6}
.smv-opt{padding:.25em .7em;border:1px solid rgba(255,255,255,.25);border-radius:6px;background:none;color:inherit;font:inherit;cursor:pointer}
.smv-opt:disabled{opacity:.4;cursor:not-allowed}
.smv-maptools{display:flex;align-items:center;gap:.6em}
.smv-opt.smv-active{border-color:#7a3f6c;background:rgba(122,63,108,.6);color:#fff}
.smv-tour-again{margin-top:.6em;padding:.3em .9em;border:1px solid rgba(255,255,255,.3);border-radius:6px;background:#7a3f6c;color:inherit;font:inherit;cursor:pointer}
.smv-tour{position:fixed;z-index:6;max-width:min(340px,80vw);box-sizing:border-box;padding:.6em .8em;border:1px solid rgba(255,255,255,.3);border-radius:8px;background:rgba(20,12,28,.96);color:#f4eee6;font:clamp(12px,1.2vw,16px) system-ui;box-shadow:0 4px 16px rgba(0,0,0,.5)}
.smv-tour[hidden]{display:none}
.smv-tourtxt{margin-bottom:.5em}
.smv-tour button{margin-right:.5em;padding:.15em .7em;border:1px solid rgba(255,255,255,.3);border-radius:6px;background:rgba(122,63,108,.5);color:inherit;font:inherit;cursor:pointer}
.smv-stage{--smv-rail:48px;--smv-sidew:min(320px,32vw)}
.smv-stage .smv-menu,.smv-stage .smv-bar,.smv-stage .smv-strip{display:none}
.smv-stage .smv-box{left:3%;right:calc(var(--smv-rail) + var(--smv-sidew) + 2%);height:auto;max-height:46%;bottom:7%;padding:0 0 .3em}
.smv-stage .smv-more{bottom:.1em}
.smv-stage .smv-box,.smv-stage .smv-status,.smv-stage .smv-pill{pointer-events:none} /* the subtitles, name tag and top labels let clicks through to the person and the screen */
.smv-stage .smv-cast{--smv-area:calc(100% - var(--smv-rail) - var(--smv-sidew))}
.smv-stage .smv-name{background:rgba(10,6,16,.65)}
.smv-stage .smv-logview{padding-right:calc(var(--smv-rail) + 3%)}
.smv-rail{position:absolute;z-index:1;right:0;top:0;bottom:0;width:var(--smv-rail);box-sizing:border-box;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:6px;background:rgba(12,9,18,var(--smv-pa,.55));backdrop-filter:blur(8px);border-left:1px solid rgba(255,255,255,.1)}
.smv-rb{width:34px;height:34px;padding:7px;box-sizing:border-box;border:1px solid transparent;border-radius:8px;background:none;color:#e8dfe9;cursor:pointer}
.smv-rb svg{display:block;width:100%;height:100%;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.smv-rb:hover{background:rgba(233,182,214,.18);color:#fff}
.smv-rb:focus-visible,.smv-autoside:focus-visible,.smv-saydo button:focus-visible{outline:2px solid #e9b6d6;outline-offset:1px}
.smv-rb.smv-active{border-color:#e9b6d6;color:#e9b6d6}
.smv-rb[hidden]{display:none}
.smv-side{position:absolute;right:var(--smv-rail);top:0;bottom:0;width:var(--smv-sidew);box-sizing:border-box;padding:12px;display:flex;flex-direction:column;justify-content:flex-end;gap:10px;background:rgba(12,9,18,var(--smv-pa,.55));backdrop-filter:blur(6px);color:#f4eee6;font:15px/1.35 "Segoe UI",system-ui,sans-serif}
.smv-side .smv-choices{position:static;display:flex;flex-direction:column;align-items:stretch;gap:8px;min-height:0;overflow:auto;font:inherit}
.smv-side .smv-choices[hidden]{display:none}
.smv-stage .smv-choice{display:flex;gap:.6em;align-items:baseline;padding:.55em .8em;border:1px solid rgba(233,182,214,.4);border-radius:10px;background:rgba(255,255,255,.06);color:inherit;font:inherit;text-align:left}
.smv-stage .smv-choice:hover{background:rgba(233,182,214,.2)}
.smv-tone{flex:0 0 auto;padding:0 .55em;border-radius:999px;background:#e9b6d6;color:#2a1228;font-size:.78em;font-weight:700}
.smv-autoside,.smv-saydo button{padding:.2em .8em;border:1px solid rgba(255,255,255,.25);border-radius:999px;background:none;color:inherit;font:inherit;cursor:pointer}
.smv-autoside{align-self:flex-start}
.smv-autoside.smv-active,.smv-saydo button.smv-active{border-color:#e9b6d6;background:rgba(233,182,214,.18);color:#e9b6d6}
.smv-inrow{display:flex;flex-wrap:wrap;gap:6px}
.smv-inrow[hidden]{display:none}
.smv-saydo{flex:0 0 100%;display:flex;gap:4px}
.smv-status{position:absolute;left:12px;top:56px;max-width:30%;box-sizing:border-box;padding:.5em .8em;display:flex;flex-direction:column;gap:2px;border-radius:10px;background:rgba(12,9,18,var(--smv-pa,.55));backdrop-filter:blur(6px);color:#f4eee6;font:13px/1.4 "Segoe UI",system-ui,sans-serif}
.smv-status[hidden],.smv-strel[hidden]{display:none}
.smv-stplace{font-weight:700}
.smv-sttime{opacity:.8}
.smv-stperson{margin-right:.6em}
.smv-pill{position:absolute;top:12px;left:calc((100% - var(--smv-rail) - var(--smv-sidew))/2);transform:translateX(-50%);padding:.3em 1em;border:1px solid rgba(255,255,255,.15);border-radius:999px;background:rgba(12,9,18,var(--smv-pa,.55));backdrop-filter:blur(6px);color:#fff;font:600 13px/1.4 "Segoe UI",system-ui,sans-serif;white-space:nowrap}
.smv-pill[hidden]{display:none}
@media (max-width:700px){.smv-groups,.smv-row{flex-direction:column;align-items:stretch}.smv-group{width:100%}.smv-scene,.smv-nextidea,.smv-plan{width:100%}
.smv-stage{--smv-rail:0px;--smv-sidew:0px}
.smv-rail .smv-ring{margin:0 6px 0 0}
.smv-stage .smv-rail{left:0;bottom:auto;width:auto;height:44px;flex-direction:row;border-left:0;border-bottom:1px solid rgba(255,255,255,.1)}
.smv-stage .smv-side{left:0;top:auto;width:auto;height:36%;border-top:1px solid rgba(255,255,255,.1)}
.smv-stage .smv-box{left:3%;right:3%;bottom:38%;max-height:calc(62% - 90px)}
.smv-stage .smv-status{display:none}
.smv-stage .smv-pill{top:50px;left:50%}
.smv-stage .smv-logview{padding:52px 4% 4%}}`;
  const root = document.createElement('div');
  root.className = 'smv-root';
  const css = document.createElement('style');
  css.textContent = CSS;

  const panel = document.createElement('div');
  panel.className = 'smv-panel' + (staged ? ' smv-stage' : '');
  const blur = document.createElement('div'); // the same picture, blurred and dimmed, behind a picture that does not fit the window's shape
  blur.className = 'smv-blur';
  blur.hidden = true;
  const pimg = document.createElement('img');
  pimg.hidden = true;
  const stageError = (img) => { if (hosted && adapter.onStageError) adapter.onStageError(img.getAttribute('src')); };
  pimg.onerror = () => { pimg.hidden = true; stageError(pimg); }; // keep the text box when the scene image fails
  const setSrc = (u) => {
    if ((pimg.getAttribute('src') || '') === u) return;
    pimg.src = u;
    blur.style.backgroundImage = 'url(' + JSON.stringify(u) + ')';
  };
  const fit = () => { // fill the window when the picture is close to its shape, else stand it over the blurred copy
    if (!pimg.naturalHeight) return;
    const k = pimg.naturalWidth / pimg.naturalHeight / (innerWidth / innerHeight);
    const fill = k >= 0.8 && k <= 1.25;
    pimg.classList.toggle('smv-fill', fill);
    blur.hidden = fill;
  };
  pimg.onload = () => { fit(); pimg.animate({ opacity: [0, 1] }, 400); };
  const sprite = document.createElement('img'); // the cut-out character standing over the room picture
  sprite.className = 'smv-sprite';
  sprite.hidden = true;
  sprite.onload = () => sprite.animate({ opacity: [0, 1] }, 400);
  if (hosted) sprite.onerror = () => { sprite.hidden = true; stageError(sprite); };
  const dot = document.createElement('span'); // self-test status: do the site hooks (read, send, swipe) still work?
  dot.className = 'smv-dot';
  dot.textContent = '●';
  dot.hidden = true;
  // VN text box: lines typed out at 45 chars/s; click or Space finishes a line, then goes to the next.
  // Behaviour modelled on CicaTavern web/vn.js (AGPL-3.0, github.com/Shikasar7/CicaTavern); no code copied.
  const box = document.createElement('div');
  box.className = 'smv-box smv-cg'; // smv-cg: only the menu shows (no line yet, or a creator picture is on screen)
  const vname = document.createElement('div');
  vname.className = 'smv-name';
  const vtext = document.createElement('div');
  vtext.className = 'smv-text';
  const more = document.createElement('span');
  more.className = 'smv-more';
  more.textContent = '▼';
  const bar = document.createElement('div'); // the reply bar under the box: always there when the site can send
  bar.className = 'smv-bar';
  bar.hidden = true;
  bar.dataset.needs = 'send';
  const input = document.createElement('input');
  input.className = 'smv-in';
  input.placeholder = 'Say something... (Enter)';
  const sendBtn = Object.assign(document.createElement('button'), { className: 'smv-send', textContent: 'Send' });
  bar.append(input, sendBtn);
  let sayMode = 'say'; // the stage's Say/Do switch; Do sends the line as an action in stars
  const noteEl = document.createElement('div'); // "No picture: <reason>" when the proxy could not make one
  noteEl.className = 'smv-note';
  noteEl.hidden = true;
  const menu = document.createElement('div');
  menu.className = 'smv-menu';
  menu.onmousedown = (e) => e.preventDefault(); // a clicked button must not keep the focus: Space/Enter would press it again
  const mkBtn = (cls, text, title, needs) => {
    const b = Object.assign(document.createElement('button'), { className: cls, textContent: text, title, hidden: !!needs });
    if (needs) b.dataset.needs = needs; // shown only when the adapter has this method
    return b;
  };
  const mk = (tag, cls, text = '') => Object.assign(document.createElement(tag), { className: cls, textContent: text });
  const autoBtn = mkBtn('smv-auto', 'AUTO', 'Read on by itself; stops when you can choose'), skipBtn = mkBtn('smv-skip', 'SKIP', 'Show the rest of this reply at once');
  const logBtn = mkBtn('smv-log', 'LOG', 'Read the lines so far', 'history');
  const mapBtn = mkBtn('smv-mapbtn', 'MAP', 'See the story so far and go back to an earlier scene', 'history');
  const actBtn = extras ? mkBtn('smv-act', 'ACT', 'Quick actions: talk, look around, wait, leave', 'send') : null;
  const exportBtn = mkBtn('smv-export', 'Export to ST', 'Save this character for SillyTavern');
  exportBtn.hidden = true;
  const prevBtn = mkBtn('smv-prev', '◀', 'Show the previous version of this reply', 'swipe'), nextBtn = mkBtn('smv-next', '▶', 'Show the next version of this reply (on the newest, write a new one)', 'swipe');
  const redoBtn = mkBtn('smv-redo', '↻', 'Write this reply again', 'regenerate');
  const regenBtn = mkBtn('smv-regen', 'PIC', 'Draw a new picture for this scene');
  regenBtn.hidden = true;
  const hideBtn = mkBtn('smv-hide', 'HIDE', 'Hide the text box (a click brings it back)'), setBtn = mkBtn('smv-set', '⚙', 'Open the REALVN Scene settings', 'openSettings');
  const closeBtn = mkBtn('smv-close', '✕', 'Close this screen');
  menu.append(dot, autoBtn, skipBtn, logBtn, mapBtn, ...(extras ? [actBtn] : []), exportBtn, prevBtn, nextBtn, redoBtn, regenBtn, hideBtn, setBtn, closeBtn);
  // STORY GAME (game_ui.js): MENU, risky answers, notices, THINK. Only the bridge has it; without its routes nothing shows.
  const game = extras && typeof SceneGame !== 'undefined' ? SceneGame.create({
    ask: (path, body, ms) => askGame(path, body, ms), toast: (words, ms) => toast(words, ms), has: (name) => typeof adapter[name] === 'function',
    addText: (line) => { input.value = input.value ? input.value.replace(/\s+$/, '') + ' ' + line : line; syncChoices(); },
    changed: () => syncChoices(), shown: (open) => gameShown(open), writeAgain: async () => { if (await call('regenerate')) chatTick(); },
  }) : null;
  const gameOpen = () => !!game && game.isOpen();
  if (game) {
    menu.insertBefore(game.button, prevBtn);
    menu.insertBefore(game.think, regenBtn);
  }
  const strip = extras ? mk('div', 'smv-strip') : null;
  const whereBtn = extras ? mk('button', 'smv-where') : null;
  const peopleWrap = extras ? mk('span', 'smv-people') : null;
  const helpBtn = extras ? mk('button', 'smv-help', '?') : null;
  const choicesEl = extras ? mk('div', 'smv-choices') : null;
  const chapcard = extras ? mk('div', 'smv-chapcard') : null;
  const chapNum = extras ? mk('div', 'smv-chapnum') : null;
  const chapName = extras ? mk('div', 'smv-chapname') : null;
  const actMenu = extras ? mk('div', 'smv-actmenu') : null;
  const placesView = extras ? mk('div', 'smv-placesview') : null;
  const placesBody = extras ? mk('div', 'smv-placesbody') : null;
  const helpView = extras ? mk('div', 'smv-helpview') : null;
  const helpBody = extras ? mk('div', 'smv-helpbody') : null;
  const tour = extras ? mk('div', 'smv-tour') : null;
  const tourText = extras ? mk('div', 'smv-tourtxt') : null;
  const tourNext = extras ? mk('button', 'smv-tournext', 'Next') : null;
  const tourSkip = extras ? mk('button', 'smv-tourskip', 'Skip tour') : null;
  if (extras) {
    whereBtn.hidden = true;
    whereBtn.title = 'Show the places';
    helpBtn.title = 'What every button does';
    strip.append(whereBtn, peopleWrap, helpBtn);
    strip.onmousedown = (e) => e.preventDefault();
    choicesEl.hidden = true;
    choicesEl.onmousedown = (e) => e.preventDefault();
    chapcard.hidden = true;
    chapcard.append(chapNum, chapName);
    chapcard.onmousedown = (e) => e.preventDefault();
    chapcard.onclick = () => { chapcard.hidden = true; clearTimeout(chapT); };
    actMenu.hidden = true;
    actMenu.onmousedown = (e) => e.preventDefault();
    placesView.hidden = true;
    placesView.append(placesBody);
    placesView.onclick = (e) => { if (!e.target.closest('.smv-scene')) closePlaces(); };
    helpView.hidden = true;
    helpView.append(helpBody);
    helpView.onclick = (e) => { if (!e.target.closest('.smv-helpbody')) closeHelp(); };
    tour.hidden = true;
    tour.onmousedown = (e) => e.preventDefault();
    tour.append(tourText, tourNext, tourSkip);
  }
  box.append(vname, vtext, more, menu, ...(extras ? [actMenu] : []));
  // CONNECTION LIGHTS. A check only asks the bridge (GET /v1/scene/setup): it never sends anything to the model.
  const LIGHTS = ['model', 'bridge', 'pictures'];
  const lightsEl = extras ? mk('span', 'smv-lights') : null, lightCard = extras ? mk('div', 'smv-lightcard') : null;
  const GREY = { state: 'unknown', why: '' };
  let lights = { model: GREY, bridge: GREY, pictures: GREY }, lightsUp = false, checking = false, recheck = false, lightT = null;
  const lightBtns = {};
  if (extras) {
    lightsEl.hidden = lightCard.hidden = true;
    lightsEl.onmousedown = lightCard.onmousedown = (e) => e.preventDefault();
    for (const k of LIGHTS) {
      lightBtns[k] = mk('button', 'smv-light', '● ' + SMV_HELP.conn.name[k]);
      lightBtns[k].dataset.light = k;
      lightBtns[k].onclick = () => { lightCard.hidden = false; checkLights(); };
      lightsEl.append(lightBtns[k]);
    }
    if (!staged) strip.insertBefore(lightsEl, helpBtn);
  }
  const drawLights = () => {
    const t = SMV_HELP.conn;
    for (const k of LIGHTS) {
      const b = lightBtns[k], words = t.name[k] + ': ' + t.state[lights[k].state];
      b.dataset.state = lights[k].state;
      b.title = words;
      b.setAttribute('aria-label', words);
    }
    const red = LIGHTS.filter((k) => lights[k].state === 'failed');
    const shown = red.length ? red : LIGHTS.filter((k) => lights[k].state !== 'ok');
    const why = (k) => {
      if (lights[k].state !== 'failed') return lights.bridge.state === 'failed' ? t.behind : t.unknown[k];
      return Object.hasOwn(t[k], lights[k].why) ? t[k][lights[k].why] : t[k][k === 'model' ? 'other' : k === 'bridge' ? 'down' : 'failed'];
    };
    const retry = mk('button', 'smv-lightretry', t.retry), shut = mk('button', 'smv-lightshut', '✕');
    retry.onclick = checkLights;
    shut.title = 'Close';
    shut.onclick = () => { lightCard.hidden = true; };
    lightCard.replaceChildren(mk('b', '', t.title),
      ...(shown.length ? shown.map((k) => mk('p', '', t.name[k] + ': ' + why(k))) : [mk('p', '', t.all)]), retry, shut);
  };
  const readLights = (r) => {
    const bad = (why) => ({ state: 'failed', why });
    let j = null;
    if (r && r.status === 200) try { j = JSON.parse(r.text); } catch { /* not the bridge */ }
    if (!j || typeof j !== 'object') return { model: GREY, bridge: bad(r && r.status === 401 ? 'key' : 'down'), pictures: GREY };
    const part = (p) => (p && (p.state === 'ok' || p.state === 'failed') ? p : GREY); // an older bridge has neither
    return { model: part(j.model), bridge: { state: 'ok', why: '' }, pictures: j.comfyui === false ? bad('down') : part(j.pictures) };
  };
  async function checkLights() {
    clearTimeout(lightT);
    if (!lightsUp) return;
    if (checking) { recheck = true; return; } // one at a time; whatever asked meanwhile gets one more afterwards
    const to = endpoint();
    if (!to) return;
    checking = true;
    let limit, r = null;
    try {
      r = await Promise.race([adapter.request({ method: 'GET', url: to.base + '/v1/scene/setup', headers: to.headers, timeout: 10000 }),
        new Promise((_, no) => { limit = setTimeout(() => no(new Error('no answer')), 10000); })]);
    } catch { /* the bridge light says it */ }
    clearTimeout(limit);
    checking = false;
    lights = readLights(r);
    drawLights();
    if (recheck) { recheck = false; checkLights(); return; }
    if (lightsUp && !document.hidden && LIGHTS.some((k) => lights[k].state === 'failed')) lightT = setTimeout(checkLights, 30000);
  }
  function syncLights() { // checks once when the screen opens; no timer while it is shut or the switch is off
    if (!extras) return;
    const on = storageGet('smv-lights') !== '0';
    const up = on && running && !!loaded && root.dataset.mode === 'vn' && !panel.hidden && panel.classList.contains('smv-on');
    lightsEl.hidden = !on;
    if (!up) { lightCard.hidden = true; clearTimeout(lightT); }
    if (up === lightsUp) return;
    lightsUp = up;
    if (up) { drawLights(); checkLights(); }
  }
  const onSeen = () => {
    if (document.hidden) clearTimeout(lightT);
    else if (LIGHTS.some((k) => lights[k].state === 'failed')) checkLights();
  };
  // STAGE skin (adapter.layout === 'stage'): the controls move to a right rail and a side panel; the same buttons and handlers do the work.
  const ICONS = { // 24x24 line icons
    log: '<path d="M4 6h16M4 12h16M4 18h10"/>', save: '<path d="M5 4h11l3 3v13H5z"/><path d="M8 4v5h7V4M8 20v-6h8v6"/>',
    album: '<path d="M4 5h16v14H4z"/><path d="M4 16l5-5 4 4 3-3 4 4"/>', map: '<path d="M9 4L3 6v14l6-2 6 2 6-2V4l-6 2zM9 4v14M15 6v14"/>',
    settings: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    hide: '<path d="M3 3l18 18M10.6 6.1A9 9 0 0 1 12 6c5 0 9 6 9 6a15 15 0 0 1-3 3.6M6.4 7.6C4.1 9.3 3 12 3 12s4 6 9 6a8.6 8.6 0 0 0 3-.5"/>',
    help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.4-1 .9-1 1.7M12 17h.01"/>',
    auto: '<path d="M5 5l7 7-7 7zM13 5l7 7-7 7z"/>', close: '<path d="M5 5l14 14M19 5L5 19"/>' };
  const railEl = staged ? mk('div', 'smv-rail') : null, sideEl = staged ? mk('div', 'smv-side') : null;
  const statusEl = staged ? mk('div', 'smv-status') : null, pillEl = staged ? mk('div', 'smv-pill') : null;
  let stPlace, stTime, stPeople, autoSide;
  if (staged) {
    railEl.onmousedown = sideEl.onmousedown = (e) => { if (!e.target.closest('input')) e.preventDefault(); }; // a clicked button must not keep the focus
    for (const [act, title, go, needs] of [['log', 'Log: read the lines so far', () => logBtn.click(), 'history'], ['save', 'Save and load', () => openSaves(), 'listSaves'],
      ['album', 'Album', () => openAlbum(), 'album'], ['map', 'Story map', () => mapBtn.click(), 'history'], ['settings', 'Settings', () => openSettingsPane()],
      ['help', 'Help: what every button does', () => openHelp()], ['hide', 'Hide the text (a click brings it back)', () => hideBtn.click()],
      ['auto', 'Auto: read on by itself', () => autoBtn.click()], ['close', 'Close this screen', () => closeBtn.click()]]) {
      const b = mk('button', 'smv-rb');
      b.dataset.act = act;
      b.title = title;
      b.setAttribute('aria-label', title);
      b.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true">' + ICONS[act] + '</svg>';
      if (needs) b.dataset.needs = needs;
      b.onclick = go; // Save and Album show only when the adapter has listSaves / album (data-needs)
      railEl.append(b);
    }
    if (game) {
      const b = mk('button', 'smv-rb', '\u2630');
      b.dataset.act = 'game';
      b.title = 'Menu: the story game';
      b.setAttribute('aria-label', b.title);
      b.hidden = true;
      b.onclick = () => game.open();
      game.extra.push(b);
      railEl.insertBefore(b, railEl.querySelector('[data-act=help]'));
    }
    autoSide = mk('button', 'smv-autoside', 'Auto');
    autoSide.title = 'Read on by itself; stops when you can choose';
    autoSide.onclick = () => autoBtn.click();
    const saydo = mk('div', 'smv-saydo');
    for (const m of ['Say', 'Do']) {
      const b = mk('button', m === 'Say' ? 'smv-active' : '', m);
      b.setAttribute('aria-pressed', m === 'Say' ? 'true' : 'false');
      b.onclick = () => {
        sayMode = m.toLowerCase();
        for (const o of saydo.children) { o.classList.toggle('smv-active', o === b); o.setAttribute('aria-pressed', o === b ? 'true' : 'false'); }
        input.placeholder = m + ' something... (Enter)';
      };
      saydo.append(b);
    }
    const inrow = mk('div', 'smv-inrow'); // the reply row, in the side panel in place of the bottom bar
    inrow.hidden = true;
    inrow.dataset.needs = 'send';
    inrow.append(saydo, input, sendBtn);
    stPlace = mk('div', 'smv-stplace');
    stTime = mk('div', 'smv-sttime');
    stPeople = mk('div', 'smv-stpeople');
    const stRel = mk('div', 'smv-strel'); // the relationship stage will fill this
    stRel.hidden = true;
    statusEl.hidden = pillEl.hidden = true;
    statusEl.append(stPlace, stTime, stPeople, stRel);
    sideEl.append(lightsEl, choicesEl, autoSide, inrow);
  }
  const toastBox = mk('div', 'smv-toasts'); // core.toast(): short notes stacked top right, in every layout
  const mkPane = (cls) => { const v = mk('div', 'smv-pane ' + cls); v.hidden = true; return v; };
  const settingsPane = mkPane('smv-settings'), savesPane = mkPane('smv-saves'), albumPane = mkPane('smv-album');
  const storySlot = mk('div', 'smv-story-settings'); // G1c's per-story settings go here
  storySlot.hidden = true;
  const cardEl = mk('div', 'smv-charcard'); // a tapped sprite: name, outfit, expression (meters and memory rows come later)
  cardEl.hidden = true;
  const confirmEl = mk('div', 'smv-confirm'); // before a log rewind
  confirmEl.hidden = true;
  const confirmYes = mk('button', 'smv-confirm-yes', 'Redo from here'), confirmNo = mk('button', 'smv-confirm-no', 'Cancel');
  const confirmBtns = mk('div', 'smv-noticebtns');
  confirmBtns.append(confirmYes, confirmNo);
  confirmEl.append(mk('p', 'smv-confirmtext', 'Go back to this line? Everything after it is taken out of the story.'), confirmBtns);
  const logview = document.createElement('div'); // LOG: this chat's past lines, over the picture
  logview.className = 'smv-logview';
  logview.hidden = true;
  const mapview = mk('div', 'smv-mapview'); // MAP: this chat's scenes, where-next ideas and the planned arc, over the picture
  mapview.hidden = true;
  const mapbody = mk('div', 'smv-mapbody');
  const card = mk('div', 'smv-scenecard'); // a past scene: picture, title, summary, Go back here
  card.hidden = true;
  const notice = mk('div', 'smv-notice'); // before a jump back: what a branch is
  notice.hidden = true;
  const tick = Object.assign(document.createElement('input'), { type: 'checkbox' });
  const tickLabel = mk('label', 'smv-tick');
  tickLabel.append(tick, " Don't show this again");
  const branchYes = mk('button', 'smv-branchyes', 'Branch'), branchNo = mk('button', 'smv-branchno', 'Cancel');
  const noticeBtns = mk('div', 'smv-noticebtns');
  noticeBtns.append(branchYes, branchNo);
  notice.append(mk('p', 'smv-noticetext', 'Going back makes a branch: the site copies this chat up to the start of this scene into a new chat and opens it. Your current chat stays as it is.'), tickLabel, noticeBtns);
  mapview.append(mapbody, card);
  const overlay = mk('div', 'smv-overlay');
  const cast = mk('div', 'smv-cast'); // the people standing over the room picture, one img.smv-sprite[data-who] each
  cast.hidden = true;
  const tint = mk('div', 'smv-tint'); // night / dusk / dawn light over the picture
  tint.dataset.tint = '';
  const wcv = mk('canvas', 'smv-weather'); // rain, snow, petals or steam drawn over the picture
  wcv.dataset.fx = '';
  wcv.dataset.count = '0';
  const ring = mk('div', 'smv-ring'); // a picture is being painted: on the stage's rail, else top right
  ring.title = 'Painting a picture';
  if (staged) railEl.prepend(ring);
  new MutationObserver(() => panel.classList.toggle('smv-waiting', !noteEl.hidden && /^(Drawing: |Picture queued)/.test(noteEl.textContent)))
    .observe(noteEl, { childList: true, characterData: true, subtree: true, attributes: true, attributeFilter: ['hidden'] }); // the last picture stays, blurred, while the next one paints
  panel.append(blur, pimg, sprite, ...(extras ? [cast, tint, wcv] : []), box, bar, ...(extras && !staged ? [ring] : []), ...(staged ? [statusEl, pillEl, sideEl, railEl] : []), ...(hosted ? [overlay] : []), ...(extras ? [strip, ...(staged ? [] : [choicesEl]), chapcard, placesView, helpView, tour, settingsPane, savesPane, albumPane, cardEl, confirmEl] : []), noteEl, logview, mapview, notice);
  if (extras) panel.append(lightCard);
  if (game) panel.append(game.style, game.el);
  panel.hidden = true;
  const btn = document.createElement('button');
  btn.className = 'smv-toggle';
  btn.textContent = 'Scene';
  root.append(css, panel, toastBox, ...(hosted ? [] : [btn])); // a host with its own stage has its own way back in (setOpen)

  // origin/key come from the adapter on every use (a site may ask for them only when first needed)
  const endpoint = () => {
    const origin = adapter.settings.origin; // read first: a site that asks the user stops here when it gets nothing
    const key = origin && adapter.settings.key;
    return origin && key ? { base: origin, headers: { Authorization: 'Bearer ' + key } } : null;
  };

  let vn = { lines: [], i: 0 }, typer = null, pending = '', loaded = '', settle, scene = '', spriteUrl = '', appeared = 0, sceneAt = 0;
  let unsub = null, unstage = null, regenActive = false, running = false, waiting = null, testTimer = null, hostHidden = null, auto = false, autoT = null, goneT = null;
  let storyView = null, chapterSeen, chapT = null, choiceList = [], rewindAt = null;
  const onPicture = () => vn.lines.length && vn.lines[vn.i].kind === 'picture';
  // PICTURES: the cast (people with a sprite, in spots), the weather and light over the picture. All layouts but a host's own stage.
  let castPeople = [], spotMap = {}, fxCalm = false, multiOn = false, fullPic = false, sceneInfo = {}, fxT = null, fxNow = '', parts = [], weatherRaf = 0;
  const calm = () => { // camera moves, slides and particles off: the Motion setting (smv-motion on / off), else what the system asks (Auto)
    const m = storageGet('smv-motion');
    return m === 'on' ? false : m === 'off' ? true : !!(window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches);
  };
  const wordsOfName = (s) => String(s || '').toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
  const sameWho = (a, b) => { const w = new Set(wordsOfName(a)); return wordsOfName(b).some((x) => w.has(x)); };
  const syncSingle = () => { sprite.hidden = !spriteUrl || onPicture() || multiOn; }; // the one cut-out of /v1/scene/last stands only when no person has a sprite
  const leaves = (e) => {
    e.dataset.leaving = '1';
    if (!calm()) e.animate({ opacity: [1, 0], translate: ['0 0', '-40px 0'] }, { duration: 300, fill: 'forwards' });
    setTimeout(() => e.remove(), calm() ? 0 : 300);
  };
  const drawCast = () => {
    if (!extras) return;
    const names = castPeople.map((p) => p.name);
    const exact = String(vn.speaker || '').trim().toLowerCase();
    const who = castPeople.find((p) => String(p.name).trim().toLowerCase() === exact) || castPeople.find((p) => sameWho(p.name, vn.speaker)); // the exact name first, a shared word only as a fallback
    const line = vn.lines[vn.i];
    const talking = !!who && !!line && line.kind !== 'narration' && line.kind !== 'picture';
    spotMap = SceneStage.spots(names, who ? who.name : '', spotMap);
    multiOn = !!names.length;
    syncSingle();
    cast.hidden = !!onPicture() || fullPic;
    const have = [...cast.children].filter((e) => !e.dataset.leaving);
    for (const e of have) if (!spotMap[e.dataset.who]) leaves(e);
    for (const p of castPeople) {
      const spot = spotMap[p.name];
      if (!spot) continue;
      let e = have.find((x) => x.dataset.who === p.name);
      if (!e) {
        e = mk('img', 'smv-sprite');
        e.dataset.who = p.name;
        e.alt = '';
        e.onerror = () => e.remove();
        cast.append(e);
        if (!calm()) e.animate({ opacity: [0, 1], translate: ['40px 0', '0 0'] }, 300);
      }
      if (e.getAttribute('src') !== p.sprite) e.src = p.sprite;
      e.className = 'smv-sprite smv-at-' + spot + (talking ? (p === who ? ' smv-speaking' : ' smv-dim') : '');
    }
  };
  const FX_COUNT = { rain: 120, snow: 90, petals: 45, steam: 36 }; // at most 120 particles
  const tickWeather = () => {
    weatherRaf = 0;
    if (!parts.length || !running || panel.hidden || !panel.offsetWidth) return; // stopped; runWeather starts it again
    const w = Math.max(1, panel.offsetWidth >> 1), h = Math.max(1, panel.offsetHeight >> 1);
    if (wcv.width !== w || wcv.height !== h) { wcv.width = w; wcv.height = h; }
    const g = wcv.getContext('2d');
    g.clearRect(0, 0, w, h);
    g.beginPath();
    for (const p of parts) {
      if (fxNow === 'rain') { p.y += 0.02 + 0.02 * p.v; p.x -= 0.004; }
      else if (fxNow === 'snow') { p.y += 0.002 + 0.003 * p.v; p.x += (p.v - 0.5) * 0.002; }
      else if (fxNow === 'petals') { p.y += 0.003 + 0.003 * p.v; p.x += 0.002 + 0.002 * p.v; }
      else { p.y -= 0.002 + 0.003 * p.v; p.x += (p.v - 0.5) * 0.001; }
      p.x = (p.x + 1) % 1;
      p.y = (p.y + 1) % 1;
      const X = p.x * w, Y = p.y * h;
      if (fxNow === 'rain') { g.moveTo(X, Y); g.lineTo(X - 2, Y + 8 + 6 * p.v); }
      else if (fxNow === 'steam') { g.fillStyle = 'rgba(255,255,255,' + (0.04 + 0.1 * p.y) + ')'; g.beginPath(); g.arc(X, Y, 8 + 14 * p.v, 0, 6.3); g.fill(); }
      else { g.moveTo(X + 1 + 2 * p.v, Y); g.arc(X, Y, 1 + 2 * p.v, 0, 6.3); }
    }
    if (fxNow === 'rain') { g.strokeStyle = 'rgba(190,210,255,.55)'; g.stroke(); }
    else if (fxNow !== 'steam') { g.fillStyle = fxNow === 'snow' ? 'rgba(255,255,255,.85)' : 'rgba(255,170,200,.8)'; g.fill(); }
    weatherRaf = requestAnimationFrame(tickWeather);
  };
  const runWeather = () => { if (!weatherRaf && parts.length && running) weatherRaf = requestAnimationFrame(tickWeather); };
  const syncWeather = () => {
    if (!extras) return;
    const line = vn.lines[vn.i];
    const w = SceneStage.weather({ place: sceneInfo.place, time: sceneInfo.time, text: line && line.text });
    tint.dataset.tint = w.tint;
    wcv.dataset.fx = w.fx;
    if (w.fx !== fxNow || fxCalm !== calm()) {
      fxNow = w.fx;
      fxCalm = calm();
      parts = w.fx && !fxCalm ? Array.from({ length: FX_COUNT[w.fx] }, () => ({ x: Math.random(), y: Math.random(), v: Math.random() })) : [];
    }
    wcv.dataset.count = String(parts.length);
    if (!parts.length) wcv.getContext('2d').clearRect(0, 0, wcv.width, wcv.height);
    runWeather();
  };
  const READ = { speed: { slow: 25, normal: 45, fast: 90, instant: 0 }, delay: { short: 0.5, normal: 1, long: 2 }, size: { small: 0.85, normal: 1, large: 1.25 } }; // the Reading choices on the ? card: letters per second, AUTO pause factor, text size factor
  const readPrefs = () => { // the names saved in smv-read; unreadable or unknown ones (and the host's own screen, which has no choice) give normal
    let r = null;
    if (extras) { try { r = JSON.parse(storageGet('smv-read')); } catch { /* defaults */ } }
    const pick = (k) => (r && typeof r === 'object' && Object.hasOwn(READ[k], r[k]) ? r[k] : 'normal');
    return { speed: pick('speed'), delay: pick('delay'), size: pick('size') };
  };
  const autoNext = () => { // AUTO: a finished line (or a picture step, 3 s) goes on by itself; the reply's last line stays; nothing moves unseen
    clearTimeout(autoT);
    if (!auto || typer || !vn.lines.length || vn.i >= vn.lines.length - 1 || !panel.offsetWidth || gameOpen()) return;
    const base = storageGet('smv-auto-speed') === null ? 1200 : SceneStage.readSettings(storageGet).autoSpeed; // the pause before reading on
    autoT = setTimeout(advance, onPicture() ? 3000 : Math.min(6000, base + 25 * vn.lines[vn.i].text.length) * READ.delay[readPrefs().delay]);
  };
  const finishLine = () => {
    clearInterval(typer);
    typer = null;
    vtext.textContent = vn.lines[vn.i].text;
    more.hidden = vn.i >= vn.lines.length - 1;
    syncChoices();
    autoNext();
  };
  const applyReading = () => { // the reader's settings (font size, outline, panel opacity), read again at every line
    const s = SceneStage.readSettings(storageGet), o = s.outline;
    panel.classList.toggle('smv-calm', calm());
    panel.style.setProperty('--smv-fs', s.fontScale * READ.size[readPrefs().size]);
    panel.style.setProperty('--smv-pa', s.panelOpacity);
    panel.style.setProperty('--smv-shadow', (o ? [[1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [-1, -1], [1, -1], [-1, 1]].map(([x, y]) => x * o + 'px ' + y * o + 'px 0 #000').join(',') + ',' : '') + '0 2px 8px rgba(0,0,0,.8)');
  };
  const showLine = () => {
    const line = vn.lines[vn.i];
    applyReading();
    clearInterval(typer);
    clearTimeout(autoT);
    typer = null;
    box.classList.toggle('smv-cg', line.kind === 'picture'); // a creator picture is a step of its own: shown full, only the menu over it
    pimg.hidden = line.kind === 'picture' ? false : !scene;
    setSrc(line.kind === 'picture' ? line.src : scene);
    syncSingle(); // no cut-out standing in front of a creator picture
    drawCast();
    syncWeather();
    if (line.kind === 'picture') { syncChoices(); autoNext(); return; }
    const fx = SceneStage.lineFx(line.text); // an impact or a surprise: the picture shakes or bounces for half a second
    panel.classList.remove('smv-shake', 'smv-bounce');
    if (fx) { panel.classList.add('smv-' + fx); clearTimeout(fxT); fxT = setTimeout(() => panel.classList.remove('smv-shake', 'smv-bounce'), 500); }
    vname.textContent = vn.speaker;
    vname.style.color = SceneStage.nameColor(vn.speaker);
    vname.hidden = line.kind === 'narration';
    vtext.className = 'smv-text smv-' + line.kind;
    vtext.textContent = '';
    more.hidden = true;
    const chars = Array.from(line.text); // whole emoji, never half a surrogate pair
    let n = 0;
    const base = storageGet('smv-text-speed') === null ? 1000 / 45 : SceneStage.readSettings(storageGet).textSpeed; // ms per letter; 0 = the whole line at once
    const cps = READ.speed[readPrefs().speed], delay = cps ? base * (45 / cps) : 0; // the Reading choice scales it; instant = the whole line
    if (delay <= 0) { finishLine(); return; }
    typer = setInterval(() => { vtext.textContent = chars.slice(0, ++n).join(''); if (n >= chars.length) finishLine(); }, delay);
    syncChoices();
  };
  const advance = () => {
    if (!vn.lines.length) return;
    if (onPicture()) { if (vn.i < vn.lines.length - 1) { vn.i += 1; showLine(); } }
    else if (typer) finishLine();
    else if (vn.i < vn.lines.length - 1) { vn.i += 1; showLine(); }
  };
  const next = () => { // HIDE: the first click or Space only brings the box back
    if (panel.classList.contains('smv-boxoff')) { panel.classList.remove('smv-boxoff'); syncChoices(); }
    else advance();
  };
  panel.onclick = (e) => {
    if (extras) {
      if (!actMenu.hidden && !e.target.closest('.smv-actmenu, .smv-act')) actMenu.hidden = true;
      if (!placesView.hidden && !e.target.closest('.smv-placesview, .smv-where')) closePlaces();
    }
    if (!e.target.closest('.smv-menu, .smv-bar, .smv-overlay, .smv-lightcard, .smv-logview, .smv-mapview, .smv-strip, .smv-choices, .smv-actmenu, .smv-rail, .smv-side, .smv-pane, .smv-charcard, .smv-confirm, .smv-placesview, .smv-chapcard, .smv-helpview, .smv-tour, .smv-roam, .smv-notice')) next();
  }; // anywhere on the screen
  const markAuto = () => { if (staged) for (const b of [autoSide, railEl.querySelector('[data-act=auto]')]) b.classList.toggle('smv-active', auto); };
  autoBtn.onclick = () => { auto = autoBtn.classList.toggle('smv-active'); markAuto(); autoNext(); };
  skipBtn.onclick = () => { // the rest of the reply at once, in one block
    if (!typer && vn.i >= vn.lines.length - 1) return; // already showing the last line (a second press would drop the earlier ones)
    const from = vn.lines.findIndex((l, k) => k >= vn.i && l.kind !== 'picture');
    if (from < 0) return;
    vn.i = from;
    showLine();
    clearInterval(typer);
    typer = null;
    const rest = vn.lines.slice(from);
    vtext.className = 'smv-text';
    vtext.replaceChildren(...rest.map((l) => Object.assign(document.createElement('div'), { className: 'smv-' + l.kind, textContent: l.text })));
    vname.hidden = rest.every((l) => l.kind === 'narration');
    vn.i = vn.lines.length - 1;
    syncChoices();
  };
  hideBtn.onclick = () => { panel.classList.add('smv-boxoff'); syncChoices(); };
  logview.onclick = () => { logview.hidden = true; syncChoices(); };
  logBtn.onclick = () => {
    if (!logview.hidden) { logview.hidden = true; syncChoices(); return; }
    let rows;
    try { rows = adapter.history(); } catch (e) { noteEl.textContent = 'Not done: ' + (e && e.message || 'history failed'); noteEl.hidden = false; return; }
    logview.replaceChildren(...rows.map((h) => {
      const row = document.createElement('div');
      row.className = 'smv-logline';
      row.append(Object.assign(document.createElement('span'), { className: 'smv-logname', textContent: h.speaker }), h.text);
      if (staged && typeof adapter.rewind === 'function' && Number.isInteger(h.index)) {
        const redo = mk('button', 'smv-redofrom', 'Redo from here');
        redo.onclick = (e) => { e.stopPropagation(); rewindAt = h.index; confirmEl.hidden = false; };
        row.append(redo);
      }
      if (extras && typeof adapter.branch === 'function' && (h.char === true || (h.char === undefined && h.speaker === vn.speaker))) { // a character reply: go back to it
        const mark = smvFingerprint(h.text), why = branchWhy(mark);
        const back = mk('button', 'smv-logback', 'Go back here');
        back.disabled = !!why;
        if (why) back.title = why;
        back.onclick = (e) => { e.stopPropagation(); goBack({ mark }); };
        row.append(back);
      }
      return row;
    }));
    logview.hidden = false;
    logview.scrollTop = logview.scrollHeight;
    syncChoices();
  };
  let bgOwned = null, bgPrev = null; // chat mode: the picture is the background of the site's chat area
  const dropBg = () => { if (bgOwned) { [bgOwned.style.backgroundImage, bgOwned.style.backgroundSize, bgOwned.style.backgroundPosition] = bgPrev; bgOwned = null; } };
  const paintBg = () => {
    const el = adapter.backgroundEl && adapter.backgroundEl();
    if (!running || root.dataset.mode !== 'chat' || !scene || !el) { dropBg(); return; }
    if (bgOwned !== el) { dropBg(); bgOwned = el; bgPrev = [el.style.backgroundImage, el.style.backgroundSize, el.style.backgroundPosition]; }
    el.style.backgroundImage = 'url(' + JSON.stringify(scene) + ')';
    el.style.backgroundSize = 'cover';
    el.style.backgroundPosition = 'center';
  };
  const syncHost = () => { // the site's own chat stays hidden while the screen is open with something on it
    syncLights();
    if (!adapter.hostChat) return;
    const hide = running && root.dataset.mode === 'vn' && !panel.hidden && panel.classList.contains('smv-on');
    if (hide !== hostHidden) { hostHidden = hide; adapter.hostChat(hide); }
  };
  const setSprite = (url) => { // the cut-out standing over the room picture ('' = none)
    spriteUrl = url;
    if (url && (sprite.getAttribute('src') || '') !== url) sprite.src = url;
    syncSingle();
  };
  const setScene = (url) => { // a new scene picture (regen, polled, or found in the chat by the site): a full picture, so no cut-out
    scene = url;
    sceneAt = Date.now();
    noteEl.hidden = true;
    if (!onPicture()) { setSrc(scene); pimg.hidden = false; }
    setSprite('');
    regenBtn.hidden = hosted; // PIC redraws the proxy's last picture, which may belong to another chat
    panel.hidden = false;
    paintBg();
    syncHost();
    runWeather();
  };
  const setStage = (s) => { // a host's own stage: {scene, sprite}
    if (s.scene) setScene(s.scene);
    else { scene = ''; if (!onPicture()) pimg.hidden = blur.hidden = true; }
    setSprite(s.sprite || '');
  };
  const showShot = (j) => { // an answer of /v1/scene/last or /regen: {url, layer: 'sprite' | 'full', room}. A sprite shot's picture is its room, the cut-out (url) stands over it
    const room = j.layer === 'sprite' && j.room;
    fullPic = j.layer === 'full'; // a full picture already has its people in it: the cast does not stand over it
    setScene(room || j.url);
    drawCast(); // the same room is the same src: setSrc leaves it alone, so it does not fade in again
    setSprite(room ? j.url : '');
    if (j.layer === 'sprite' && multiOn && loaded) askStory(loaded, 0); // the cast hides this cut-out: get her into it now
  };
  const regen = async () => {
    if (regenActive) return;
    const to = endpoint();
    if (!to) return;
    regenActive = true;
    regenBtn.disabled = true;
    regenBtn.textContent = '⟳';
    try {
      const r = await adapter.request({ method: 'POST', url: to.base + '/v1/scene/regen', headers: to.headers, timeout: 330000 });
      if (r.status === 200) {
        const j = JSON.parse(r.text);
        if (j.url) showShot(j);
      } else {
        try { const j = JSON.parse(r.text); noteEl.textContent = 'No picture: ' + (j.error?.message || 'regen failed'); } catch { noteEl.textContent = 'No picture: regen failed'; }
        noteEl.hidden = false;
      }
    } catch { noteEl.textContent = 'No picture: regen failed'; noteEl.hidden = false; }
    finally { regenActive = false; regenBtn.disabled = false; regenBtn.textContent = 'PIC'; checkLights(); }
  };
  regenBtn.onclick = regen;
  const onKey = (e) => {
    if (roaming || e.repeat || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || !panel.offsetWidth) return; // the roam screen has its own keys
    if (e.key === 'Escape') { // one layer at a time: ACT, Places, the branch notice, the scene card, the map, then the log
      if (gameOpen()) game.close();
      else if (extras && !confirmEl.hidden) confirmEl.hidden = true;
      else if (extras && !cardEl.hidden) cardEl.hidden = true;
      else if (extras && panes.some((v) => !v.hidden)) { for (const v of panes) v.hidden = true; syncChoices(); }
      else if (extras && !actMenu.hidden) actMenu.hidden = true;
      else if (extras && !placesView.hidden) closePlaces();
      else if (extras && !helpView.hidden) closeHelp();
      else if (!notice.hidden) notice.hidden = true;
      else if (!card.hidden) card.hidden = true;
      else if (!mapview.hidden) closeMap();
      else logview.hidden = true;
      return;
    }
    const inField = !!(e.target.closest && e.target.closest('input, textarea, select, button, a, [role="button"], [contenteditable]:not([contenteditable="false"])'));
    if (staged && !inField && !gameOpen() && hotkey(e)) return;
    if (!logview.hidden || !mapview.hidden || gameOpen() || paneOpen() || (extras && (!placesView.hidden || !actMenu.hidden || !helpView.hidden)) || inField) return;
    if (extras && /^[123]$/.test(e.key) && pickChoice(Number(e.key) - 1)) { e.preventDefault(); return; }
    if (e.code === 'Space' && vn.lines.length) { e.preventDefault(); next(); }
    else if (e.key === 'Enter' && staged && vn.lines.length) { e.preventDefault(); next(); }
    else if (e.key === 'Enter' && adapter.send) { e.preventDefault(); if (!input.disabled) input.focus(); }
  };
  // The proxy renders while the reply streams, so ask it a few times until it has an answer newer than this message.
  const lookForNote = async (key, since) => {
    const missing = () => running && loaded === key && sceneAt < since - 2000;
    try {
      while (Date.now() - since < 930000 && missing()) { // as long as the proxy may take: writer_timeout_s 300 (proxy.py /writer/make) + _poll wait_limit_s * 10 = 600 + 30 margin
        try {
          const to = endpoint();
          if (!to) return;
          const j = JSON.parse((await adapter.request({ method: 'GET', url: to.base + '/v1/scene/last', headers: to.headers })).text);
          const fresh = !!j.new_look && missing(); // the turn changes the outfit, pose or place: the old sprite would show the wrong look while the new one is painted
          const drawing = fresh ? 'Painting the new look…' : j.step === 'waiting' ? 'Picture queued…' : j.step ? 'Drawing: ' + j.step + '…' : ''; // the proxy's GPU step; '' when idle or between steps
          sprite.style.opacity = fresh ? '0' : '';
          if (missing() && (drawing || /^(Drawing: |Picture queued|Painting the new look)/.test(noteEl.textContent))) { noteEl.textContent = drawing; noteEl.hidden = !drawing; }
          if (j.state !== 'none' && j.at * 1000 >= since - 2000) {
            if (j.url && j.url !== scene && j.url !== spriteUrl && missing()) {
              showShot(j);
              if (j.state === 'ok' && j.reason) { noteEl.textContent = j.reason; noteEl.hidden = false; } // shown, but not as the chat says: the proxy says why
            } else if (j.state === 'failed' && missing()) { noteEl.textContent = 'No picture: ' + j.reason; noteEl.hidden = false; }
            checkLights();
            return;
          }
        } catch (e) { return; }
        await new Promise((done) => setTimeout(done, 3000));
      }
    } finally { sprite.style.opacity = ''; } // however it ends, the sprite is never left hidden
  };
  const storageGet = (k) => { try { return localStorage.getItem(k); } catch { return null; } };
  const storageSet = (k, v) => { try { localStorage.setItem(k, v); } catch { /* not saved */ } };
  const postView = async () => { // tell the proxy the mode so VN mode gets wide pictures; it forgets the mode when it restarts
    if (hosted) return;
    const to = endpoint();
    if (!to) return;
    const body = { mode: root.dataset.mode };
    const c = storageGet('smv-choices');
    if (c !== null) body.choices = c;
    const h = storageGet('smv-hint');
    if (h !== null) body.hint = h === '1';
    const rp = storageGet('smv-roam-painting');
    if (rp !== null) body.roam_painting = rp === '1';
    const pp = storageGet('smv-posed-pictures');
    if (pp !== null) body.posed_pictures = pp === '1';
    const pa = storageGet('smv-paint-ahead');
    if (pa !== null) body.paint_ahead = pa === '1';
    const sl = storageGet('smv-same-look');
    if (sl !== null) body.same_look = sl === '1';
    try {
      const r = await adapter.request({ method: 'POST', url: to.base + '/v1/scene/view', headers: { ...to.headers, 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      if (r.status !== 200) throw new Error('HTTP ' + r.status);
    } catch (e) { console.warn('REALVN Scene: the proxy was not told the view mode (pictures stay tall):', e && e.message || e); }
  };
  const setWaiting = (on) => {
    clearTimeout(waiting);
    input.disabled = sendBtn.disabled = on;
    mapbody.querySelectorAll('.smv-nextidea').forEach((b) => { b.disabled = on; }); // the map's ideas are messages too: none while a reply is pending
    if (extras) {
      actMenu.querySelectorAll('.smv-actitem').forEach((b) => { b.disabled = on; });
      placesView.querySelectorAll('.smv-scene').forEach((b) => { b.disabled = on; });
      syncExplore(); // walking sends nothing: EXPLORE does not wait for the reply
    }
    if (on) waiting = setTimeout(() => { setWaiting(false); checkLights(); }, 90000);
    syncChoices();
  };
  const call = async (name, ...args) => {
    try { await adapter[name](...args); } catch (e) { noteEl.textContent = 'Not done: ' + (e && e.message || name + ' failed'); noteEl.hidden = false; return false; }
    return true;
  };
  const sendLine = async () => {
    const typed = input.value;
    const text = SceneStage.sayDo(sayMode, typed);
    if (!text || input.disabled) return;
    setWaiting(true);
    input.value = '';
    const ok = await call('send', text);
    if (!ok) checkLights();
    if (!ok || hosted) setWaiting(false); // a host's send ends with the turn, with or without a reply
    if (!ok && !input.value) { input.value = typed; syncChoices(); } // a failed send keeps what was typed; the note says why
  };
  sendBtn.onclick = sendLine;
  input.addEventListener('input', () => syncChoices());
  // STORY MAP: POST the marks of the page's messages, draw the line the proxy answers with.
  const NOTICE_OFF = 'smv-branch-notice-off';
  const noticeOff = () => { try { return localStorage.getItem(NOTICE_OFF) === '1'; } catch { return false; } }; // unreadable: not silenced
  const silenceNotice = () => { try { localStorage.setItem(NOTICE_OFF, '1'); } catch { /* not saved: the notice comes again next time */ } };
  let mapBusy = false, jumping = false, backTo = null;
  const closeMap = () => { mapview.hidden = card.hidden = notice.hidden = true; syncChoices(); };
  const fail = (why) => { noteEl.textContent = 'Not done: ' + why; noteEl.hidden = false; };
  const drawStatus = () => { // the stage's status panel and pill, from the same story view and people as the strip
    if (!staged) return;
    const j = storyView || {};
    const chapters = Array.isArray(j.chapters) ? j.chapters : [];
    const chapter = chapters.find((c) => c.id === j.chapter);
    const pill = SceneStage.pillText({ chapter: chapter && chapter.name, time: j.time });
    pillEl.textContent = pill;
    pillEl.hidden = !pill;
    stPlace.textContent = j.place || '';
    stTime.textContent = j.time || '';
    stPeople.replaceChildren(...[...peopleWrap.children].map((p) => mk('span', 'smv-stperson', p.textContent)));
    statusEl.hidden = !(j.place || j.time || peopleWrap.children.length);
  };
  const drawStrip = () => {
    if (!extras) return;
    whereBtn.textContent = '';
    peopleWrap.replaceChildren();
    const j = storyView;
    if (!j) { whereBtn.hidden = true; drawStatus(); return; }
    const parts = [];
    if (j.place) parts.push(j.place);
    if (j.time) parts.push(j.time);
    const chapters = Array.isArray(j.chapters) ? j.chapters : [];
    const idx = j.chapter ? chapters.findIndex((c) => c.id === j.chapter) : -1;
    if (idx >= 0) parts.push('Chapter ' + (idx + 1));
    whereBtn.textContent = parts.join(' \u00b7 ');
    whereBtn.hidden = !parts.length;
    const people = Array.isArray(j.people) ? j.people : [];
    const wordsOf = (s) => (String(s || '').toLowerCase().match(/[\p{L}\p{N}]+/gu) || []);
    const speaker = String(vn.speaker || '').trim();
    const addPerson = (name, outfit) => {
      const s = mk('span', 'smv-person', name);
      if (outfit) s.title = outfit;
      peopleWrap.append(s);
    };
    if (speaker) {
      const sw = new Set(wordsOf(speaker));
      const matched = people.some((p) => wordsOf(p.name).some((w) => sw.has(w)));
      if (!matched) addPerson(speaker, '');
    }
    for (const p of people) addPerson(p.name, p.outfit);
    drawStatus();
  };
  const syncChoices = () => {
    if (!extras) return;
    const show = !!(typeof adapter.send === 'function' && storyView && storyView.fresh && Array.isArray(storyView.next) && storyView.next.length
      && storageGet('smv-choices') !== 'off' && !input.disabled && !onPicture() && vn.i >= vn.lines.length - 1 && !typer
      && !panel.classList.contains('smv-boxoff') && input.value === '' && mapview.hidden && logview.hidden && !gameOpen());
    if (show) {
      auto = false;
      autoBtn.classList.remove('smv-active');
      markAuto();
      clearTimeout(autoT);
      const ideas = storyView.next.slice(0, 3).map((t) => SceneStage.splitTone(t)); // the label and the sent line never carry the [tone] tag
      choiceList = ideas.map((p, i) => p.text || String(storyView.next[i]));
      choicesEl.replaceChildren(...ideas.map((p, i) => {
        const b = staged ? mk('button', 'smv-choice') : mk('button', 'smv-choice', '[' + (i + 1) + '] ' + choiceList[i]);
        if (staged) b.append(...(p.tone ? [mk('span', 'smv-tone', p.tone)] : []), mk('span', 'smv-ctext', choiceList[i]));
        const risk = game && game.odds(i + 1);
        if (risk) b.append(mk('span', 'smv-odds', ' (' + risk + ')'));
        b.onclick = () => pickChoice(i);
        return b;
      }));
    } else {
      choiceList = [];
      choicesEl.replaceChildren();
    }
    choicesEl.hidden = !show;
  };
  const sendText = (text) => {
    closeMap();
    setWaiting(true);
    call('send', text).then((ok) => {
      if (!ok) {
        setWaiting(false);
        if (!input.value) { input.value = text; syncChoices(); }
      }
    });
  };
  const pickChoice = (i) => {
    if (!extras || choicesEl.hidden || i < 0 || i >= choiceList.length) return false;
    const ae = document.activeElement;
    if (ae && ae.closest && ae.closest('input, textarea, select, [contenteditable]:not([contenteditable="false"])')) return false;
    const line = choiceList[i];
    if (game && game.odds(i + 1)) { // risky: the dice first; waiting hides the answers, so a second click cannot roll again
      setWaiting(true);
      game.pick(i + 1, line).then((same) => { if (same) sendText(line); else setWaiting(false); });
    } else sendText(line);
    return true;
  };
  const ACTS = [
    { id: 'look', label: 'Look around', line: 'I look around.' },
    { id: 'wait', label: 'Wait a while', line: 'I wait a while.' },
    { id: 'evening', label: 'Until evening', line: 'I wait until evening.' },
    { id: 'morning', label: 'Next morning', line: 'I let the night pass until the next morning.' },
    { id: 'leave', label: 'Leave', line: 'I leave this place.' },
  ];
  const talkNames = () => {
    const people = storyView && Array.isArray(storyView.people) ? storyView.people.map((p) => p && p.name).filter(Boolean) : [];
    const names = people.length ? people : (vn.speaker ? [vn.speaker] : []);
    return [...new Set(names)].slice(0, 3);
  };
  const closeAct = () => { if (extras) actMenu.hidden = true; };
  // FREE ROAM (scene_core/roam.js): EXPLORE walks this chat's painted rooms. Walking asks only the proxy: no chat line, no tokens.
  let roamView = null, roamErr = '', roaming = null;
  const askRoam = async (here, followers, go) => {
    const to = endpoint();
    if (!to) throw new Error('no proxy address');
    const r = await adapter.request({ method: 'POST', url: to.base + '/v1/scene/roam', headers: { ...to.headers, 'Content-Type': 'application/json' }, body: JSON.stringify({ marks: smvPageMarks(adapter.history()), here, ...(followers ? { followers } : {}), ...(go ? { go } : {}) }) });
    let j = null;
    try { j = JSON.parse(r.text); } catch { /* answered with something else: reported below */ }
    if (r.status !== 200 || !j || typeof j !== 'object') throw new Error(j && j.error && j.error.message || 'free roam failed (HTTP ' + r.status + ')');
    roamView = j;
    roamErr = '';
    syncExplore();
    return { ...j, time: storyView && storyView.time || '' };
  };
  const refreshRoam = () => askRoam(null).catch((e) => { roamErr = e && e.message || 'free roam failed'; syncExplore(); });
  // EXPLORE lights up by itself while the ACT menu or the MAP stays open: the painter works meanwhile. Bridge route only, no tokens.
  const ROAM_POLL_MS = 8000;
  let roamPoll = null;
  const pollRoam = () => { // a self-rescheduling timeout, not setInterval: the userscript tests stub setInterval for the page poll
    roamPoll = setTimeout(pollRoam, ROAM_POLL_MS);
    if (!extras || roaming || (actMenu.hidden && mapview.hidden) || (roamView && (roamView.ready || roamView.on === false))) return;
    refreshRoam();
  };
  const exploreWhy = () => {
    if (!storyView || !Array.isArray(storyView.scenes) || !storyView.scenes.length) return SMV_HELP.roamBridge;
    if (roamErr) return 'Not ready: ' + roamErr;
    if (!roamView || !roamView.ready) {
      const area = Object.values(roamView && roamView.areas || {}).find((a) => a && Object.prototype.hasOwnProperty.call(a.places || {}, roamView.here));
      return 'The rooms are still being painted' + (area ? ': ' + SceneRoam.progressText(area) : '');
    }
    return '';
  };
  const syncExplore = () => panel.querySelectorAll('.smv-explore').forEach((b) => { const why = exploreWhy(); b.disabled = !!why; b.title = why || 'Walk room to room in this place'; });
  const leaveRoam = () => { if (!roaming) return; const r = roaming; roaming = null; r.destroy(); syncChoices(); };
  const openRoam = () => {
    if (roaming || exploreWhy()) return;
    closeAct();
    closeMap();
    roaming = SceneRoam.mount(panel, {
      load: () => askRoam(null),
      moved: (id) => askRoam(id),
      follow: (names) => askRoam(null, names), // who comes along (the proxy keeps at most 3)
      travel: (areaId, i) => askRoam(null, undefined, { area: areaId, exit: i }), // an exit: the proxy writes the area behind it
      talk: (name, placeId) => { // the one roam action that writes a chat line
        if (input.disabled) throw new Error('wait for the reply first'); // the roam screen shows this as its note; nothing is sent
        const place = Object.values(roamView && roamView.areas || {}).map((a) => a && a.places && a.places[placeId]).find(Boolean);
        leaveRoam();
        sendText('I find ' + name + ' in the ' + String(place ? place.name : placeId).trim().toLowerCase().replace(/^the\s+/, '') + ' and say hello.');
      },
      leave: leaveRoam,
    });
  };
  const exploreBtn = (cls) => {
    const b = mk('button', cls + ' smv-explore', 'Explore');
    b.onclick = openRoam;
    return b;
  };
  const openAct = () => {
    if (!extras) return;
    const items = [];
    for (const name of talkNames()) {
      const b = mk('button', 'smv-actitem', 'Talk to ' + name);
      b.disabled = input.disabled;
      b.onclick = () => {
        closeAct();
        input.value = 'I turn to ' + name + '. "';
        input.focus();
        try { input.setSelectionRange(input.value.length, input.value.length); } catch { /* not a text field in this browser */ }
        syncChoices();
      };
      items.push(b);
    }
    for (const a of ACTS) {
      const b = mk('button', 'smv-actitem', a.label);
      b.disabled = input.disabled;
      b.onclick = () => { closeAct(); sendText(a.line); };
      items.push(b);
    }
    if (game && game.canRoll()) {
      const b = mk('button', 'smv-actitem', 'Roll dice');
      b.onclick = () => { closeAct(); game.open('now'); };
      items.push(b);
    }
    actMenu.replaceChildren(...items, exploreBtn('smv-actitem'));
    actMenu.hidden = false;
    syncExplore();
    refreshRoam();
  };
  const placeKey = (name) => String(name || '').trim().toLowerCase().split(/\s+/).join(' ');
  const goLine = (name) => {
    const n = String(name || '').trim();
    const keep = /^(the|a|an|her|his|my|our|their)\b/i.test(n) || /^[^\s]+['\u2019]s(?:\s|$)/i.test(n);
    return 'I head to ' + (keep ? n : 'the ' + n) + '.';
  };
  const closePlaces = () => { if (extras) { placesView.hidden = true; syncChoices(); } };
  const goPlace = (name) => { closePlaces(); sendText(goLine(name)); };
  const showPlaces = (places, onPick) => {
    if (!extras) return;
    const list = Array.isArray(places) ? places : [];
    const cross = mk('button', 'smv-mapclose', '✕');
    cross.title = 'Close the places';
    cross.onclick = closePlaces;
    const title = mk('div', 'smv-maptitle', 'PLACES');
    title.append(cross);
    const row = mk('div', 'smv-row');
    const cur = storyView && storyView.place ? placeKey(storyView.place) : '';
    for (const p of list) {
      const name = p && p.name || '';
      const now = !!cur && placeKey(name) === cur;
      const c = mk('button', 'smv-scene' + (now ? ' smv-now' : ''));
      if (p && p.room) {
        const pic = Object.assign(mk('img', 'smv-roompic'), { src: p.room, alt: '' });
        pic.onerror = () => pic.remove();
        c.append(pic);
      }
      c.append(mk('span', 'smv-scenetitle', name));
      if (now) c.append(mk('span', 'smv-scenesum', 'You are here'));
      c.disabled = input.disabled;
      if (!now) c.onclick = () => onPick && onPick(name);
      row.append(c);
    }
    placesBody.replaceChildren(title, row);
    placesView.hidden = false;
  };
  const openPlaces = () => { showPlaces(storyView ? storyView.places : [], goPlace); };
  if (extras) {
    whereBtn.onclick = openPlaces;
    actBtn.onclick = () => { if (actMenu.hidden) openAct(); else closeAct(); };
    helpBtn.onclick = openHelp;
  }
  const chapterCard = () => {
    if (!extras || !storyView) return;
    const j = storyView;
    const id = j.chapter || null;
    const chapters = Array.isArray(j.chapters) ? j.chapters : [];
    const idx = id ? chapters.findIndex((c) => c.id === id) : -1;
    const prev = chapterSeen;
    const first = prev === undefined && Array.isArray(j.scenes) && j.scenes.length === 1;
    const changed = prev !== undefined && prev !== id;
    chapterSeen = id;
    if (idx < 0 || (!first && !changed) || root.dataset.mode === 'chat') return;
    const name = chapters[idx].name || '';
    const theNum = 'Chapter ' + (idx + 1);
    const named = new RegExp('^\\s*chapter\\s+' + (idx + 1) + '\\b', 'i').test(name);
    chapNum.textContent = named ? '' : theNum;
    chapNum.hidden = named;
    chapName.textContent = name;
    chapName.hidden = !name;
    chapcard.hidden = false;
    clearTimeout(chapT);
    chapT = setTimeout(() => { chapcard.hidden = true; }, 2500);
  };
  const takeStory = (j) => {
    if (!extras) return;
    storyView = j;
    castPeople = (Array.isArray(j.people) ? j.people : []).filter((p) => p && p.name && typeof p.sprite === 'string' && p.sprite);
    sceneInfo = { place: j.place, time: j.time };
    drawCast();
    syncWeather();
    refreshRoam();
    drawStrip();
    syncChoices();
    chapterCard();
  };
  function closeHelp() { if (extras) { helpView.hidden = true; syncChoices(); } }
  function openHelp() {
    if (!extras) return;
    const cross = mk('button', 'smv-mapclose', '✕');
    cross.title = 'Close this screen';
    cross.onclick = closeHelp;
    const title = mk('div', 'smv-maptitle', SMV_HELP.title);
    title.append(cross);
    const dl = mk('dl', 'smv-helpdl');
    for (const c of SMV_HELP.controls) {
      if (c.id === 'export' && typeof adapter.exportToSt !== 'function') continue;
      dl.append(mk('dt', '', c.label), mk('dd', '', c.text));
    }
    const parts = [title, dl, mk('p', 'smv-helpsay', SMV_HELP.bridge)];
    let curC = storageGet('smv-choices');
    if (curC !== 'every' && curC !== 'scenes' && curC !== 'off') curC = 'every';
    const chooses = mk('div', 'smv-helpgroup');
    chooses.append(mk('span', 'smv-helphead', SMV_HELP.choices));
    const cBtns = [];
    for (const [v, label] of [['every', 'After every reply'], ['scenes', 'At scene changes'], ['off', 'Off']]) {
      const b = mk('button', 'smv-opt', label);
      b.classList.toggle('smv-active', v === curC);
      b.setAttribute('aria-pressed', v === curC ? 'true' : 'false');
      b.onclick = () => {
        storageSet('smv-choices', v);
        curC = v;
        for (const [btnEl, val] of cBtns) {
          btnEl.classList.toggle('smv-active', val === v);
          btnEl.setAttribute('aria-pressed', val === v ? 'true' : 'false');
        }
        syncChoices();
        if (loaded) postView();
      };
      cBtns.push([b, v]);
      chooses.append(b);
    }
    parts.push(chooses);
    let hintOn = storageGet('smv-hint') !== '0';
    const hintBtn = mk('button', 'smv-opt', SMV_HELP.hint);
    hintBtn.classList.toggle('smv-active', hintOn);
    hintBtn.setAttribute('aria-pressed', hintOn ? 'true' : 'false');
    hintBtn.onclick = () => {
      hintOn = !hintOn;
      storageSet('smv-hint', hintOn ? '1' : '0');
      hintBtn.classList.toggle('smv-active', hintOn);
      hintBtn.setAttribute('aria-pressed', hintOn ? 'true' : 'false');
      if (loaded) postView();
    };
    const hintGroup = mk('div', 'smv-helpgroup');
    hintGroup.append(mk('span', 'smv-helphead', 'Hint'), hintBtn);
    parts.push(hintGroup);
    for (const [store, label, head] of [['smv-roam-painting', SMV_HELP.paint, 'Free roam'], ['smv-posed-pictures', SMV_HELP.posed, 'Poses'], ['smv-paint-ahead', SMV_HELP.ahead, 'Painting ahead'], ['smv-same-look', SMV_HELP.same, 'Art style'], ['smv-lights', SMV_HELP.lights, 'Lights']]) { // on until switched off
      let on = storageGet(store) !== '0';
      const sw = mk('button', 'smv-opt', label);
      sw.classList.toggle('smv-active', on);
      sw.setAttribute('aria-pressed', on ? 'true' : 'false');
      sw.onclick = () => {
        on = !on;
        storageSet(store, on ? '1' : '0');
        sw.classList.toggle('smv-active', on);
        sw.setAttribute('aria-pressed', on ? 'true' : 'false');
        if (store === 'smv-lights') syncLights(); // this screen only: the proxy is not told
        else if (loaded) postView();
      };
      const group = mk('div', 'smv-helpgroup');
      group.append(mk('span', 'smv-helphead', head), sw);
      if (store === 'smv-same-look' && typeof adapter.history === 'function') {
        const anew = mk('button', 'smv-opt', SMV_HELP.newLook); // forget this chat's style: the next new picture picks again
        anew.onclick = async () => {
          const to = endpoint();
          if (!to) return;
          try {
            const r = await adapter.request({ method: 'POST', url: to.base + '/v1/scene/look', headers: { ...to.headers, 'Content-Type': 'application/json' }, body: JSON.stringify({ marks: smvPageMarks(adapter.history()) }) });
            if (r.status !== 200) throw new Error('HTTP ' + r.status);
            toast('The next new picture picks a new look');
          } catch (e) { toast('New look failed: ' + (e && e.message || e)); }
        };
        group.append(anew);
      }
      parts.push(group);
    }
    const readHead = mk('div', 'smv-helpgroup');
    readHead.append(mk('span', 'smv-helphead', 'Reading'));
    parts.push(readHead);
    for (const [key, label] of [['speed', 'Text speed'], ['delay', 'AUTO delay'], ['size', 'Text size']]) { // a change is saved and applied at once
      const row = mk('div', 'smv-helpgroup'), btns = [];
      const mark = () => { const cur = readPrefs()[key]; for (const [o, ov] of btns) { o.classList.toggle('smv-active', ov === cur); o.setAttribute('aria-pressed', ov === cur ? 'true' : 'false'); } };
      row.append(mk('span', 'smv-helphead', label));
      for (const v of Object.keys(READ[key])) {
        const b = mk('button', 'smv-opt', v[0].toUpperCase() + v.slice(1));
        b.onclick = () => { storageSet('smv-read', JSON.stringify({ ...readPrefs(), [key]: v })); mark(); applyReading(); };
        btns.push([b, v]);
        row.append(b);
      }
      mark();
      parts.push(row);
    }
    const reading = mk('button', 'smv-tour-again', 'Reading settings');
    reading.onclick = () => { closeHelp(); openSettingsPane(); };
    parts.push(reading);
    const again = mk('button', 'smv-tour-again', SMV_HELP.again);
    again.onclick = () => { closeHelp(); startTour(); };
    parts.push(again);
    helpBody.replaceChildren(...parts);
    helpView.hidden = false;
  }
  // PANELS: settings, saves, album, the character card, quick save and toasts (the views are in every layout; the rail buttons and hotkeys are the stage's)
  const toast = (text, ms = 2000) => {
    const t = mk('div', 'smv-toast', String(text));
    toastBox.append(t);
    setTimeout(() => t.remove(), ms);
  };
  const panes = [settingsPane, savesPane, albumPane];
  const closePane = (v) => { v.hidden = true; syncChoices(); };
  const paneOpen = () => extras && [...panes, cardEl, confirmEl].some((v) => !v.hidden);
  const showPane = (view, title, ...parts) => {
    for (const v of panes) v.hidden = true;
    logview.hidden = true;
    closeMap();
    actMenu.hidden = true;
    const cross = mk('button', 'smv-mapclose', '✕');
    cross.title = 'Close';
    cross.onclick = () => closePane(view);
    const head = mk('div', 'smv-maptitle', title);
    head.append(cross);
    const body = mk('div', 'smv-helpbody');
    body.append(head, ...parts);
    view.replaceChildren(body);
    view.hidden = false;
    syncChoices();
  };
  for (const v of panes) v.onclick = (e) => { if (!e.target.closest('.smv-helpbody')) closePane(v); };
  const SLIDERS = [['smv-text-speed', 'Text delay in ms per letter (0 = whole line at once)', 0, 80, 1, 'textSpeed'], ['smv-auto-speed', 'Auto-read pause in ms', 500, 6000, 100, 'autoSpeed'],
    ['smv-font-scale', 'Text size', 0.8, 1.6, 0.1, 'fontScale'], ['smv-outline', 'Text outline', 0, 4, 1, 'outline'], ['smv-panel-opacity', 'Panel opacity', 0.2, 0.95, 0.05, 'panelOpacity']];
  function openSettingsPane() {
    if (!extras) return;
    const cur = SceneStage.readSettings(storageGet);
    const rows = SLIDERS.map(([key, label, min, max, step, field]) => {
      const row = mk('label', 'smv-slider'), val = mk('span', 'smv-sliderval', String(cur[field]));
      const r = Object.assign(document.createElement('input'), { type: 'range', min, max, step, value: String(cur[field]) });
      r.dataset.key = key;
      r.oninput = () => { storageSet(key, r.value); val.textContent = r.value; applyReading(); }; // saved on this device and applied at once
      row.append(mk('span', 'smv-sliderlabel', label), r, val);
      return row;
    });
    let motion = storageGet('smv-motion');
    if (motion !== 'on' && motion !== 'off') motion = 'auto';
    const group = mk('div', 'smv-helpgroup'), mBtns = [];
    group.append(mk('span', 'smv-helphead', 'Motion'));
    for (const [v, label] of [['auto', 'Auto (follow the system)'], ['on', 'On'], ['off', 'Off']]) {
      const b = mk('button', 'smv-opt', label);
      b.classList.toggle('smv-active', v === motion);
      b.setAttribute('aria-pressed', v === motion ? 'true' : 'false');
      b.onclick = () => {
        storageSet('smv-motion', v);
        for (const [o, ov] of mBtns) { o.classList.toggle('smv-active', ov === v); o.setAttribute('aria-pressed', ov === v ? 'true' : 'false'); }
        applyReading();
        syncWeather();
      };
      mBtns.push([b, v]);
      group.append(b);
    }
    showPane(settingsPane, 'Settings', ...rows, group, storySlot);
  }
  const quickSave = async () => {
    if (typeof adapter.saveNow !== 'function' || !await call('saveNow', 'Quick save')) return;
    toast('Saved');
    if (!savesPane.hidden) openSaves();
  };
  const dateOf = (at) => { const n = Number(at); return n ? new Date(n < 1e12 ? n * 1000 : n).toLocaleString() : ''; };
  async function openSaves() {
    if (!extras || typeof adapter.listSaves !== 'function') return;
    let list;
    try { list = await adapter.listSaves(); } catch (e) { fail(e && e.message || 'saves failed'); return; }
    const quick = mk('button', 'smv-quicksave', 'Quick save');
    quick.hidden = typeof adapter.saveNow !== 'function';
    quick.onclick = quickSave;
    const act = async (name, id, done) => { if (await call(name, id)) { closePane(savesPane); toast(done); } };
    const grid = mk('div', 'smv-savegrid');
    for (const sv of Array.isArray(list) ? list : []) {
      const tile = mk('div', 'smv-save'), acts = mk('div', 'smv-saveacts');
      if (sv.picture && sv.picture.url) {
        const pic = Object.assign(mk('img', 'smv-savepic'), { src: sv.picture.url, alt: '' });
        pic.onerror = () => pic.remove();
        tile.append(pic);
      }
      for (const [name, cls, label, done] of [['loadSave', 'smv-saveload', 'Load', 'Loaded'], ['branchSave', 'smv-savebranch', 'Branch', 'Branched']]) {
        if (typeof adapter[name] !== 'function') continue;
        const b = mk('button', cls, label);
        b.onclick = () => act(name, sv.id, done);
        acts.append(b);
      }
      tile.append(mk('div', 'smv-savename', sv.name || 'Save'), mk('div', 'smv-savewhen', [sv.place, sv.time].filter(Boolean).join(' · ')), mk('div', 'smv-savedate', dateOf(sv.at)), acts);
      grid.append(tile);
    }
    showPane(savesPane, 'Saves', quick, grid.children.length ? grid : mk('p', 'smv-mapmsg', 'No saves yet.'));
  }
  async function openAlbum() {
    if (!extras || typeof adapter.album !== 'function') return;
    let list;
    try { list = await adapter.album(); } catch (e) { fail(e && e.message || 'album failed'); return; }
    const grid = mk('div', 'smv-albumgrid');
    for (const a of Array.isArray(list) ? list : []) {
      if (!a || !a.url) continue;
      const pic = Object.assign(mk('img', 'smv-albumpic'), { src: a.url, alt: '' });
      pic.onerror = () => pic.remove();
      pic.onclick = () => zoom(a.url);
      grid.append(pic);
    }
    showPane(albumPane, 'Album', grid.children.length ? grid : mk('p', 'smv-mapmsg', 'No pictures yet.'));
  }
  cardEl.onclick = () => { cardEl.hidden = true; };
  confirmNo.onclick = () => { confirmEl.hidden = true; };
  confirmYes.onclick = async () => { // the log's "Redo from here": the site cuts the story back to that line
    confirmEl.hidden = true;
    logview.hidden = true;
    syncChoices();
    if (await call('rewind', rewindAt)) toast('Went back');
  };
  if (staged) {
    cast.addEventListener('click', (e) => { // a tap on a sprite: the character card
      const img = e.target.closest && e.target.closest('.smv-sprite[data-who]');
      const p = img && castPeople.find((x) => x.name === img.dataset.who);
      if (!p || typer || vn.i < vn.lines.length - 1) return; // mid-reply the click reads on (the people stand over most of the screen)
      const name = mk('div', 'smv-cardname', p.name);
      name.style.color = SceneStage.nameColor(p.name);
      const rows = mk('div', 'smv-cardrows'); // the meters and memory rows come later
      rows.hidden = true;
      cardEl.replaceChildren(name, ...(p.outfit ? [mk('div', 'smv-cardoutfit', 'Wearing ' + p.outfit)] : []), ...(p.expression ? [mk('div', 'smv-cardexpr', 'Expression: ' + p.expression)] : []), rows);
      cardEl.hidden = false;
    });
  }
  const hotkey = (e) => { // the stage's keys (never while typing): L log, M map, H hide the text, S quick save
    const k = String(e.key).toLowerCase();
    if (k === 'l' && adapter.history) logBtn.click();
    else if (k === 'm' && adapter.history) mapBtn.click();
    else if (k === 'h') { panel.classList.toggle('smv-boxoff'); syncChoices(); }
    else if (k === 's' && adapter.saveNow) quickSave();
    else return false;
    e.preventDefault();
    return true;
  };
  let skipT = null, skipHold = null, swipe0 = null;
  const stopSkip = () => { clearInterval(skipT); clearTimeout(skipHold); skipT = skipHold = null; };
  const onCtrl = (e) => { // Ctrl held on its own for a moment: the lines go by quickly, stopping where the choices come (Ctrl+C, Ctrl+F and the like do nothing)
    if (e.type === 'keyup') { if (e.key === 'Control') stopSkip(); return; }
    if (e.key !== 'Control') { stopSkip(); return; }
    if (skipT || skipHold || roaming || gameOpen() || !panel.offsetWidth || !logview.hidden || !mapview.hidden || paneOpen() || (extras && (!placesView.hidden || !actMenu.hidden || !helpView.hidden))
      || (e.target.closest && e.target.closest('input, textarea'))) return;
    skipHold = setTimeout(() => { skipHold = null; skipT = setInterval(() => { if (typer || vn.i < vn.lines.length - 1) advance(); else stopSkip(); }, 80); }, 300);
  };
  const onTouch = (e) => { // swipe up opens the log
    const t = e.changedTouches && e.changedTouches[0];
    if (!t) return;
    if (e.type === 'touchstart') { swipe0 = e.target.closest && e.target.closest('.smv-game, .smv-side, .smv-pane, .smv-logview, .smv-mapview, .smv-notice') ? null : { x: t.clientX, y: t.clientY }; return; }
    const s0 = swipe0;
    swipe0 = null;
    if (s0 && t.clientY - s0.y < -70 && Math.abs(t.clientX - s0.x) < 60 && adapter.history && logview.hidden) logBtn.click();
  };
  let tourT = null, tourActive = false, tourIdx = 0;
  const tourSteps = () => [box, (choicesEl && !choicesEl.hidden) ? choicesEl : bar, strip, mapBtn, helpBtn];
  const tourVisible = (el) => { if (!el || el.hidden) return false; const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const placeTour = (el) => {
    const r = el.getBoundingClientRect();
    const tr = tour.getBoundingClientRect();
    let left = r.left + r.width / 2 - tr.width / 2;
    let top = r.top - tr.height - 12;
    if (top < 8) top = r.bottom + 12;
    left = Math.max(8, Math.min(left, innerWidth - tr.width - 8));
    top = Math.max(8, Math.min(top, innerHeight - tr.height - 8));
    tour.style.left = left + 'px';
    tour.style.top = top + 'px';
  };
  const showTourAt = (from) => {
    const targets = tourSteps();
    for (let i = from; i < targets.length; i++) {
      if (!tourVisible(targets[i])) continue;
      tourIdx = i;
      tour.hidden = false;
      tourText.textContent = SMV_HELP.tour[i];
      let more = false;
      for (let k = i + 1; k < targets.length; k++) if (tourVisible(targets[k])) { more = true; break; }
      tourNext.textContent = more ? 'Next' : 'Done';
      placeTour(targets[i]);
      return true;
    }
    tour.hidden = true;
    return false;
  };
  const endTour = () => {
    storageSet('smv-tour-done', '1');
    tourActive = false;
    if (tour) tour.hidden = true;
  };
  const startTour = () => {
    if (!extras || !running || root.dataset.mode !== 'vn' || panel.hidden || !panel.classList.contains('smv-on')) return false;
    tourActive = true;
    if (!showTourAt(0)) { endTour(); return false; }
    return true;
  };
  const maybeTour = () => {
    if (!extras || staged || tourActive || storageGet('smv-tour-done') === '1') return; // the stage has the Help button instead
    clearTimeout(tourT);
    tourT = setTimeout(() => {
      tourT = null;
      if (!running || tourActive || root.dataset.mode !== 'vn' || panel.hidden || !panel.classList.contains('smv-on') || storageGet('smv-tour-done') === '1') return;
      startTour();
    }, 1000);
  };
  if (extras) {
    tourNext.onclick = () => { if (tourNext.textContent === 'Done') endTour(); else if (!showTourAt(tourIdx + 1)) endTour(); };
    tourSkip.onclick = endTour;
  }
  const askStory = async (key, again = 12) => {
    if (!extras || typeof adapter.history !== 'function') return;
    const to = endpoint();
    if (!to) return;
    let j = null;
    try {
      const marks = smvPageMarks(adapter.history());
      const r = await adapter.request({ method: 'POST', url: to.base + '/v1/scene/story', headers: { ...to.headers, 'Content-Type': 'application/json' }, body: JSON.stringify({ marks }) });
      if (loaded !== key || !running || r.status !== 200) return;
      j = JSON.parse(r.text);
    } catch { return; }
    if (!j || typeof j !== 'object' || j.on !== true) return;
    takeStory(j);
    // someone on stage is still being painted: ask again for a while, so the sprite appears without a new reply
    if (again && (Array.isArray(j.people) ? j.people : []).some((p) => p && p.sprite === null)) {
      setTimeout(() => { if (running && loaded === key) askStory(key, again - 1); }, 15000);
    }
  };
  const gameShown = (open) => {
    if (open) { closeMap(); closeAct(); closePlaces(); closeHelp(); logview.hidden = true; }
    syncChoices();
    autoNext(); // stops AUTO under the menu, picks it up again after
  };
  const askGame = async (path, body, ms) => {
    const to = typeof adapter.history === 'function' && endpoint();
    if (!to) return { status: 0, j: null };
    let limit;
    try {
      const r = await Promise.race([adapter.request({ method: 'POST', url: to.base + path, headers: { ...to.headers, 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...body, marks: smvPageMarks(adapter.history()) }), timeout: ms }), new Promise((_, no) => { limit = setTimeout(() => no(new Error('no answer')), ms); })]);
      let j = null;
      try { j = JSON.parse(r.text); } catch { /* not an answer of this bridge */ }
      return { status: r.status, j: j && typeof j === 'object' ? j : null };
    } finally { clearTimeout(limit); }
  };
  const branchWhy = (mark) => { // '' when the site can go back to this scene, else the reason it cannot
    if (typeof adapter.branch !== 'function') return 'This site cannot go back.';
    if (typeof adapter.canBranch !== 'function') return '';
    try { const c = adapter.canBranch(mark); return c === true ? '' : String(c || 'This site cannot go back.'); } catch (e) { return e && e.message || 'This site cannot go back.'; }
  };
  const jump = async (s) => {
    if (jumping) return;
    jumping = true;
    let r;
    try { r = await adapter.branch(s.mark); } catch (e) { r = { reason: e && e.message }; } finally { jumping = false; }
    if (r && r.ok) { logview.hidden = true; closeMap(); } else fail(r && r.reason || 'going back failed');
  };
  branchYes.onclick = () => { if (tick.checked) silenceNotice(); notice.hidden = true; jump(backTo); };
  branchNo.onclick = () => { notice.hidden = true; };
  const goBack = (s) => { // the branch notice first, unless the player silenced it
    if (noticeOff()) { jump(s); return; }
    backTo = s;
    tick.checked = false;
    notice.hidden = false;
  };
  const showCard = (s) => {
    const why = branchWhy(s.mark);
    const go = mk('button', 'smv-goback', 'Go back here'), close = mk('button', 'smv-cardclose', 'Close');
    go.disabled = !!why;
    go.onclick = () => goBack(s);
    close.onclick = () => { card.hidden = true; };
    const pic = s.room ? Object.assign(mk('img', 'smv-cardpic'), { src: s.room, alt: '' }) : null;
    if (pic) pic.onerror = () => pic.remove();
    card.replaceChildren(...[pic, mk('div', 'smv-scenetitle', s.title), s.summary && mk('div', 'smv-scenesum', s.summary), why && mk('div', 'smv-why', why), go, close].filter(Boolean));
    card.hidden = false;
  };
  const sceneCard = (s, now) => {
    const c = mk('button', 'smv-scene' + (now ? ' smv-now' : ''));
    if (s.room) {
      const pic = Object.assign(mk('img', 'smv-roompic'), { src: s.room, alt: '' });
      pic.onerror = () => pic.remove();
      c.append(pic);
    }
    c.append(mk('span', 'smv-scenetitle', s.title), mk('span', 'smv-scenesum', s.summary));
    c.onclick = () => showCard(s);
    return c;
  };
  const nextIdea = (idea) => {
    const text = SceneStage.splitTone(idea).text || String(idea); // no [tone] tag on the card or in the sent line
    const b = mk('button', 'smv-nextidea', text);
    b.hidden = typeof adapter.send !== 'function';
    b.disabled = input.disabled;
    b.onclick = () => sendText(text); // the same wait as a typed message
    return b;
  };
  const drawMap = (j) => {
    const cross = mk('button', 'smv-mapclose', '✕'), title = mk('div', 'smv-maptitle', 'STORY MAP'); // the menu's own buttons sit under the map: a cross of its own
    cross.title = 'Close the map';
    cross.onclick = closeMap;
    const tools = mk('span', 'smv-maptools');
    tools.append(exploreBtn('smv-opt'), cross);
    title.append(tools);
    const parts = [title];
    const scenes = Array.isArray(j.scenes) ? j.scenes : [];
    if (!j.on) parts.push(mk('div', 'smv-mapmsg', 'The story map is off (proxy settings story_map or scene_state).'));
    else if (!scenes.length) parts.push(mk('div', 'smv-mapmsg', 'The map starts with the next scene.'));
    else {
      const chapters = new Map((j.chapters || []).map((c) => [c.id, c]));
      const groups = []; // runs of scenes of one chapter, in line order; scenes of no known chapter are the Prologue
      for (const s of scenes) {
        const id = chapters.has(s.chapter) ? s.chapter : null;
        if (!groups.length || groups[groups.length - 1].id !== id) groups.push({ id, scenes: [] });
        groups[groups.length - 1].scenes.push(s);
      }
      const row = mk('div', 'smv-groups');
      for (const g of groups) {
        const cards = mk('div', 'smv-row');
        for (const s of g.scenes) {
          const now = s.id === j.current;
          cards.append(sceneCard(s, now));
          if (now && Array.isArray(j.next) && j.next.length) { // where to go next: hollow cards right after the current scene
            const ideas = mk('div', 'smv-ideas');
            ideas.append(...j.next.map((t) => nextIdea(t)));
            cards.append(ideas);
          }
        }
        const group = mk('div', 'smv-group');
        group.append(mk('div', 'smv-chapter', g.id ? chapters.get(g.id).name : 'Prologue'), cards);
        row.append(group);
      }
      parts.push(row);
      const cur = scenes.find((s) => s.id === j.current);
      const arc = cur && chapters.has(cur.chapter) ? chapters.get(cur.chapter).arc || [] : [];
      const steps = arc.slice(j.beat === 'off' ? arc.length : Math.max(0, Number.isInteger(j.beat) ? j.beat : 0)); // the planned steps from the one the story has reached
      if (steps.length) {
        const plans = mk('div', 'smv-plans');
        plans.append(mk('span', 'smv-planhead', 'Planned:'), ...steps.map((t) => mk('div', 'smv-plan', t)));
        parts.push(plans);
      }
    }
    mapbody.replaceChildren(...parts);
    syncExplore();
  };
  mapview.onclick = (e) => { if (!e.target.closest('.smv-scene, .smv-nextidea, .smv-plan, .smv-scenecard')) closeMap(); }; // blank space (and the title row) closes it
  mapBtn.onclick = async () => {
    if (!mapview.hidden) { closeMap(); return; }
    if (mapBusy) return;
    mapBusy = true;
    try {
      const to = endpoint();
      if (!to) throw new Error('no proxy address');
      const marks = smvPageMarks(adapter.history());
      const r = await adapter.request({ method: 'POST', url: to.base + '/v1/scene/story', headers: { ...to.headers, 'Content-Type': 'application/json' }, body: JSON.stringify({ marks }) });
      if (!running || !panel.offsetWidth) return; // the screen was closed (or left for chat mode) while the answer was on its way: no map for it
      let j = null;
      try { j = JSON.parse(r.text); } catch { /* answered with something else: reported below */ }
      if (r.status !== 200 || !j || typeof j !== 'object') throw new Error(j && j.error && j.error.message || 'story map failed (HTTP ' + r.status + ')');
      drawMap(j);
      takeStory(j);
      logview.hidden = true;
      mapview.hidden = false;
      const now = mapbody.querySelector('.smv-now');
      if (now) now.scrollIntoView({ block: 'nearest', inline: 'center' });
    } catch (e) { fail(e && e.message || 'story map failed'); } finally { mapBusy = false; }
  };
  let exportCheck;
  const syncExport = async () => {
    const check = adapter.canExport?.();
    if (check === exportCheck) return;
    exportCheck = check;
    exportBtn.hidden = true;
    const available = await check;
    if (exportCheck === check) exportBtn.hidden = !available;
  };
  exportBtn.onclick = async () => {
    exportBtn.disabled = true;
    try { noteEl.textContent = await adapter.exportToSt(); }
    catch (e) { noteEl.textContent = 'Export failed: ' + (e?.message || 'unknown error'); }
    finally { exportBtn.disabled = false; }
    noteEl.hidden = false;
  };
  input.onkeydown = (e) => {
    e.stopPropagation(); // the site's own hotkeys (and our Space/Enter) never see what is typed here
    if (e.key === 'Escape') input.blur();
    else if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); sendLine(); }
  };
  setBtn.onclick = async () => { setOpen(false); if (!await call('openSettings')) setOpen(true); }; // on failure the screen comes back with the note
  prevBtn.onclick = async () => { if (await call('swipe', 'left')) chatTick(); };
  nextBtn.onclick = async () => { if (await call('swipe', 'right')) chatTick(); };
  redoBtn.onclick = async () => { if (await call('regenerate')) chatTick(); };
  const runSelfTest = async (always) => {
    if (!adapter.selfTest || !running || (panel.hidden && always !== true)) return;
    let rows;
    try { rows = await adapter.selfTest(); } catch (e) { rows = [{ name: 'self-test', ok: false }]; }
    const bad = rows.filter((r) => !r.ok).map((r) => r.name);
    dot.className = 'smv-dot ' + (bad.length ? 'smv-bad' : 'smv-good');
    dot.title = bad.length ? 'Not working: ' + bad.join(', ') : 'All site hooks work';
    dot.hidden = false;
  };
  // A bot message streams in for several seconds: load it only once its text has stood still for 1.5 s.
  const read = () => {
    const m = adapter.lastCharacterMessage();
    if (!m) return null;
    return { ...(m.id ? { id: m.id } : {}), speaker: m.speaker, lines: m.lines || (m.text ? [{ kind: 'speech', text: m.text }] : []), pictures: m.pictures || [] };
  };
  let reopen = false; // the site said the chat itself changed (adapter calls the callback with {newChat: true})
  const chatTick = (ev) => {
    syncExport();
    if (ev && ev.newChat) reopen = true;
    const chat = read();
    const key = chat && (chat.lines.length || chat.pictures.length) ? JSON.stringify(chat) : '';
    if (key) { clearTimeout(goneT); goneT = null; }
    else if (!panel.hidden && !goneT) { // a single-page site left the chat: after 1.5 s of nothing, take the screen away
      goneT = setTimeout(() => {
        goneT = null;
        const c = read();
        if (c && (c.lines.length || c.pictures.length)) return;
        clearTimeout(settle);
        pending = '';
        vn = { lines: [], i: 0 };
        loaded = '';
        scene = '';
        setSprite('');
        sceneAt = 0;
        regenBtn.hidden = true;
        storyView = null;
        castPeople = [];
        sceneInfo = {};
        spotMap = {};
        fullPic = false;
        drawCast();
        syncWeather();
        roamView = null;
        chapterSeen = undefined;
        clearTimeout(chapT);
        clearTimeout(tourT);
        tourT = null;
        tourActive = false;
        if (extras) { chapcard.hidden = true; tour.hidden = true; }
        drawStrip();
        syncChoices();
        closeMap();
        if (game) game.reset();
        panel.hidden = true;
        paintBg();
        syncHost();
      }, 1500);
    }
    if (!key || key === loaded || key === pending) return;
    pending = key;
    appeared = appeared || Date.now();
    clearTimeout(settle);
    settle = setTimeout(() => {
      pending = '';
      const now = read();
      if (!now || JSON.stringify(now) !== key) { chatTick(); return; }
      const wasUp = lightsUp; // a screen that opens now is checked by syncHost below
      const fresh = reopen || !loaded || (vn.speaker && vn.speaker !== now.speaker);
      if (game && (reopen || !loaded)) game.reset(); // another chat: its menu and notices are not this one's
      if (reopen) { castPeople = []; sceneInfo = {}; spotMap = {}; fullPic = false; } // another chat: its people come with its own story
      reopen = false; // the first load here, or another character's chat: a ✕ from earlier must not keep it shut
      loaded = key;
      if (fresh) setOpen(true);
      postView();
      const since = appeared;
      appeared = 0;
      noteEl.hidden = true;
      vn = { speaker: now.speaker, lines: [...now.pictures.map((src) => ({ kind: 'picture', src })), ...now.lines], i: 0 };
      panel.hidden = false;
      storyView = null;
      setWaiting(false); // after the new lines and the cleared story: the old reply's choices must not show (and turn Auto off) for a moment
      roamView = null;
      drawStrip();
      syncChoices();
      showLine();
      askStory(key);
      if (game) game.reply();
      runSelfTest(true);
      syncHost();
      if (wasUp) checkLights(); // a reply finished
      if (!hosted && sceneAt < since - 2000) lookForNote(key, since);
      if (extras) maybeTour();
    }, chat.id ? 0 : 1500);
  };

  panel.classList.toggle('smv-on', localStorage.getItem('smViewerPanel') !== '0');
  const setOpen = (on) => {
    if (!on) closeMap();
    panel.classList.toggle('smv-on', on);
    localStorage.setItem('smViewerPanel', on ? '1' : '0');
    syncHost();
    autoNext(); // stops AUTO while the screen is closed, picks it up on reopening
    runWeather(); // the particles stop while the screen is closed
  };
  closeBtn.onclick = () => setOpen(false);
  btn.onclick = () => setOpen(true);

  const zoom = (src) => {
    const o = document.createElement('div');
    o.className = 'smv-over';
    const i = document.createElement('img');
    i.src = src;
    o.append(i);
    o.onclick = () => o.remove();
    root.append(o);
  };
  const setMode = (mode) => {
    root.dataset.mode = mode === 'chat' ? 'chat' : 'vn';
    if (root.dataset.mode === 'chat') closeMap();
    paintBg();
    syncHost();
    autoNext();
    if (loaded) postView(); // only once a reply has loaded here: a Janitor page without a chat never asks for the proxy address
  };

  return {
    start() {
      if (running) return;
      running = true;
      setMode(adapter.settings.mode);
      adapter.mount(root);
      panel.querySelectorAll('[data-needs]').forEach((b) => { b.hidden = typeof adapter[b.dataset.needs] !== 'function'; });
      if (hosted) {
        mapBtn.hidden = true; // the map is asked from the proxy by this page's marks; a host with its own stage has no map yet
        if (adapter.mountOverlay) adapter.mountOverlay(overlay);
        unstage = adapter.onStage(setStage);
      }
      const loop = () => { testTimer = setTimeout(() => { runSelfTest(); loop(); }, 30000); }; // only runs while the stage is shown
      loop();
      runSelfTest(true);
      window.addEventListener('resize', fit);
      document.addEventListener('visibilitychange', onSeen);
      document.addEventListener('keydown', onKey);
      if (staged) { document.addEventListener('keydown', onCtrl); document.addEventListener('keyup', onCtrl); window.addEventListener('blur', stopSkip); panel.addEventListener('touchstart', onTouch, { passive: true }); panel.addEventListener('touchend', onTouch, { passive: true }); }
      applyReading();
      if (extras && !roamPoll) roamPoll = setTimeout(pollRoam, ROAM_POLL_MS);
      unsub = adapter.onNewMessage((ev) => chatTick(ev));
      paintBg();
      chatTick();
    },
    stop() {
      running = false;
      clearTimeout(roamPoll);
      roamPoll = null;
      leaveRoam();
      if (game) game.reset();
      syncHost();
      clearTimeout(testTimer);
      hostHidden = null;
      clearTimeout(waiting);
      window.removeEventListener('resize', fit);
      document.removeEventListener('visibilitychange', onSeen);
      if (unsub) unsub();
      unsub = null;
      if (unstage) unstage();
      unstage = null;
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('keydown', onCtrl);
      document.removeEventListener('keyup', onCtrl);
      window.removeEventListener('blur', stopSkip);
      panel.removeEventListener('touchstart', onTouch);
      panel.removeEventListener('touchend', onTouch);
      stopSkip();
      clearTimeout(settle);
      clearTimeout(autoT);
      clearTimeout(goneT);
      clearTimeout(chapT);
      clearTimeout(tourT);
      clearTimeout(fxT);
      cancelAnimationFrame(weatherRaf);
      weatherRaf = 0;
      tourT = null;
      tourActive = false;
      if (extras) tour.hidden = true;
      goneT = null;
      clearInterval(typer);
      typer = null;
      pending = '';
      dropBg();
      adapter.unmount();
    },
    setMode,
    setOpen,
    setScene,
    zoom,
    regen,
    showPlaces,
    toast,
  };
}

// The mark of a message: its first 24 words, so the proxy (story.fingerprint) and each page compute the same value. Same steps and cases as
// janitor_proxy/tests/fixtures/fingerprint_cases.json: drop markdown pictures, NFC, lowercase, letter/digit runs, joined by one space.
function smvFingerprint(text) {
  const words = String(text ?? '').replace(/!\[[^\]]*\]\([^)]*\)/g, '').normalize('NFC').toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
  return words.slice(0, 24).join(' ');
}
function smvPageMarks(history) {
  return history.slice(-50).reverse().map((h) => smvFingerprint(h.text)).filter(Boolean); // newest first
}
createSceneCore.fingerprint = smvFingerprint; // the SillyTavern add-on only receives createSceneCore (as makeCore), and reaches the function through it

const SceneStage = {
  nameColor(name) {
    const colors = ['#f0a6ca','#9fd0ff','#ffd27f','#a8e6a3','#c9a7ff','#ff9f8a','#7fe0d6','#f5e17a','#ffb3e6','#b0c4ff'];
    const n = String(name ?? '').toLowerCase().trim().replace(/\s+/g, ' ');
    if (!n) return colors[0];
    let h = 0;
    for (let i = 0; i < n.length; i++) h = (h * 31 + n.charCodeAt(i)) % 1000003;
    return colors[h % 10];
  },
  spots(names, speaker, prev) {
    const list = [];
    for (const raw of names || []) { const n = String(raw ?? '').trim(); if (n && !list.includes(n)) list.push(n); }
    list.splice(3);
    const sp = String(speaker ?? '').trim();
    if (sp && !list.includes(sp)) {
      list.push(sp);
      if (list.length > 3) {
        for (let i = list.length - 1; i >= 0; i--) {
          if (list[i] !== sp) { list.splice(i, 1); break; }
        }
      }
    }
    const out = {};
    const taken = new Set();
    const p = prev && typeof prev === 'object' ? prev : {};
    for (const n of list) {
      const want = list.length === 1 ? 'center' : p[n]; // one person alone always stands in the centre
      if ((want === 'left' || want === 'center' || want === 'right') && !taken.has(want)) {
        out[n] = want;
        taken.add(want);
      }
    }
    const order = list.length === 1 ? ['center'] : ['left', 'right', 'center'];
    const free = order.filter((s) => !taken.has(s));
    for (const n of list) {
      if (out[n]) continue;
      out[n] = free.shift();
    }
    return out;
  },
  weather({ place, time, text } = {}) {
    const joined = [place, time, text].map((v) => String(v ?? '')).join(' ').toLowerCase();
    const has = (words) => new RegExp('\\b(?:' + words + ')\\b').test(joined);
    let fx = '';
    if (has('rain|storm|drizzle|downpour|raining')) fx = 'rain';
    else if (has('snow|blizzard|winter|snowing')) fx = 'snow';
    else if (has('cherry blossom|sakura|petals|spring garden')) fx = 'petals';
    else if (has('hot spring|onsen|bath|sauna|steam')) fx = 'steam';
    const t = String(time ?? '').toLowerCase();
    let tint = '';
    if (/night|midnight|late/.test(t)) tint = 'night';
    else if (/evening|dusk|sunset/.test(t)) tint = 'dusk';
    else if (/dawn|sunrise|early morning/.test(t)) tint = 'dawn';
    return { fx, tint };
  },
  lineFx(text) {
    const s = String(text ?? '');
    if (s.includes('!!') || /\b(?:crash|bang|slam|smash|boom|thud|explosion|punch)\b/i.test(s)) return 'shake';
    if (s.includes('?!') || s.includes('!?') || /\b(?:gasp|gasps|surprised|startled|eek)\b/i.test(s)) return 'bounce';
    return '';
  },
  splitTone(idea) {
    const s = String(idea ?? '').trim();
    const m = /^[[(]([A-Za-z]+)[\])]\s*/.exec(s);
    if (m && ['kind', 'bold', 'flirty', 'funny', 'shy', 'sly'].includes(m[1].toLowerCase())) {
      return { tone: m[1].toLowerCase(), text: s.slice(m[0].length).trim() };
    }
    return { tone: '', text: s };
  },
  sayDo(mode, text) {
    let t = String(text ?? '').trim();
    if (mode === 'do' && t) {
      t = t.replace(/\*/g, '').trim();
      if (!t) return '';
      return '*' + t + '*';
    }
    return t;
  },
  readSettings(get) {
    const defaults = { textSpeed: 18, autoSpeed: 1800, fontScale: 1, outline: 2, panelOpacity: 0.55 };
    try {
      const read = (key, def, min, max) => {
        const raw = get(key);
        if (raw === null || raw === undefined || String(raw).trim() === '') return def;
        const num = Number(raw);
        if (!Number.isFinite(num)) return def;
        return Math.min(max, Math.max(min, num));
      };
      return {
        textSpeed: read('smv-text-speed', 18, 0, 80),
        autoSpeed: read('smv-auto-speed', 1800, 500, 6000),
        fontScale: read('smv-font-scale', 1, 0.8, 1.6),
        outline: read('smv-outline', 2, 0, 4),
        panelOpacity: read('smv-panel-opacity', 0.55, 0.2, 0.95),
      };
    } catch {
      return defaults;
    }
  },
  pillText({ chapter, time } = {}) {
    const c = String(chapter ?? '').trim();
    const t = String(time ?? '').trim();
    const parts = [];
    if (c) parts.push(c);
    if (t) parts.push(t.charAt(0).toUpperCase() + t.slice(1));
    return parts.join(' \u00b7 ');
  },
};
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
// </scene_core>

  // ---- Janitor adapter for the shared core ----
  const SEND_BOX = ['textarea[class*="_chatTextarea_"]', 'textarea[placeholder*="Enter to send"]'];
  const SEND_BTN = ['button[class*="_sendButton_"]', 'button[aria-label="Send"]'];
  const SWIPE_PREV = ['button[class*="_botChoiceButton_"][aria-label="Previous"]', 'button[aria-label="Previous"]'];
  const SWIPE_NEXT = ['button[class*="_botChoiceButton_"][aria-label="Next"]', 'button[aria-label="Next"]'];
  const pick = (selectors) => { for (const s of selectors) { const all = document.querySelectorAll(s); if (all.length) return all[all.length - 1]; } return null; };
  const NOT_FOUND = 'This reply is not in the chat on this page, even after scrolling to the top.';
  const TOO_LONG = 'Looking for this reply took too long. Scroll up in the chat and try again.';
  const SEARCH_MS = 20000;
  const findMessage = (mark) => (mark ? shownMessages(document).reverse().find((li) => smvFingerprint(bodyText(li)) === mark) : null);
  const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
  let branching = false;
  const listScroller = () => { // the box that scrolls the message list: the nearest ancestor of the first message that scrolls, else the page
    for (let el = (shownMessages(document)[0] || document.querySelector('[class*="_messagesWrapper_"]'))?.parentElement; el; el = el.parentElement) {
      if (/auto|scroll/.test(getComputedStyle(el).overflowY) && el.scrollHeight > el.clientHeight) return el;
    }
    return document.scrollingElement;
  };
  const loadMessage = async (mark) => { // scroll to the top until Janitor has loaded the reply: the message, or the reason it did not come
    const box = listScroller(), start = Date.now();
    const limit = typeof window.smReaders.searchMs === 'number' ? window.smReaders.searchMs : SEARCH_MS; // smReaders.searchMs: a test hook
    let height = box.scrollHeight, still = 0;
    for (;;) {
      box.scrollTop = 0;
      await sleep(400);
      const li = findMessage(mark);
      if (li) return li;
      if (Date.now() - start >= limit) return TOO_LONG;
      still = box.scrollTop === 0 && box.scrollHeight === height ? still + 1 : 0; // the page loaded nothing more
      if (still === 2) return NOT_FOUND;
      height = box.scrollHeight;
    }
  };
  const closePopup = async (more) => { // Escape first; only when the popup is still open (aria-expanded) click More actions again, so a stale popup is not left for the next click
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true }));
    await sleep(100);
    if (more.getAttribute('aria-expanded') === 'true') more.click();
  };
  const findForkItem = () => { // the menu is Janitor's, anywhere in the page: the shown element holding that text (never page data), or its button/menu item
    const words = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (words.nextNode()) {
      const el = words.currentNode.parentElement;
      if (!el || !/fork into new chat/i.test(words.currentNode.nodeValue) || el.closest('.smv-root, script, style, noscript, template') || !el.getClientRects().length) continue;
      return el.closest('button, a, [role="menuitem"], [role="button"]') || el;
    }
    return null;
  };
  // Janitor API, Supabase session formats, and avatar URLs adapted from jai-card-extractor (MIT):
  // https://github.com/erpocalypse/jai-card-extractor/blob/76e188d8f8666c054e211fee3afb88c7633b4562/src/scraper.js
  function janitorSessionToken() {
    function readSession(values) {
      const sessions = new Map();
      for (const [key, value] of values) {
        const match = /^(sb-.*-auth-token)(?:\.(\d+))?$/.exec(key);
        if (!match) continue;
        if (!sessions.has(match[1])) sessions.set(match[1], []);
        sessions.get(match[1]).push([Number(match[2] ?? -1), value]);
      }
      for (const chunks of sessions.values()) {
        let raw = chunks.sort((a, b) => a[0] - b[0]).map((part) => part[1]).join('');
        try {
          if (raw.startsWith('base64-')) {
            const bytes = atob(raw.slice(7).replace(/-/g, '+').replace(/_/g, '/'));
            raw = new TextDecoder().decode(Uint8Array.from(bytes, (c) => c.charCodeAt(0)));
          }
          const session = JSON.parse(raw);
          const token = Array.isArray(session) ? session[0] : session?.access_token || session?.currentSession?.access_token;
          if (typeof token === 'string' && token) return token;
        } catch { /* a stale or incomplete session: try the next one */ }
      }
      return '';
    }
    try {
      const token = readSession(Object.keys(localStorage).map((key) => [key, localStorage.getItem(key)]));
      if (token) return token;
    } catch { /* storage is unavailable: check the session cookies */ }
    const cookies = document.cookie.split(';').map((cookie) => {
      const [key, ...parts] = cookie.trim().split('=');
      const value = parts.join('=');
      try { return [key, decodeURIComponent(value)]; } catch { return [key, value]; }
    });
    return readSession(cookies);
  }
  async function janitorJson(path) {
    const token = janitorSessionToken();
    const headers = { Accept: 'application/json' };
    if (token) headers.Authorization = 'Bearer ' + token;
    const response = await fetch('/hampter/' + path, { headers, mode: 'same-origin', credentials: 'include' });
    if (!response.ok) throw Object.assign(new Error('Janitor API HTTP ' + response.status), { status: response.status });
    return response.json();
  }
  function currentChatId() {
    const [, page, routeId, explicitId] = location.pathname.split('/');
    const id = site === 'janitor' && page === 'chats' && (routeId === 'characters' ? explicitId : routeId);
    if (!id) return '';
    try { return decodeURIComponent(id); } catch { return ''; }
  }
  const chatAddress = id => '/chats/characters/' + encodeURIComponent(id);
  let observedSession = janitorSessionToken();
  function checkAccount() {
    const token = janitorSessionToken();
    if (token !== observedSession) {
      observedSession = token;
      lookup = null;
      platform.emit('account-changed');
    }
    return token;
  }
  async function accountDigest(token) {
    const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(token));
    return b64(bytes);
  }
  async function accountRead(path) {
    const session = checkAccount();
    const data = await janitorJson(path);
    if (checkAccount() !== session) throw new Error('Janitor account changed');
    return data;
  }
  let mounted = null;
  let lookup = null; // the open chat's character: {chatId, result, available}
  function showExportRetry(error) {
    const button = mounted?.querySelector('.smv-export');
    if (!button) return;
    button.textContent = error ? 'Retry export' : 'Export to ST';
    button.title = error ? 'Janitor character lookup failed: ' + error : 'Save this character for SillyTavern';
  }
  // GET /hampter/chats/<chat id> names the chat's character as character.id or chat.character_id.
  async function characterIdOfChat(chatId) {
    const reply = await janitorJson('chats/' + encodeURIComponent(chatId));
    return [reply?.character?.id, reply?.chat?.character_id]
      .find((value) => typeof value === 'string' && value.trim())?.trim() ?? '';
  }
  // Ask once per chat; an empty or failed answer is forgotten, so the next call asks again.
  async function resolveCharacter(entry) {
    try {
      const id = await characterIdOfChat(entry.chatId);
      if (!id) entry.result = null;
      if (entry === lookup) showExportRetry('');
      return { id, chatId: entry.chatId };
    } catch (error) {
      entry.result = null;
      if (entry === lookup) showExportRetry(error.message);
      throw error;
    }
  }
  function findExportCharacter() {
    checkAccount();
    const chatId = currentChatId();
    if (!chatId) return (lookup = null);
    if (lookup?.chatId !== chatId) {
      lookup = { chatId, result: null };
      showExportRetry('');
    }
    if (!lookup.result) {
      lookup.result = resolveCharacter(lookup);
      lookup.available = lookup.result.then(({ id }) => Boolean(id), () => true); // a failed lookup shows Retry export
    }
    return lookup;
  }
  async function exportLore(character) {
    const entries = [];
    const scripts = [];
    const omitted = [];
    let privateLore = false;
    for (const ref of character.scripts || []) {
      if (ref?.type !== 'lorebook' || !ref.id) continue;
      let data, records;
      try {
        data = await janitorJson('script/' + encodeURIComponent(ref.id));
        if (data?.script === null) { privateLore = true; continue; }
        records = typeof data?.script === 'string' ? JSON.parse(data.script) : data?.script;
      } catch (e) {
        if (e.status === 401) throw new Error('Janitor authorization failed for the lorebook (HTTP 401). Sign in to Janitor and try again.');
        if ([403, 404].includes(e.status)) { privateLore = true; continue; }
        if (!(e instanceof SyntaxError)) throw e;
      }
      if (Array.isArray(records) && records.every(record => record && typeof record === 'object' && !Array.isArray(record))) {
        for (const record of records) entries.push(record);
        scripts.push(data);
      } else omitted.push(ref.name || ref.id);
    }
    const script = scripts.length > 1 ? { script: entries, raw_scripts: scripts } : scripts[0] ?? null;
    return { script, privateLore, omitted };
  }
  async function exportAvatar(avatar) {
    if (!avatar) return '';
    const url = /^https?:\/\//i.test(avatar) ? avatar : 'https://ella.janitorai.com/bot-avatars/' + avatar.replace(/^\/+/, '');
    const r = await media(url);
    if (r.status === 404) return '';
    if (r.status !== 200) throw new Error('avatar HTTP ' + r.status);
    return b64(r.bytes);
  }
  // Only the chosen chat, one request; null when Janitor does not give its messages (the rest still exports).
  async function exportChat(chatId) {
    try {
      const rows = (await janitorJson('chats/' + encodeURIComponent(chatId)))?.chatMessages;
      if (!Array.isArray(rows)) return null;
      return rows.map(({is_bot, message, created_at, is_main}) => ({is_bot, message, created_at, is_main}));
    } catch { return null; }
  }
  let inFlight, selectionIntent = 0;
  function requireSource(chatId, token) {
    if (currentChatId() !== chatId || checkAccount() !== token) {
      throw new Error('Source chat or Janitor account changed');
    }
  }
  function exportActive(expectedId) {
    const chatId = currentChatId(), token = checkAccount();
    if (inFlight?.chatId === chatId && inFlight.token === token && inFlight.expectedId === expectedId) {
      return inFlight.promise;
    }
    const current = {chatId, token, expectedId};
    current.promise = adapter.performExport(chatId, token, expectedId).finally(() => {
      if (inFlight === current) inFlight = null;
    });
    inFlight = current;
    return current.promise;
  }
  const adapter = {
    lastCharacterMessage: () => {
      const c = readJanitorChat(document);
      return c && { speaker: c.speaker, text: '', avatarUrl: c.avatar, lines: c.lines, pictures: c.pictures };
    },
    onNewMessage: (cb) => {
      let t;
      const tick = () => { scan(); cb(); };
      const observer = new MutationObserver((records) => {
        if (mounted && records.every((r) => mounted.contains(r.target))) return; // our own typewriter, not the chat
        clearTimeout(t);
        t = setTimeout(tick, 200);
      });
      observer.observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['style'] }); // style: swipes
      return () => { observer.disconnect(); clearTimeout(t); };
    },
    mount: (el) => {
      mounted = el;
      const hide = document.createElement('style'); // removed with the core's root
      hide.textContent = 'html.smv-hide-host [class*="_messagesWrapper_"],html.smv-hide-host :has(> textarea[class*="_chatTextarea_"]){visibility:hidden!important}';
      el.append(hide);
      document.body.append(el);
    },
    unmount: () => { if (mounted) mounted.remove(); mounted = null; },
    request: ({method, url, body, timeout}) => {
      const {pathname, search} = new URL(url);
      return bridge(method, pathname + search, {body, timeout});
    },
    // Janitor's own controls, selectors from the saved chat pages (tests/fixtures/pages): each tried through fallbacks, last match on the page
    async send(text) {
      const box = pick(SEND_BOX), but = pick(SEND_BTN);
      if (!box || !but) throw new Error('send box not found');
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(box, text); // React ignores a plain .value =
      box.dispatchEvent(new Event('input', { bubbles: true }));
      await new Promise((done) => setTimeout(done, 60)); // let the page enable the button
      but.click();
    },
    async swipe(dir) {
      const btn = pick(dir === 'left' ? SWIPE_PREV : SWIPE_NEXT);
      if (!btn) throw new Error('swipe button not found');
      btn.click();
    },
    // Janitor has no Regenerate control: its ▶ (Next) on the newest reply generates a new one.
    // Known limit: while an older version (e.g. 2/3) is shown, ▶ only moves to the next version.
    async regenerate() {
      const btn = pick(SWIPE_NEXT);
      if (!btn) throw new Error('regenerate control not found');
      btn.click();
    },
    history: () => readJanitorHistory(document),
    canExport() {
      return findExportCharacter()?.available ?? false;
    },
    exportToSt() { return exportActive(); },
    async performExport(chatId, token, expectedId) {
      try {
        const found = await findExportCharacter()?.result;
        requireSource(chatId, token);
        if (!found?.id) throw new Error('character not found in this chat');
        const {id} = found;
        if (expectedId && id !== expectedId) throw new Error('The source chat has a different character');
        const marks = smvPageMarks(adapter.history());
        if (!marks.length) throw new Error('The source chat history is unavailable');
        const to = endpoint();
        if (!to) throw new Error('no proxy address or key');
        const character = await janitorJson('characters/' + encodeURIComponent(id));
        requireSource(chatId, token);
        const [{ script, privateLore, omitted }, avatar_b64, chat_messages] = await Promise.all(
          [exportLore(character), exportAvatar(character.avatar), exportChat(chatId)]);
        requireSource(chatId, token);
        const r = await adapter.request({ method: 'POST', url: to.base + '/v1/export',
          headers: { ...to.headers, 'Content-Type': 'application/json' },
          body: JSON.stringify({ source: 'janitor', character_id: id, chat_id: chatId, character, script, avatar_b64, marks,
            ...(chat_messages ? { chat_messages } : {}) }) });
        let result;
        try { result = JSON.parse(r.text); } catch { /* report the status below */ }
        if (r.status !== 200 || !result?.ok) throw new Error(result?.error?.message || 'bridge HTTP ' + r.status);
        const lore = result.lorebook ? ', lorebook' : '';
        let notice = `Saved ${result.name}: ${result.sprites} sprites, ${result.backgrounds} rooms${lore}. In SillyTavern: REALVN Scene -> Import.`;
        if (!avatar_b64) notice += ' Avatar missing: saved a placeholder.';
        if (!chat_messages) notice += ' Chat messages are missing: Janitor did not give them.';
        if (omitted.length) notice += ' Janitor lorebook omitted (unsupported format): ' + omitted.join(', ') + '.';
        if (privateLore) notice += ' Lorebook is private, saved without it.';
        if (result.definition_hidden) notice += ' The definition is hidden by its creator: only the public fields were saved.';
        if (result.notices?.length) notice += ' ' + result.notices.join(' ');
        platform.emit('export-complete', notice);
        return notice;
      } catch (e) { return 'Export failed: ' + (e?.message || 'unknown error'); }
    },
    // Story map "Go back here": the newest shown message whose text has this mark (smvFingerprint), then Janitor's own "Fork into new chat"
    // in that message's More actions (the item sits under "Copy message"). A reply the page has not loaded is looked for by scrolling to the top.
    canBranch: (mark) => (mark ? true : NOT_FOUND),
    async branch(mark) {
      if (!mark) return { ok: false, reason: NOT_FOUND };
      if (branching) return { ok: false, reason: 'Already looking for a reply.' };
      branching = true;
      // The VN screen hides Janitor's message list (display:none); a menu drawn inside the list has no box then, so show the list while we look.
      const html = document.documentElement, hiding = html.classList.contains('smv-hide-host');
      html.classList.remove('smv-hide-host');
      try {
        const li = findMessage(mark) || await loadMessage(mark);
        if (typeof li === 'string') return { ok: false, reason: li };
        const more = li.querySelector('[aria-label="More actions"]');
        if (!more) return { ok: false, reason: "Janitor's 'More actions' button was not found." };
        more.click();
        let item = null;
        for (let i = 0; i <= 20 && !item; i++) { // the menu may take a moment to appear: look now, then every 100 ms for up to 2 s
          item = findForkItem();
          if (!item) await sleep(100);
        }
        if (!item) { await closePopup(more); return { ok: false, reason: "Janitor's 'Fork into new chat' was not found." }; }
        const before = location.href;
        item.click();
        for (let i = 0; i <= 25; i++) { // the fork worked when the page moves to the new chat: wait up to 5 s for the address to change
          if (location.href !== before) return { ok: true };
          if (i < 25) await sleep(200);
        }
        return { ok: false, reason: 'Janitor did not open a new chat (it may be asking to confirm: close the VN screen to see it).' };
      } finally { html.classList.toggle('smv-hide-host', hiding); branching = false; }
    },
    hostChat: (hidden) => document.documentElement.classList.toggle('smv-hide-host', hidden),
    async selfTest() {
      return [
        { name: 'read messages', ok: !!readJanitorChat(document) },
        { name: 'find send box', ok: !!(pick(SEND_BOX) && pick(SEND_BTN)) },
        { name: 'find swipe buttons', ok: !!(pick(SWIPE_PREV) || pick(SWIPE_NEXT)) },
        { name: 'find regenerate control', ok: !!pick(SWIPE_NEXT) }, // regenerate = ▶ on the newest reply
      ];
    },
    settings: {
      get origin() { const to = endpoint(); return to ? to.base : ''; },
      get key() { const to = endpoint(); return to ? to.headers.Authorization.slice(7) : ''; },
      get mode() { return settings.mode; },
    },
  };
  async function currentCharacter() {
    const chatId = currentChatId();
    if (!chatId) {
      const [, page, id] = location.pathname.split('/');
      if (page !== 'characters' || !id) return null;
      const character = readJanitorPage(document);
      return {characterId: decodeURIComponent(id), name: character.name, avatar: character.images[0]?.url};
    }
    const token = checkAccount();
    const result = await findExportCharacter()?.result;
    requireSource(chatId, token);
    if (!result?.id) return null;
    const message = readJanitorChat(document);
    return {id: chatId, characterId: result.id, name: message?.speaker, avatar: message?.avatar};
  }

  async function selectExport(characterId, chatId) {
    const intent = ++selectionIntent;
    if (!chatId || !characterId) throw new Error('Choose a source chat');
    if (chatId === currentChatId()) return exportActive(characterId);
    const token = checkAccount();
    const account = await accountDigest(token);
    if (intent !== selectionIntent || token !== checkAccount()) return;
    const nonce = crypto.randomUUID();
    await platform.selection('save', {characterId, chatId, nonce, account});
    if (intent !== selectionIntent || token !== checkAccount()) {
      await platform.selection('take', nonce);
      return;
    }
    location.assign(chatAddress(chatId));
    return 'Opening source chat…';
  }

  async function resumeExport() {
    const selection = await platform.selection('peek');
    if (!selection) return;
    const claimed = await platform.selection('take', selection.nonce);
    if (!claimed) return;
    const {chatId, characterId, account} = claimed;
    const token = checkAccount();
    try {
      if (currentChatId() !== chatId) throw new Error('The source chat did not open. Select it again.');
      if (account !== await accountDigest(token)) throw new Error('Janitor account changed. Select the source chat again.');
      requireSource(chatId, token);
      const source = await findExportCharacter()?.result;
      if (source?.id !== characterId) throw new Error('The source chat no longer has this character');
      for (let i = 0; i < 80 && !adapter.history().length; i++) {
        requireSource(chatId, token);
        await sleep(125);
      }
      requireSource(chatId, token);
      platform.emit('export-result', await exportActive(characterId));
    } catch (error) { platform.emit('export-result', 'Export failed: ' + error.message); }
  }

  if (site === 'janitor') {
    platform.on('janitor.page', page => accountRead('chats/list?page=' + encodeURIComponent(page) + '&pageSize=20'));
    platform.on('janitor.total', () => accountRead('chats/character-chats/mine?page=1'));
    platform.on('janitor.current', currentCharacter);
    platform.on('janitor.export', selectExport);
    platform.on('janitor.open', chatId => location.assign(chatAddress(chatId)));
    if (platform.selection) {
      const accountPoll = setInterval(checkAccount, 1500);
      platform.onDispose(() => clearInterval(accountPoll));
      resumeExport().catch(error => platform.emit('export-result', 'Export failed: ' + error.message));
    }
  }
  window.smReaders.adapter = adapter; // test hook
  const core = createSceneCore(adapter);

  const scan = () => {
    for (const a of document.querySelectorAll('a[href]:not([data-smv])')) {
      a.dataset.smv = '1';
      if (!RE.test(a.href)) continue;
      const img = document.createElement('img');
      img.className = 'smv-img';
      img.loading = 'lazy';
      img.alt = 'scene';
      img.dataset.smv = '1';
      img.src = a.href;
      img.onclick = () => core.zoom(img.src);
      img.onerror = () => {
        const s = document.createElement('span');
        s.className = 'smv-gone';
        s.textContent = 'scene image failed to load';
        img.style.display = 'none';
        img.after(s);
      };
      a.style.display = 'none';
      a.after(img);
      core.setScene(img.src);
    }
  };
  scan();
  core.start();
  let savedMode = settings.mode;
  platform.onSettings(({mode}) => {
    if (savedMode === mode) return;
    savedMode = mode;
    core.setMode(mode);
  });
  platform.onDispose(() => core.stop());
});
