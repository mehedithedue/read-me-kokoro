// background.js — the extension's service worker: a message router.
//
// It holds no reading state on purpose. Chrome stops service workers after
// ~30 s idle, so anything kept here would be lost. The page (content.js)
// owns "what to read / where we are"; the offscreen document owns playback.
//
//   content.js ──{target:'bg', cmd}──▶ background ──{target:'offscreen'}──▶ offscreen.js
//   content.js ◀──{target:'content'}── background ◀──{target:'bg-event'}──  offscreen.js

const OFFSCREEN_PATH = 'offscreen.html';
const MENU_ID = 'kokoro-read';

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: MENU_ID,
    title: 'Read with Kokoro',
    contexts: ['selection', 'page'],
  });
});

chrome.contextMenus.onClicked.addListener((info, tab) => {
  if (info.menuItemId === MENU_ID && tab?.id !== undefined) {
    toTab(tab.id, { event: 'read' });
  }
});

chrome.commands.onCommand.addListener((command, tab) => {
  if (command === 'read-aloud' && tab?.id !== undefined) {
    toTab(tab.id, { event: 'hotkey' });
  }
});

chrome.runtime.onMessage.addListener((msg, sender) => {
  if (msg?.target === 'bg' && sender.tab?.id !== undefined) {
    handleFromPage(msg, sender.tab.id);
  } else if (msg?.target === 'bg-event') {
    toTab(msg.tabId, msg.payload);
  }
  // No sendResponse: all replies travel as separate events.
});

async function handleFromPage(msg, tabId) {
  switch (msg.cmd) {
    case 'play':
      await ensureOffscreen();
      await toOffscreen({ cmd: 'play', tabId, ...msg.payload });
      break;
    case 'resume':
      // The offscreen document closes itself after 30 s of silence (e.g. a
      // long pause). If it's gone, start again from where the page says.
      if (await hasOffscreen()) {
        await toOffscreen({ cmd: 'resume', tabId, fallback: { tabId, ...msg.payload } });
      } else {
        await ensureOffscreen();
        await toOffscreen({ cmd: 'play', tabId, ...msg.payload });
      }
      break;
    case 'pause':
    case 'stop':
      if (await hasOffscreen()) await toOffscreen({ cmd: msg.cmd, tabId });
      else toTab(tabId, { event: 'stopped' });
      break;
  }
}

function toTab(tabId, payload) {
  // Fails on pages without our content script (chrome://, Web Store, tabs
  // opened before install). Nothing useful to do there, so ignore.
  chrome.tabs.sendMessage(tabId, { target: 'content', ...payload }).catch(() => {});
}

async function hasOffscreen() {
  const contexts = await chrome.runtime.getContexts({
    contextTypes: ['OFFSCREEN_DOCUMENT'],
    documentUrls: [chrome.runtime.getURL(OFFSCREEN_PATH)],
  });
  return contexts.length > 0;
}

let creating = null; // shared promise: two quick clicks must not create two documents
async function ensureOffscreen() {
  if (await hasOffscreen()) return;
  creating ??= chrome.offscreen
    .createDocument({
      url: OFFSCREEN_PATH,
      reasons: ['AUDIO_PLAYBACK'],
      justification: 'Play text-to-speech audio streamed from the local Kokoro server.',
    })
    .finally(() => { creating = null; });
  await creating;
}

// The new document may need a moment before its listener is registered.
async function toOffscreen(msg) {
  for (let attempt = 0; attempt < 20; attempt++) {
    try {
      await chrome.runtime.sendMessage({ target: 'offscreen', ...msg });
      return;
    } catch {
      await new Promise((r) => setTimeout(r, 50));
    }
  }
}
