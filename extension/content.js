// content.js — runs in every page: gets the text and shows the floating player.
//
// This script owns the reading state (the chunks and the current index),
// because the page lives longer than the service worker, and longer than
// the offscreen player, which Chrome closes after 30 s of silence.

(() => {
  if (window.__kokoroReaderLoaded) return; // guard against double injection
  window.__kokoroReaderLoaded = true;

  const { cleanText, chunkText, CODE_BLOCK_SPOKEN } = globalThis.KokoroText;

  const DEFAULTS = {
    serverUrl: 'http://127.0.0.1:8880',
    voice: 'af_heart',
    speed: 1,
    showButton: true,
  };
  const SPEEDS = [0.75, 1, 1.25, 1.5, 1.75, 2];

  // idle → loading → playing ⇄ paused → idle
  const state = { chunks: [], index: 0, status: 'idle' };

  // ------------------------------------------------------------------ text

  function getText() {
    // 1. Text selected inside a textarea / input
    const el = document.activeElement;
    if (el && (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') &&
        typeof el.selectionStart === 'number' && el.selectionEnd > el.selectionStart) {
      return el.value.slice(el.selectionStart, el.selectionEnd);
    }
    // 2. Normal page selection
    const sel = window.getSelection();
    if (sel && !sel.isCollapsed && sel.toString().trim()) {
      return skipCode(sel.toString(), [...document.querySelectorAll('pre')]
        .filter((pre) => sel.containsNode(pre, true)));
    }
    // 3. Nothing selected: the main content of the page
    const root = document.querySelector('article') ||
      document.querySelector('main, [role="main"]') || document.body;
    return skipCode(root.innerText, [...root.querySelectorAll('pre')]);
  }

  // Rendered pages have no ``` fences, so replace each <pre> block's text.
  function skipCode(text, preElements) {
    for (const pre of preElements) {
      const code = pre.innerText.trim();
      const at = code ? text.indexOf(code) : -1;
      if (at >= 0) text = `${text.slice(0, at)}\n${CODE_BLOCK_SPOKEN}\n${text.slice(at + code.length)}`;
    }
    return text;
  }

  // ------------------------------------------------------------- commands

  async function startReading() {
    const chunks = chunkText(cleanText(getText()));
    if (!chunks.length) {
      showMessage('Nothing to read. Select some text first.');
      return;
    }
    state.chunks = chunks;
    playFrom(0);
  }

  async function playFrom(index) {
    if (!state.chunks.length) return;
    state.index = Math.max(0, Math.min(index, state.chunks.length - 1));
    setStatus('loading');
    send('play', await playPayload());
  }

  async function playPayload() {
    const s = await chrome.storage.sync.get(DEFAULTS);
    return {
      chunks: state.chunks,
      start: state.index,
      voice: s.voice,
      speed: Number(s.speed),
      serverUrl: s.serverUrl,
    };
  }

  async function togglePause() {
    if (state.status === 'playing' || state.status === 'loading') {
      send('pause');
      setStatus('paused');
    } else if (state.status === 'paused') {
      setStatus('loading');
      send('resume', await playPayload());
    }
  }

  function stopReading() {
    send('stop');
    setStatus('idle');
  }

  function send(cmd, payload) {
    try {
      chrome.runtime.sendMessage({ target: 'bg', cmd, payload }).catch(() => {});
    } catch {
      // Happens after the extension is reloaded/updated: this old script
      // is cut off from it until the page is reloaded.
      showMessage('Kokoro Reader was updated. Please reload this page.');
      setStatus('error');
    }
  }

  // Events from the offscreen player (via background.js) and from the
  // context menu / keyboard shortcut.
  chrome.runtime.onMessage.addListener((msg) => {
    if (msg?.target !== 'content') return;
    switch (msg.event) {
      case 'read':     startReading(); break;
      case 'hotkey':   state.status === 'idle' || state.status === 'error'
                         ? startReading() : togglePause(); break;
      case 'loading':  setStatus('loading'); break;
      case 'progress':
      case 'playing':
        if (msg.index >= 0) state.index = msg.index;
        setStatus('playing');
        break;
      case 'paused':   setStatus('paused'); break;
      case 'ended':    setStatus('idle'); showMessage('Finished.'); break;
      case 'stopped':  setStatus('idle'); break;
      case 'error':    setStatus('error'); showMessage(msg.message); break;
    }
  });

  // -------------------------------------------------------------------- UI
  // A Shadow DOM keeps the page's CSS out of our player and ours out of the page.

  let ui = null;

  function buildUi() {
    const host = document.createElement('div');
    host.id = 'kokoro-reader-host';
    host.style.all = 'initial';
    const shadow = host.attachShadow({ mode: 'open' });
    shadow.innerHTML = `
      <style>
        :host { all: initial; }
        .wrap { position: fixed; right: 20px; bottom: 20px; z-index: 2147483647;
                display: flex; flex-direction: column; align-items: flex-end; gap: 8px;
                font: 14px/1.4 system-ui, -apple-system, "Segoe UI", sans-serif; color: #1f1f2e; }
        .launcher { width: 48px; height: 48px; border-radius: 50%; border: none; cursor: pointer;
                    background: linear-gradient(135deg, #7c3aed, #4f46e5); color: #fff;
                    box-shadow: 0 4px 14px rgba(79, 70, 229, .45); display: grid; place-items: center; }
        .launcher[hidden] { display: none; }
        .launcher:hover { transform: scale(1.06); }
        .launcher svg { width: 24px; height: 24px; }
        .panel { width: 300px; background: #fff; border-radius: 14px; padding: 12px 14px;
                 box-shadow: 0 8px 30px rgba(0, 0, 0, .18); border: 1px solid #ececf3; }
        .panel[hidden] { display: none; }
        .top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }
        .status { font-size: 12px; font-weight: 600; color: #6d28d9; }
        .status.error { color: #c62828; }
        .sentence { font-size: 13px; color: #44445a; max-height: 60px; overflow: hidden;
                    display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; }
        .controls { display: flex; align-items: center; gap: 6px; margin-top: 10px; }
        button.ctl { width: 34px; height: 34px; border-radius: 50%; border: none; cursor: pointer;
                     background: #f1effc; color: #4c1d95; font-size: 14px; }
        button.ctl:hover { background: #e4dffb; }
        button.ctl.main { width: 40px; height: 40px; background: #6d28d9; color: #fff; font-size: 16px; }
        button.ctl:disabled { opacity: .4; cursor: default; }
        select { margin-left: auto; border: 1px solid #dcd8ef; border-radius: 8px; padding: 4px 6px;
                 background: #fff; color: #1f1f2e; font: inherit; font-size: 13px; }
        .close { border: none; background: none; cursor: pointer; color: #888; font-size: 16px; padding: 0 2px; }
      </style>
      <div class="wrap">
        <div class="panel" hidden>
          <div class="top">
            <span class="status"></span>
            <button class="close" title="Stop and close">✕</button>
          </div>
          <div class="sentence"></div>
          <div class="controls">
            <button class="ctl" data-act="prev" title="Previous sentence">⏮</button>
            <button class="ctl main" data-act="toggle" title="Pause / resume (Alt+R)">⏸</button>
            <button class="ctl" data-act="next" title="Next sentence">⏭</button>
            <button class="ctl" data-act="stop" title="Stop">⏹</button>
            <select class="speed" title="Speed">
              ${SPEEDS.map((v) => `<option value="${v}">${v}×</option>`).join('')}
            </select>
          </div>
        </div>
        <button class="launcher" title="Read with Kokoro (Alt+R)">
          <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
            <path d="M3 9v6h4l5 5V4L7 9H3z"/>
            <path d="M16.5 12a4.5 4.5 0 0 0-2.5-4v8a4.5 4.5 0 0 0 2.5-4z"/>
            <path d="M14 3.2v2.1a7 7 0 0 1 0 13.4v2.1a9 9 0 0 0 0-17.6z"/>
          </svg>
        </button>
      </div>`;

    const $ = (sel) => shadow.querySelector(sel);
    ui = {
      host,
      panel: $('.panel'),
      status: $('.status'),
      sentence: $('.sentence'),
      toggle: $('[data-act="toggle"]'),
      prev: $('[data-act="prev"]'),
      next: $('[data-act="next"]'),
      speed: $('.speed'),
      launcher: $('.launcher'),
    };

    ui.launcher.addEventListener('click', () => {
      if (state.status === 'idle' || state.status === 'error') startReading();
      else togglePause();
    });
    $('.close').addEventListener('click', () => { stopReading(); ui.panel.hidden = true; });
    $('[data-act="stop"]').addEventListener('click', stopReading);
    ui.toggle.addEventListener('click', togglePause);
    ui.prev.addEventListener('click', () => playFrom(state.index - 1));
    ui.next.addEventListener('click', () => playFrom(state.index + 1));
    ui.speed.addEventListener('change', async () => {
      await chrome.storage.sync.set({ speed: Number(ui.speed.value) });
      // Re-request the current sentence at the new speed.
      if (state.status === 'playing' || state.status === 'loading') playFrom(state.index);
    });

    // Clicking the player must not clear the page selection (so "read
    // selection" still works), but the speed dropdown needs its mousedown.
    host.addEventListener('mousedown', (e) => {
      if (e.composedPath()[0]?.tagName !== 'SELECT') e.preventDefault();
    });

    document.documentElement.appendChild(host);
  }

  function ensureUi() {
    if (!ui) buildUi();
    return ui;
  }

  const LABELS = {
    idle: 'Ready',
    loading: 'Loading…',
    playing: 'Reading',
    paused: 'Paused',
    error: 'Problem',
  };

  async function setStatus(status) {
    state.status = status;
    const u = ensureUi();
    const active = status !== 'idle';
    if (active) u.panel.hidden = false;
    u.status.textContent = LABELS[status];
    u.status.classList.toggle('error', status === 'error');
    u.toggle.textContent = status === 'paused' ? '▶' : '⏸';
    u.prev.disabled = !active || state.index <= 0;
    u.next.disabled = !active || state.index >= state.chunks.length - 1;
    if (status !== 'error' && state.chunks.length) {
      u.sentence.textContent = state.chunks[state.index] || '';
    }
    u.launcher.title = active && status !== 'error' ? 'Pause / resume (Alt+R)' : 'Read with Kokoro (Alt+R)';
    const { speed } = await chrome.storage.sync.get(DEFAULTS);
    u.speed.value = String(speed);
    if (status === 'idle') applyButtonSetting();
  }

  function showMessage(text) {
    const u = ensureUi();
    u.panel.hidden = false;
    u.sentence.textContent = text;
  }

  // The floating button can be turned off in the popup; the player still
  // appears when reading starts from the menu or Alt+R.
  async function applyButtonSetting() {
    const { showButton } = await chrome.storage.sync.get(DEFAULTS);
    if (showButton) ensureUi().launcher.hidden = false;
    else if (ui) ui.launcher.hidden = state.status === 'idle';
  }

  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === 'sync' && 'showButton' in changes) applyButtonSetting();
  });

  applyButtonSetting();
})();
