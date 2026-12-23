'use strict';

const frameURL = chrome.runtime.getURL('frame.html');
const pendingOpen = (id) => 'smOpen:' + id;
const pendingSelection = (id) => 'smSelection:' + id;
const isJanitor = (url = '') => /^https:\/\/(www\.)?janitorai\.com(?:\/|$)/.test(url);

async function takeOpen(id) {
  const key = pendingOpen(id);
  const stored = await chrome.storage.session.get(key);
  if (!stored[key]) return false;
  await chrome.storage.session.remove(key);
  return true;
}

chrome.action.onClicked.addListener(async (tab) => {
  if (isJanitor(tab.url) || isJanitor(tab.pendingUrl)) {
    try { await chrome.tabs.sendMessage(tab.id, {type: 'sm-toggle'}, {frameId: 0}); }
    catch { await chrome.storage.session.set({[pendingOpen(tab.id)]: true}); }
    return;
  }
  const next = await chrome.tabs.create({url: 'https://janitorai.com/'});
  await chrome.storage.session.set({[pendingOpen(next.id)]: true});
});

chrome.tabs.onRemoved.addListener((id) => {
  chrome.storage.session.remove([pendingOpen(id), pendingSelection(id)]);
});

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  const id = sender.tab?.id;
  if (id === undefined) return;
  const fromFrame = sender.url === frameURL;
  const topJanitor = sender.frameId === 0 && isJanitor(sender.url);
  let result;
  if (message.type === 'sm-frame' && fromFrame) result = Promise.resolve({id});
  else if (message.type === 'sm-ready' && topJanitor) result = takeOpen(id).then(open => ({open}));
  else return;
  result.then(respond, error => respond({error: error.message}));
  return true;
});
