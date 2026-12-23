// Keep / skip and 1-5 stars for one saved image. Stars n store 2n (1-10 scale), keep = 8, skip = 2.
// Used by the ratings page (rating.html) and, once mounted there, the chat page.
//   SceneMemoryRating.mount(container, {image_name, subfolder, recipe_id, model_b, rating, post})
(function (root) {
  const KEEP = 8, SKIP = 2;
  const defaultPost = async body => {
    const reply = await fetch('/scene-memory/review/rate', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify(body)});
    if (!reply.ok) throw new Error(String(reply.status));
    return reply.json();
  };

  function mount(container, options, doc = root.document) {
    const post = options.post || defaultPost;
    let current = options.rating ?? null, busy = false;
    const group = doc.createElement('span');
    group.setAttribute('role', 'group');
    group.setAttribute('aria-label', 'Rate this image');
    const status = doc.createElement('span');
    status.setAttribute('role', 'status');
    const buttons = [];
    const add = (label, value, text) => {
      const button = doc.createElement('button');
      button.type = 'button';
      button.textContent = text;
      button.setAttribute('aria-label', label);
      button.onclick = () => choose(value);
      buttons.push(button);
      group.append(button);
    };
    add('Keep', KEEP, 'Keep');
    add('Skip', SKIP, 'Skip');
    for (let stars = 1; stars <= 5; stars++) add(stars + (stars === 1 ? ' star' : ' stars'), stars * 2, '★');

    function paint() {
      buttons.forEach((button, index) => {
        const filled = index >= 2 ? Math.ceil((current ?? 0) / 2) >= index - 1 : current === (index === 0 ? KEEP : SKIP);
        button.setAttribute('aria-pressed', String(filled));
      });
      status.textContent = current === null ? '' : ` Saved ${current}/10`;
    }
    async function choose(value) {
      if (busy || value === current) return;
      busy = true;
      buttons.forEach(button => { button.disabled = true; });
      const body = {image_name:options.image_name, subfolder:options.subfolder || '', rating:value};
      if (options.recipe_id) body.recipe_id = options.recipe_id;
      if (options.model_b) body.model_b = options.model_b;
      try {
        await post(body);
        current = value;
        paint();
      } catch {
        status.textContent = ' Save failed, press again';
      } finally {
        busy = false;
        buttons.forEach(button => { button.disabled = false; });
      }
    }
    paint();
    container.append(group, status);
    return {group, buttons, status};
  }

  const api = {mount, KEEP, SKIP};
  root.SceneMemoryRating = api;
  if (typeof module !== 'undefined') module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
