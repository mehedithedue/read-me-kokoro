// popup.js — quick controls and settings.
// Settings go to chrome.storage.sync; every open page picks changes up live.

const { DEFAULTS, HIGHLIGHT_COLORS, SPEEDS, fillVoiceSelect } = globalThis.KokoroSettings;
const $ = (id) => document.getElementById(id);
const save = (patch) => chrome.storage.sync.set(patch);

async function init() {
  const s = await chrome.storage.sync.get(DEFAULTS);

  // Read / Stop act on the current tab (via background.js).
  $('read').addEventListener('click', () => { chrome.runtime.sendMessage({ target: 'bg', cmd: 'tab-read' }); window.close(); });
  $('stop').addEventListener('click', () => chrome.runtime.sendMessage({ target: 'bg', cmd: 'tab-stop' }));

  $('speed').append(...SPEEDS.map((v) => new Option(`${v}×`, String(v), false, Number(s.speed) === v)));
  $('speed').addEventListener('change', (e) => save({ speed: Number(e.target.value) }));

  for (const c of HIGHLIGHT_COLORS) {
    const b = document.createElement('button');
    b.className = `swatch${c.id === s.highlight ? ' on' : ''}`;
    b.title = c.label;
    if (c.value) b.style.background = c.value; else b.textContent = '⊘';
    b.addEventListener('click', () => {
      save({ highlight: c.id });
      document.querySelectorAll('.swatch').forEach((x) => x.classList.toggle('on', x === b));
    });
    $('swatches').append(b);
  }

  for (const key of ['followAlong', 'showButton']) {
    $(key).checked = s[key];
    $(key).addEventListener('change', (e) => save({ [key]: e.target.checked }));
  }
  $('position').value = s.position;
  $('position').addEventListener('change', (e) => save({ position: e.target.value }));

  $('voice').addEventListener('change', (e) => save({ voice: e.target.value }));
  // Until the server answers, show the saved voice so the dropdown isn't empty.
  $('voice').replaceChildren(new Option(s.voice, s.voice, true, true));
  try {
    const res = await fetch(`${s.serverUrl}/v1/audio/voices`, { signal: AbortSignal.timeout(3000) });
    if (!res.ok) throw new Error(String(res.status));
    fillVoiceSelect($('voice'), (await res.json()).voices, s.voice);
    setServer(true);
  } catch {
    setServer(false);
  }
}

function setServer(online) {
  $('server').textContent = online ? 'Server online' : 'Server offline';
  $('server').className = `pill ${online ? 'online' : 'offline'}`;
  $('offline-help').hidden = online;
}

init();
