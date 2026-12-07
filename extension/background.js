// background.js — the extension's service worker: a message router.
//
// It holds no reading state on purpose. Chrome stops service workers after
// ~30 s idle, so anything kept here would be lost. The page (content.js)
// owns "what to read / where we are"; the offscreen document owns playback.
//
//   content.js ──{target:'bg', cmd}──▶ background ──{target:'offscreen'}──▶ offscreen.js
//   content.js ◀──{target:'content'}── background ◀──{target:'bg-event'}──  offscreen.js
//   popup.js   ──{target:'bg', cmd:'tab-read' | 'tab-stop'}──▶ background ──▶ active tab

importScripts('lib/settings.js', 'lib/engines.js'); // KokoroSettings.DEFAULTS, KokoroEngines.BROWSER_VOICES

const OFFSCREEN_PATH = 'offscreen.html';
const MENU_READ = 'kokoro-read';
const MENU_FROM_HERE = 'kokoro-read-from-here';
const CLOSE_AFTER_IDLE_MS = 3000; // free the audio page soon after reading ends

chrome.runtime.onInstalled.addListener(() => {
  // removeAll first: on an update, re-creating an existing id would fail.
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({ id: MENU_READ, title: 'Read with Kokoro', contexts: ['selection', 'page'] });
    chrome.contextMenus.create({ id: MENU_FROM_HERE, title: 'Read from here', contexts: ['page', 'link'] });
  });
});

chrome.contextMenus.onClicked.addListener((info, tab) => {
  if (tab?.id === undefined) return;
  if (info.menuItemId === MENU_READ) toTab(tab.id, { event: 'read' });
  if (info.menuItemId === MENU_FROM_HERE) toTab(tab.id, { event: 'read-from-here' });
});

chrome.commands.onCommand.addListener((command, tab) => {
  if (tab?.id === undefined) return;
  if (command === 'read-aloud') toTab(tab.id, { event: 'hotkey' });
  if (command === 'stop-reading') toTab(tab.id, { event: 'stop' });
  if (command === 'next-sentence') toTab(tab.id, { event: 'next' });
  if (command === 'previous-sentence') toTab(tab.id, { event: 'prev' });
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg?.target === 'bg-event') {
    onPlayerEvent(msg);
    return;
  }
  if (msg?.target !== 'bg') return;

  switch (msg.cmd) {
    case 'voices':
      // Content scripts run under the page's network rules, so the
      // extension (which has host permission) fetches the list for them.
      fetchVoices().then(sendResponse);
      return true; // keep the channel open for the async reply
    case 'tab-read':
    case 'tab-stop':
      activeTabId().then((id) => id !== undefined && toTab(id, { event: msg.cmd === 'tab-read' ? 'read' : 'stop' }));
      return;
    default:
      if (sender.tab?.id !== undefined) handleFromPage(msg, sender.tab.id);
  }
});

async function handleFromPage(msg, tabId) {
  switch (msg.cmd) {
    case 'play':
      cancelClose();
      await ensureOffscreen();
      await toOffscreen({ cmd: 'play', tabId, ...msg.payload });
      break;
    case 'resume':
      cancelClose();
      // The offscreen document may be gone (closed after ending, or by
      // Chrome after 30 s of silence). Then start again where the page says.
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

function onPlayerEvent(msg) {
  if (msg.tabId !== undefined && msg.payload) toTab(msg.tabId, msg.payload);
  // `idle` = the player has nothing left to do (ended, stopped, error).
  if (msg.idle) scheduleClose();
}

// --------------------------------------------------- offscreen lifecycle

let closeTimer = null;
function scheduleClose() {
  cancelClose();
  closeTimer = setTimeout(async () => {
    closeTimer = null;
    if (await hasOffscreen()) chrome.offscreen.closeDocument().catch(() => {});
  }, CLOSE_AFTER_IDLE_MS);
}
function cancelClose() {
  clearTimeout(closeTimer);
  closeTimer = null;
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
      // WORKERS: the in-browser engine runs the model in a Web Worker here.
      reasons: ['AUDIO_PLAYBACK', 'WORKERS'],
      justification: 'Play text-to-speech audio from the local Kokoro server or the in-browser Kokoro model.',
    })
    .finally(() => { creating = null; });
  await creating;
}

// A new document may need a moment before its listener is registered.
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

// ------------------------------------------------------------- helpers

function toTab(tabId, payload) {
  // Fails on pages without our content script (chrome://, Web Store, tabs
  // opened before install). Nothing useful to do there, so ignore.
  chrome.tabs.sendMessage(tabId, { target: 'content', ...payload }).catch(() => {});
}

async function activeTabId() {
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  return tab?.id;
}

// The voices the engine that will read can actually speak: the server's
// list, or the in-browser engine's (Engine = In browser, or Auto with the
// server off). null only when Engine = Local server and it's offline.
async function fetchVoices() {
  const { serverUrl, engine } = await chrome.storage.sync.get(KokoroSettings.DEFAULTS);
  const browserVoices = KokoroEngines.BROWSER_VOICES;
  if (engine === 'browser') return browserVoices;
  try {
    const res = await fetch(`${serverUrl}/v1/audio/voices`, { signal: AbortSignal.timeout(3000) });
    if (res.ok) return (await res.json()).voices;
  } catch { /* offline */ }
  return engine === 'server' ? null : browserVoices;
}
