'use strict';

(() => {
  const chatId = (value) => ['string', 'number'].includes(typeof value) ? String(value).trim() : '';
  const characterId = (value) => typeof value === 'string' ? value.trim() : '';

  function normalizeChat(row) {
    const character = row?.character || {};
    return {
      id: chatId(row?.chatId ?? row?.chat_id ?? row?.id),
      characterId: characterId(row?.characterId ?? row?.character_id ?? character.id),
      name: character.name || row?.characterName || row?.character_name || '',
      avatar: character.avatar || row?.characterAvatar || row?.character_avatar || '',
      lastAt: row?.lastMessageAt || row?.last_message_at || row?.updated_at || '',
    };
  }

  function createAccount(call, onCount = () => {}) {
    const pages = new Map();
    let version = 0, counting;
    const reset = () => { version++; pages.clear(); counting = null; };
    const listChats = (page = 1) => {
      if (pages.has(page)) return pages.get(page);
      const current = version;
      const loaded = call('janitor.page', page).then(data => {
        if (current !== version) throw new Error('Janitor account changed');
        if (!Array.isArray(data?.items) || Number(data.page) !== page) {
          throw new Error('Janitor returned an unexpected chat page');
        }
        const unique = new Map();
        for (const row of data.items.map(normalizeChat)) {
          if (row.id && !unique.has(row.id)) unique.set(row.id, row);
        }
        return {items: [...unique.values()], page, hasMore: data.hasMore === true};
      });
      pages.set(page, loaded);
      loaded.catch(() => { if (pages.get(page) === loaded) pages.delete(page); });
      return loaded;
    };

    async function countChats(current) {
      let summary;
      try { summary = await call('janitor.total'); }
      catch (error) {
        if (error.status === 401) return {total: 0, complete: false, error: 'Sign in to Janitor'};
      }
      if (current !== version) throw new Error('Janitor account changed');
      if (Number.isSafeInteger(summary?.totalChats) && summary.totalChats >= 0) {
        return {total: summary.totalChats, complete: true};
      }

      const ids = new Set(), signatures = new Set();
      for (let page = 1; ; page++) {
        try {
          const result = await listChats(page);
          if (current !== version) throw new Error('Janitor account changed');
          const signature = result.items.map(row => row.id).sort().join('\u0000');
          if (signatures.has(signature) || (!signature && result.hasMore)) {
            pages.delete(page);
            throw new Error('Janitor repeated a chat page');
          }
          signatures.add(signature);
          for (const row of result.items) ids.add(row.id);
          if (!result.hasMore) return {total: ids.size, complete: true};
          onCount({total: ids.size, complete: false});
        } catch (error) {
          if (current !== version) throw error;
          if (error.status === 401) return {total: 0, complete: false, error: 'Sign in to Janitor'};
          return {total: ids.size, complete: false, error: error.message};
        }
      }
    }

    return {
      listChats,
      getChatCount() {
        if (counting) return counting;
        const current = version;
        const request = countChats(current).finally(() => { if (counting === request) counting = null; });
        counting = request;
        return request;
      },
      reset,
    };
  }

  function joinCharacters(exports, rows, current) {
    const byId = new Map();
    const unknown = [];
    const newest = [...exports].sort((a, b) => Date.parse(b.created) - Date.parse(a.created));
    for (const bundle of newest) {
      const id = characterId(bundle.character_id);
      const card = {characterId: id, name: bundle.name, bundle, chats: []};
      if (!id) unknown.push(card);
      else if (!byId.has(id)) byId.set(id, card);
    }
    for (const row of [...rows, ...(current ? [current] : [])]) {
      const id = characterId(row.characterId);
      if (!id) continue;
      if (!byId.has(id)) byId.set(id, {characterId: id, name: row.name || 'Unnamed character', chats: []});
      const card = byId.get(id);
      if (!card.avatar && row.avatar) card.avatar = row.avatar;
      if (row.id && !card.chats.some(chat => chat.id === row.id)) card.chats.push(row);
    }
    return [...byId.values(), ...unknown];
  }

  globalThis.smLibrary = {createAccount, joinCharacters, normalizeChat};
})();
