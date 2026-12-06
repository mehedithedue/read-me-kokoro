// popup.js — server status, voice, speed and the floating-button setting.
// Settings go to chrome.storage.sync; content.js reads them on every play.

const DEFAULTS = {
  serverUrl: 'http://127.0.0.1:8880',
  voice: 'af_heart',
  speed: 1,
  showButton: true,
};

// Kokoro voice ids start with a language letter and a gender letter: "af_heart".
const LANGUAGES = {
  a: 'American English', b: 'British English', e: 'Spanish', f: 'French',
  h: 'Hindi', i: 'Italian', j: 'Japanese', p: 'Portuguese (BR)', z: 'Mandarin Chinese',
};

const $ = (id) => document.getElementById(id);

async function init() {
  const settings = await chrome.storage.sync.get(DEFAULTS);
  $('speed').value = String(settings.speed);
  $('showButton').checked = settings.showButton;

  $('voice').addEventListener('change', (e) => chrome.storage.sync.set({ voice: e.target.value }));
  $('speed').addEventListener('change', (e) => chrome.storage.sync.set({ speed: Number(e.target.value) }));
  $('showButton').addEventListener('change', (e) => chrome.storage.sync.set({ showButton: e.target.checked }));

  // Until the server answers, show the saved voice so the dropdown isn't empty.
  $('voice').replaceChildren(new Option(settings.voice, settings.voice, true, true));

  try {
    const res = await fetch(`${settings.serverUrl}/v1/audio/voices`, { signal: AbortSignal.timeout(3000) });
    if (!res.ok) throw new Error(String(res.status));
    const { voices } = await res.json();
    setServer(true);
    fillVoices(voices, settings.voice);
  } catch {
    setServer(false);
  }
}

function setServer(online) {
  const pill = $('server');
  pill.textContent = online ? 'Server online' : 'Server offline';
  pill.className = `pill ${online ? 'online' : 'offline'}`;
  $('offline-help').hidden = online;
}

function fillVoices(voices, selected) {
  const groups = new Map();
  for (const v of voices) {
    const id = typeof v === 'string' ? v : v.id;
    const language = LANGUAGES[id[0]] || 'Other';
    if (!groups.has(language)) groups.set(language, []);
    const gender = id[1] === 'f' ? '♀' : id[1] === 'm' ? '♂' : '';
    const name = id.slice(3).replace(/_/g, ' ');
    const grade = v.overall_grade ? ` · ${v.overall_grade}` : '';
    groups.get(language).push(new Option(`${name} ${gender}${grade}`, id, false, id === selected));
  }
  const select = $('voice');
  select.replaceChildren();
  for (const [language, options] of groups) {
    const group = document.createElement('optgroup');
    group.label = language;
    group.append(...options);
    select.append(group);
  }
  select.value = selected;
}

init();
