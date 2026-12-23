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
  if (message.type === 'sm-ready') renew(id);
  return true;
});

// The files in the folder of an unpacked extension may be newer than what runs: then it loads itself again, and the page with it.
async function renew(tab) {
  try {
    const {version} = await (await fetch(chrome.runtime.getURL('manifest.json'), {cache: 'no-store'})).json();
    if (version === chrome.runtime.getManifest().version) return;
    await chrome.storage.local.set({smRenew: tab});
    chrome.runtime.reload();
  } catch { /* it stays as it is */ }
}
chrome.runtime.onInstalled?.addListener(async () => {
  const {smRenew} = await chrome.storage.local.get('smRenew');
  if (smRenew === undefined) return;
  await chrome.storage.local.remove('smRenew');
  chrome.tabs.reload(smRenew).catch(() => {});
});
