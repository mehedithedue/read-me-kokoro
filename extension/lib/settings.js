// settings.js — one place for default settings and the highlight colours.
// Loaded by content.js (page) and popup.js, so they always agree.
// Values are stored in chrome.storage.sync (follows your Chrome profile).

(function (root) {
  'use strict';

  const HIGHLIGHT_COLORS = [
    { id: 'yellow', label: 'Yellow', value: '#fde047' },
    { id: 'green',  label: 'Green',  value: '#86efac' },
    { id: 'blue',   label: 'Blue',   value: '#93c5fd' },
    { id: 'pink',   label: 'Pink',   value: '#f9a8d4' },
    { id: 'purple', label: 'Purple', value: '#c4b5fd' },
    { id: 'orange', label: 'Orange', value: '#fdba74' },
    { id: 'off',    label: 'No highlight', value: null },
  ];

  const DEFAULTS = {
    serverUrl: 'http://127.0.0.1:8880',
    voice: 'af_heart',
    speed: 1,
    showButton: true,      // floating 🔊 button on every page
    position: 'right',     // which corner: 'right' or 'left'
    highlight: 'yellow',   // id from HIGHLIGHT_COLORS
    followAlong: true,     // scroll so the sentence being read stays visible
    engine: 'auto',        // 'auto' (server if running, else browser) | 'server' | 'browser'
    forceWasm: false,      // browser engine: skip WebGPU, always use the CPU
    browserIdleMinutes: 5, // browser engine: unload the model after this idle time
  };

  const SPEEDS = [0.75, 1, 1.25, 1.5, 1.75, 2];

  // Kokoro voice ids: first letter = language, second = gender ("af_heart").
  const LANGUAGES = {
    a: 'American English', b: 'British English', e: 'Spanish', f: 'French',
    h: 'Hindi', i: 'Italian', j: 'Japanese', p: 'Portuguese (BR)', z: 'Mandarin Chinese',
  };

  function voiceLabel(voice) {
    const id = typeof voice === 'string' ? voice : voice.id;
    const gender = id[1] === 'f' ? '♀' : id[1] === 'm' ? '♂' : '';
    const grade = voice.overall_grade ? ` · ${voice.overall_grade}` : '';
    return `${id.slice(3).replace(/_/g, ' ')} ${gender}${grade}`;
  }

  // Fill a <select> with voices grouped by language.
  function fillVoiceSelect(select, voices, selected, doc = document) {
    const groups = new Map();
    for (const v of voices) {
      const id = typeof v === 'string' ? v : v.id;
      const language = LANGUAGES[id[0]] || 'Other';
      if (!groups.has(language)) groups.set(language, []);
      groups.get(language).push(new Option(voiceLabel(v), id, false, id === selected));
    }
    select.replaceChildren();
    for (const [language, options] of groups) {
      const group = doc.createElement('optgroup');
      group.label = language;
      group.append(...options);
      select.append(group);
    }
    select.value = selected;
  }

  const colorValue = (id) => (HIGHLIGHT_COLORS.find((c) => c.id === id) || {}).value || null;

  root.KokoroSettings = { DEFAULTS, HIGHLIGHT_COLORS, SPEEDS, LANGUAGES, fillVoiceSelect, colorValue };
})(globalThis);
