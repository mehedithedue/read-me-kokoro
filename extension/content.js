// content.js — runs in every page: gets the text, shows the floating player,
// and highlights the sentence being read.
//
// This script owns the reading state (chunks + current index), because the
// page lives longer than the service worker and the offscreen player.

(() => {
  if (window.__kokoroReaderLoaded) return; // guard against double injection
  window.__kokoroReaderLoaded = true;

  const { cleanText, chunkText, tokenize, locateChunks, WORD, CODE_BLOCK_SPOKEN, SECTION_BREAK } = globalThis.KokoroText;
  const { DEFAULTS, HIGHLIGHT_COLORS, SPEEDS, fillVoiceSelect } = globalThis.KokoroSettings;
  const { findLastAiReply, findAiReplyContaining, findQaParts, isQaArea } = globalThis.KokoroSites;

  // idle → loading → playing ⇄ paused → idle   (or error)
  const state = {
    status: 'idle',
    chunks: [],
    index: 0,
    source: '',      // 'selection' | 'AI reply' | 'Q&A' | 'page' | 'text field'
    words: null,     // { pos: [{node,start,end}] } — page words, for highlighting
    locs: [],        // per chunk: { start, end } word indexes, or null
    roots: [],       // the element(s) the text came from, in reading order
    clip: null,
    engineLabel: '', // e.g. "Lite · CPU", "Browser · WebGPU"
  };
  let settings = { ...DEFAULTS };

  const getSettings = async () => (settings = await chrome.storage.sync.get(DEFAULTS));
  const saveSetting = (patch) => chrome.storage.sync.set(patch);

  // ------------------------------------------------------------ find text

  function getSource() {
    // 1. Selected text inside a textarea / input (can't be highlighted)
    const el = document.activeElement;
    if (el && (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') &&
        typeof el.selectionStart === 'number' && el.selectionEnd > el.selectionStart) {
      return { kind: 'text field', text: el.value.slice(el.selectionStart, el.selectionEnd) };
    }
    // 2. Normal page selection
    const sel = window.getSelection();
    if (sel && !sel.isCollapsed && sel.toString().trim()) {
      const clip = sel.getRangeAt(0).cloneRange();
      const pres = [...document.querySelectorAll('pre')].filter((p) => sel.containsNode(p, true));
      return { kind: 'selection', text: skipCode(sel.toString(), pres), roots: [clip.commonAncestorContainer], clip };
    }
    // 3. On AI chat sites: the newest assistant reply
    const reply = findLastAiReply(document, location.hostname);
    if (reply) {
      return { kind: 'AI reply', text: skipCode(reply.innerText, [...reply.querySelectorAll('pre')]), roots: [reply] };
    }
    // 4. On Q&A sites: the question and its answers
    const qa = qaSource();
    if (qa) return qa;
    // 5. Otherwise the main content of the page
    const root = findMainContent();
    return { kind: 'page', text: skipCode(root.innerText, [...root.querySelectorAll('pre')]), roots: [root] };
  }

  // Title, question and answers as one text, with "Answer 2." before each
  // answer (spoken only: it isn't on the page, so it simply isn't highlighted).
  // Section breaks keep every part's sentences apart, so one sentence (and
  // its highlight) never spans two answers or the votes between them.
  function qaSource() {
    const parts = findQaParts(document, location.hostname);
    if (!parts) return null;
    const text = parts.map(({ el, label }) =>
      (label ? `${label}\n` : '') + skipCode(el.innerText, [...el.querySelectorAll('pre')])).join(SECTION_BREAK);
    return { kind: 'Q&A', text, roots: parts.map((p) => p.el) };
  }

  // The element holding the page's main text, so menus, sidebars and
  // footers aren't read. Uses the page's own tags when they're clear;
  // otherwise picks the element whose direct <p> children hold the most
  // text (a cheap "readability" heuristic: no layout, one pass).
  function findMainContent() {
    const articles = document.querySelectorAll('article');
    if (articles.length === 1 && articles[0].textContent.trim().length > 200) return articles[0];
    const main = document.querySelector('main, [role="main"]');
    if (main && main.textContent.trim().length > 200) return main;

    const score = new Map();
    for (const p of document.querySelectorAll('p')) {
      const length = p.textContent.trim().length;
      if (length < 40 || !p.parentElement) continue; // skip captions, buttons
      score.set(p.parentElement, (score.get(p.parentElement) || 0) + length);
    }
    let best = null;
    let bestScore = 0;
    for (const [el, value] of score) if (value > bestScore) { best = el; bestScore = value; }
    return bestScore >= 300 ? best : document.body;
  }

  // "Read from here": the element to read when the user points at `node`.
  function getSourceAt(node) {
    if (isQaArea(node, location.hostname)) {
      const qa = qaSource();
      if (qa) return qa;
    }
    const reply = findAiReplyContaining(node, location.hostname);
    const main = findMainContent();
    const root = reply || (main.contains(node) ? main : document.body);
    return {
      kind: reply ? 'AI reply' : 'page',
      text: skipCode(root.innerText, [...root.querySelectorAll('pre')]),
      roots: [root],
    };
  }

  // Text position under the mouse pointer (Chrome 128+ has the standard
  // caretPositionFromPoint; older versions the WebKit caretRangeFromPoint).
  function caretAt(x, y) {
    const pos = document.caretPositionFromPoint?.(x, y);
    if (pos?.offsetNode) return { node: pos.offsetNode, offset: pos.offset };
    const range = document.caretRangeFromPoint?.(x, y);
    return range ? { node: range.startContainer, offset: range.startOffset } : null;
  }

  // Index of the first indexed word that ends after the caret, or -1.
  function wordIndexAt(pos, caret) {
    const here = document.createRange();
    here.setStart(caret.node, caret.offset);
    for (let i = 0; i < pos.length; i++) {
      if (pos[i].node.isConnected && here.comparePoint(pos[i].node, pos[i].end) >= 0) return i;
    }
    return -1;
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

  // ----------------------------------------------------- word index (DOM)
  // Every visible word under `root` with the text node and offsets it came
  // from, so a chunk's word span can become a DOM Range to highlight.

  function buildWordIndex(roots, clip) {
    const words = [];
    const pos = [];
    for (const root of roots) indexWords(root, clip, words, pos);
    return words.length ? { words, pos } : null;
  }

  function indexWords(root, clip, words, pos) {
    const element = root.nodeType === Node.ELEMENT_NODE ? root : root.parentElement;
    if (!element) return;
    const visible = new Map();
    const isVisible = (el) => {
      if (!visible.has(el)) visible.set(el, el.checkVisibility ? el.checkVisibility() : true);
      return visible.get(el);
    };
    const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        const parent = node.parentElement;
        if (!parent || parent.closest('script, style, noscript, textarea, #kokoro-reader-host')) return NodeFilter.FILTER_REJECT;
        if (clip && !clip.intersectsNode(node)) return NodeFilter.FILTER_REJECT;
        return isVisible(parent) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
      },
    });
    for (let node; (node = walker.nextNode());) {
      const from = clip && node === clip.startContainer ? clip.startOffset : 0;
      const to = clip && node === clip.endContainer ? clip.endOffset : node.data.length;
      const re = new RegExp(WORD.source, 'gu');
      re.lastIndex = from;
      for (let m; (m = re.exec(node.data)) && m.index < to;) {
        words.push(m[0].toLowerCase().replace(/’/g, "'"));
        pos.push({ node, start: m.index, end: m.index + m[0].length });
      }
    }
  }

  // ------------------------------------------------------------ highlight
  // CSS Custom Highlight API: paints a Range without changing the page's
  // DOM at all, so it can't break the site's layout or scripts, and costs
  // almost nothing. Colours are defined in content.css.

  const HIGHLIGHT_NAMES = HIGHLIGHT_COLORS.filter((c) => c.value).map((c) => `kokoro-${c.id}`);

  function clearHighlight() {
    if (!globalThis.CSS?.highlights) return;
    for (const name of HIGHLIGHT_NAMES) CSS.highlights.delete(name);
  }

  function highlightChunk(i) {
    clearHighlight();
    if (!globalThis.CSS?.highlights || settings.highlight === 'off') return;
    const loc = state.locs[i];
    const pos = state.words?.pos;
    if (!loc || !pos) return;
    const a = pos[loc.start];
    const b = pos[loc.end];
    if (!a?.node.isConnected || !b?.node.isConnected) return; // page re-rendered

    const range = new Range();
    range.setStart(a.node, a.start);
    // Include punctuation right after the last word (". , ! ?").
    const tail = b.node.data.slice(b.end).match(/^[.,!?;:…"')\]]*/)[0].length;
    range.setEnd(b.node, b.end + tail);
    CSS.highlights.set(`kokoro-${settings.highlight}`, new Highlight(range));

    if (settings.followAlong) {
      const rect = range.getBoundingClientRect();
      const offscreen = rect.top < 40 || rect.bottom > window.innerHeight - 140;
      if (offscreen && rect.height) {
        // scrollIntoView also works inside scrolling panels (e.g. chat apps).
        a.node.parentElement.scrollIntoView({ block: 'center', behavior: 'smooth' });
      }
    }
  }

  // ------------------------------------------------------------- commands

  // caret: optional { node, offset } to start from ("read from here").
  async function startReading(caret) {
    const source = caret ? getSourceAt(caret.node) : getSource();
    const chunks = chunkText(cleanText(source.text || ''));
    if (!chunks.length) {
      showMessage('Nothing to read here. Select some text first.');
      return;
    }
    state.chunks = chunks;
    state.source = source.kind;
    state.roots = source.roots || [];
    state.clip = source.clip || null;
    state.words = state.roots.length ? buildWordIndex(state.roots, state.clip) : null;
    state.locs = state.words ? locateChunks(state.words.words, chunks) : [];

    let start = 0;
    if (caret && state.words) {
      const word = wordIndexAt(state.words.pos, caret);
      const chunk = word < 0 ? -1 : state.locs.findIndex((loc) => loc && loc.end >= word);
      if (chunk >= 0) start = chunk;
    }
    playFrom(start);
  }

  function readFromPoint(x, y) {
    const caret = caretAt(x, y);
    if (caret && !ui?.host.contains(caret.node)) startReading(caret);
  }

  // Alt+click any text: start reading from there. Capture phase + stop, so
  // the page (or Chrome's Alt+click = download link) doesn't also react.
  document.addEventListener('click', (e) => {
    if (!e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0) return;
    if (ui && e.composedPath().includes(ui.host)) return;
    e.preventDefault();
    e.stopPropagation();
    readFromPoint(e.clientX, e.clientY);
  }, true);

  // Remember where the context menu was opened, for "Read from here".
  let lastContextPoint = null;
  document.addEventListener('contextmenu', (e) => { lastContextPoint = { x: e.clientX, y: e.clientY }; }, true);

  async function playFrom(index) {
    if (!state.chunks.length) return;
    state.index = Math.max(0, Math.min(index, state.chunks.length - 1));
    setStatus('loading');
    send('play', await playPayload());
  }

  async function playPayload() {
    const s = await getSettings();
    // Remembered per device (storage.local): WebGPU gave broken audio here.
    const { webgpuBroken = false } = await chrome.storage.local.get('webgpuBroken');
    return {
      chunks: state.chunks, start: state.index, voice: s.voice, speed: Number(s.speed), serverUrl: s.serverUrl,
      engine: s.engine, forceWasm: s.forceWasm, idleMinutes: Number(s.browserIdleMinutes), webgpuBroken,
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

  const isActive = () => ['playing', 'paused', 'loading'].includes(state.status) && state.chunks.length > 0;

  function stopReading() {
    send('stop');
    setStatus('idle');
  }

  function send(cmd, payload) {
    try {
      return chrome.runtime.sendMessage({ target: 'bg', cmd, payload }).catch(() => null);
    } catch {
      // After the extension is reloaded/updated, this old copy of the script
      // is cut off until the page is reloaded.
      showMessage('Read Me, Kokoro was updated. Please reload this page.');
      setStatus('error');
      return Promise.resolve(null);
    }
  }

  chrome.runtime.onMessage.addListener((msg) => {
    if (msg?.target !== 'content') return;
    switch (msg.event) {
      case 'read':     startReading(); break;
      case 'read-from-here':
        if (lastContextPoint) readFromPoint(lastContextPoint.x, lastContextPoint.y);
        else startReading();
        break;
      case 'stop':     stopReading(); break;
      case 'next':     if (isActive()) playFrom(state.index + 1); break;
      case 'prev':     if (isActive()) playFrom(state.index - 1); break;
      case 'hotkey':   ['idle', 'error'].includes(state.status) ? startReading() : togglePause(); break;
      case 'loading':  setStatus('loading'); break;
      case 'progress':
      case 'playing':
        if (msg.index >= 0) state.index = msg.index;
        setStatus('playing');
        break;
      case 'paused':   setStatus('paused'); break;
      case 'engine':
        state.engineLabel = msg.label;
        ensureUi().engine.textContent = msg.label;
        break;
      case 'model-progress':
        showMessage(`Loading the voice model: ${msg.percent}% (the first time it downloads ~325 MB)`);
        break;
      case 'notice':   showMessage(msg.message); break;
      case 'webgpu-broken':
        chrome.storage.local.set({ webgpuBroken: true });
        showMessage(`WebGPU gave broken audio (${msg.reason}) on this computer, so Kokoro switched to the CPU (WASM). This is remembered.`);
        break;
      case 'ended':    setStatus('idle'); showMessage('Finished.'); break;
      case 'stopped':  setStatus('idle'); break;
      case 'error':    setStatus('error'); showMessage(msg.message); break;
    }
  });

  // -------------------------------------------------------------------- UI
  // Shadow DOM keeps the page's CSS out of the player and ours out of the page.

  let ui = null;

  function buildUi() {
    const host = document.createElement('div');
    host.id = 'kokoro-reader-host';
    host.style.all = 'initial';
    const shadow = host.attachShadow({ mode: 'open' });
    const swatches = HIGHLIGHT_COLORS.map((c) =>
      `<button class="swatch${c.value ? '' : ' none'}" data-color="${c.id}" title="${c.label}"
        aria-label="Highlight: ${c.label}" style="${c.value ? `background:${c.value}` : ''}">${c.value ? '' : '⊘'}</button>`).join('');

    shadow.innerHTML = `
      <style>
        :host { all: initial; }
        .wrap { position: fixed; right: 20px; bottom: 20px; z-index: 2147483647;
                display: flex; flex-direction: column; align-items: flex-end; gap: 8px;
                font: 14px/1.4 system-ui, -apple-system, "Segoe UI", sans-serif;
                --bg: #fff; --fg: #1f1f2e; --muted: #5b5b70; --soft: #f1effc; --soft-hover: #e4dffb;
                --accent: #6d28d9; --border: #ececf3; color: var(--fg); }
        .wrap.left { right: auto; left: 20px; align-items: flex-start; }
        @media (prefers-color-scheme: dark) {
          .wrap { --bg: #1e1e2a; --fg: #ececf4; --muted: #a8a8bd; --soft: #2d2a40;
                  --soft-hover: #3a3654; --accent: #a78bfa; --border: #34344a; }
        }
        .launcher { width: 48px; height: 48px; border-radius: 50%; border: none; cursor: pointer;
                    background: linear-gradient(135deg, #7c3aed, #4f46e5); color: #fff;
                    box-shadow: 0 4px 14px rgba(79, 70, 229, .45); display: grid; place-items: center; }
        .launcher[hidden] { display: none; }
        .launcher:hover { transform: scale(1.06); }
        .launcher svg { width: 24px; height: 24px; }
        .panel { width: 310px; background: var(--bg); border-radius: 14px; padding: 12px 14px;
                 box-shadow: 0 8px 30px rgba(0, 0, 0, .22); border: 1px solid var(--border); }
        .panel[hidden], .settings[hidden] { display: none; }
        .top { display: flex; align-items: center; gap: 6px; margin-bottom: 6px; }
        .status { font-size: 12px; font-weight: 600; color: var(--accent); }
        .status.error { color: #e5484d; }
        .count { font-size: 11px; color: var(--muted); margin-right: auto; }
        .icon { border: none; background: none; cursor: pointer; color: var(--muted);
                font-size: 15px; padding: 2px 4px; border-radius: 6px; }
        .icon:hover, .icon.on { background: var(--soft); color: var(--fg); }
        .engine { font-size: 10.5px; color: var(--muted); margin: -2px 0 6px; }
        .engine:empty { display: none; }
        .sentence { font-size: 13px; color: var(--muted); max-height: 60px; overflow: hidden;
                    display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; }
        .progress { height: 6px; margin-top: 10px; border-radius: 3px; background: var(--soft);
                    cursor: pointer; position: relative; }
        .progress:hover { height: 8px; margin-top: 9px; }
        .progress .fill { position: absolute; inset: 0 auto 0 0; border-radius: 3px;
                          background: var(--accent); width: 0; transition: width .2s; }
        .controls { display: flex; align-items: center; gap: 6px; margin-top: 10px; }
        button.ctl { width: 34px; height: 34px; border-radius: 50%; border: none; cursor: pointer;
                     background: var(--soft); color: var(--accent); font-size: 14px; }
        button.ctl:hover { background: var(--soft-hover); }
        button.ctl.main { width: 40px; height: 40px; background: var(--accent); color: #fff; font-size: 16px; }
        button.ctl:disabled { opacity: .4; cursor: default; }
        select { border: 1px solid var(--border); border-radius: 8px; padding: 4px 6px;
                 background: var(--bg); color: var(--fg); font: inherit; font-size: 13px; }
        .controls select { margin-left: auto; }
        .settings { margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--border);
                    display: grid; gap: 8px; font-size: 12px; color: var(--muted); }
        .settings .row { display: flex; align-items: center; gap: 6px; }
        .settings .row > span { width: 64px; }
        .settings select { flex: 1; min-width: 0; }
        .swatch { width: 20px; height: 20px; border-radius: 50%; border: 2px solid transparent;
                  cursor: pointer; padding: 0; font-size: 12px; line-height: 1; color: var(--muted); }
        .swatch.none { background: var(--soft); }
        .swatch.on { border-color: var(--fg); }
        label.row { cursor: pointer; }
        button:focus-visible, select:focus-visible, input:focus-visible, .progress:focus-visible {
          outline: 2px solid var(--accent); outline-offset: 2px; }
      </style>
      <div class="wrap">
        <div class="panel" role="region" aria-label="Read Me, Kokoro player" hidden>
          <div class="top">
            <span class="status" role="status" aria-live="polite"></span>
            <span class="count"></span>
            <button class="icon gear" title="Options" aria-label="Options" aria-expanded="false">⚙</button>
            <button class="icon close" title="Stop and close (Esc)" aria-label="Stop and close">✕</button>
          </div>
          <div class="engine" title="Which speech engine is reading"></div>
          <div class="sentence"></div>
          <div class="progress" role="slider" tabindex="0" aria-label="Sentence"
               title="Click to jump · arrow keys move by sentence"><div class="fill"></div></div>
          <div class="controls">
            <button class="ctl" data-act="prev" title="Previous sentence (Alt+,)" aria-label="Previous sentence">⏮</button>
            <button class="ctl main" data-act="toggle" title="Pause / resume (Alt+R)" aria-label="Pause">⏸</button>
            <button class="ctl" data-act="next" title="Next sentence (Alt+.)" aria-label="Next sentence">⏭</button>
            <button class="ctl" data-act="stop" title="Stop (Alt+Shift+R)" aria-label="Stop">⏹</button>
            <select class="speed" title="Speed" aria-label="Speed">
              ${SPEEDS.map((v) => `<option value="${v}">${v}×</option>`).join('')}
            </select>
          </div>
          <div class="settings" hidden>
            <div class="row"><span>Highlight</span>${swatches}</div>
            <label class="row"><span>Follow</span><input type="checkbox" class="follow"> scroll to the sentence</label>
            <div class="row"><span>Voice</span><select class="voice" aria-label="Voice"></select></div>
          </div>
        </div>
        <button class="launcher" title="Read with Kokoro (Alt+R)" aria-label="Read with Kokoro">
          <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
            <path d="M3 9v6h4l5 5V4L7 9H3z"/>
            <path d="M16.5 12a4.5 4.5 0 0 0-2.5-4v8a4.5 4.5 0 0 0 2.5-4z"/>
            <path d="M14 3.2v2.1a7 7 0 0 1 0 13.4v2.1a9 9 0 0 0 0-17.6z"/>
          </svg>
        </button>
      </div>`;

    const $ = (sel) => shadow.querySelector(sel);
    ui = {
      host, shadow,
      wrap: $('.wrap'), panel: $('.panel'), status: $('.status'), count: $('.count'),
      sentence: $('.sentence'), toggle: $('[data-act="toggle"]'),
      prev: $('[data-act="prev"]'), next: $('[data-act="next"]'),
      speed: $('.speed'), launcher: $('.launcher'), gear: $('.gear'),
      settings: $('.settings'), follow: $('.follow'), voice: $('.voice'),
      progress: $('.progress'), fill: $('.progress .fill'), engine: $('.engine'),
    };
    // Click anywhere on the bar to jump to that sentence.
    ui.progress.addEventListener('click', (e) => {
      if (!state.chunks.length) return;
      const r = ui.progress.getBoundingClientRect();
      const fraction = Math.min(Math.max((e.clientX - r.left) / r.width, 0), 0.999);
      playFrom(Math.floor(fraction * state.chunks.length));
    });

    ui.launcher.addEventListener('click', () =>
      (['idle', 'error'].includes(state.status) ? startReading() : togglePause()));
    $('.close').addEventListener('click', () => { stopReading(); ui.panel.hidden = true; });
    $('[data-act="stop"]').addEventListener('click', stopReading);
    ui.toggle.addEventListener('click', togglePause);
    ui.prev.addEventListener('click', () => playFrom(state.index - 1));
    ui.next.addEventListener('click', () => playFrom(state.index + 1));
    ui.speed.addEventListener('change', async () => {
      await saveSetting({ speed: Number(ui.speed.value) });
      if (['playing', 'loading'].includes(state.status)) playFrom(state.index); // re-read at new speed
    });
    ui.gear.addEventListener('click', () => {
      ui.settings.hidden = !ui.settings.hidden;
      ui.gear.classList.toggle('on', !ui.settings.hidden);
      ui.gear.setAttribute('aria-expanded', String(!ui.settings.hidden));
      if (!ui.settings.hidden) loadVoices();
    });
    shadow.querySelectorAll('.swatch').forEach((b) =>
      b.addEventListener('click', () => saveSetting({ highlight: b.dataset.color })));
    ui.follow.addEventListener('change', () => saveSetting({ followAlong: ui.follow.checked }));
    ui.voice.addEventListener('change', async () => {
      await saveSetting({ voice: ui.voice.value });
      if (['playing', 'loading'].includes(state.status)) playFrom(state.index);
    });

    // Keyboard, while focus is in the player: Space/K pause or resume,
    // ←/→ previous/next sentence, Esc stop and close. Dropdowns keep their keys.
    shadow.addEventListener('keydown', (e) => {
      if (e.altKey || e.ctrlKey || e.metaKey) return;
      const tag = e.composedPath()[0]?.tagName;
      if (tag === 'SELECT' || tag === 'INPUT') return;
      const act = { Escape: 'close', ' ': 'toggle', k: 'toggle', ArrowLeft: 'prev', ArrowRight: 'next' }[e.key];
      if (!act || (act === 'toggle' && tag === 'BUTTON')) return; // Space on a button = click it
      e.preventDefault();
      e.stopPropagation();
      if (act === 'close') { stopReading(); ui.panel.hidden = true; ui.launcher.focus(); }
      else if (act === 'toggle') togglePause();
      else if (isActive()) playFrom(state.index + (act === 'next' ? 1 : -1));
    });

    // Clicking the player must not clear the page selection (so "read
    // selection" still works), but dropdowns and checkboxes need mousedown.
    host.addEventListener('mousedown', (e) => {
      const tag = e.composedPath()[0]?.tagName;
      if (tag !== 'SELECT' && tag !== 'INPUT' && tag !== 'OPTION') e.preventDefault();
    });

    document.documentElement.appendChild(host);
    applySettingsToUi();
  }

  const ensureUi = () => ui || (buildUi(), ui);

  async function loadVoices() {
    const voices = await send('voices');
    if (Array.isArray(voices) && voices.length) fillVoiceSelect(ui.voice, voices, settings.voice);
    else ui.voice.replaceChildren(new Option(`${settings.voice} (server offline)`, settings.voice));
  }

  const LABELS = { idle: 'Ready', loading: 'Loading…', playing: 'Reading', paused: 'Paused', error: 'Problem' };

  function setStatus(status) {
    state.status = status;
    const u = ensureUi();
    const active = status !== 'idle' && status !== 'error';
    if (status !== 'idle') u.panel.hidden = false;
    u.status.textContent = LABELS[status];
    u.status.classList.toggle('error', status === 'error');
    u.count.textContent = active && state.chunks.length
      ? `${state.source} · ${state.index + 1}/${state.chunks.length}` : '';
    u.toggle.textContent = status === 'paused' ? '▶' : '⏸';
    u.toggle.setAttribute('aria-label', status === 'paused' ? 'Resume' : 'Pause');
    u.progress.setAttribute('aria-valuemin', '1');
    u.progress.setAttribute('aria-valuemax', String(Math.max(1, state.chunks.length)));
    u.progress.setAttribute('aria-valuenow', String(state.index + 1));
    u.progress.setAttribute('aria-valuetext', `Sentence ${state.index + 1} of ${state.chunks.length}`);
    u.prev.disabled = !active || state.index <= 0;
    u.next.disabled = !active || state.index >= state.chunks.length - 1;
    if (active && state.chunks.length) u.sentence.textContent = state.chunks[state.index] || '';
    u.fill.style.width = state.chunks.length && status !== 'idle'
      ? `${((state.index + 1) / state.chunks.length) * 100}%` : '0';

    if (status === 'playing') highlightChunk(state.index);
    else if (status !== 'paused' && status !== 'loading') clearHighlight();
    applySettingsToUi();
  }

  function showMessage(text) {
    const u = ensureUi();
    u.panel.hidden = false;
    u.sentence.textContent = text;
  }

  // Reflect saved settings in the player (also called when they change).
  function applySettingsToUi() {
    if (!ui) return;
    ui.speed.value = String(settings.speed);
    ui.follow.checked = settings.followAlong;
    ui.wrap.classList.toggle('left', settings.position === 'left');
    ui.shadow.querySelectorAll('.swatch').forEach((b) => {
      b.classList.toggle('on', b.dataset.color === settings.highlight);
      b.setAttribute('aria-pressed', String(b.dataset.color === settings.highlight));
    });
    // The 🔊 button can be turned off in the popup; while reading it stays
    // (it doubles as pause/resume).
    ui.launcher.hidden = !settings.showButton && ['idle', 'error'].includes(state.status);
  }

  chrome.storage.onChanged.addListener(async (changes, area) => {
    if (area !== 'sync') return;
    await getSettings();
    if (!ui && settings.showButton) ensureUi();
    applySettingsToUi();
    if ('highlight' in changes && state.status === 'playing') highlightChunk(state.index);
    if ('highlight' in changes && settings.highlight === 'off') clearHighlight();
  });

  // Start: build the button only if it's wanted, otherwise stay invisible
  // until the user reads via Alt+R or the menu (saves work on every page).
  getSettings().then(() => { if (settings.showButton) ensureUi(); });
})();
