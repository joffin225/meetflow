// First-launch assistant. Talks to desktop/main.py through window.pywebview.api.
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const ICON = { done: '✓', running: '…', error: '!', action: '!', skipped: '–', pending: '' };
const HF_MODEL = 'https://huggingface.co/pyannote/speaker-diarization-community-1';
const HF_TOKENS = 'https://huggingface.co/settings/tokens';
let api = null;
let autoOpened = false;
let hfDraft = '';
let hfError = '';

function bar(st) {
  if (st.status !== 'running') return '';
  const indet = st.progress == null;
  return `<div class="progress ${indet ? 'indet' : ''}"><span style="width:${indet ? 35 : Math.round(st.progress * 100)}%"></span></div>`;
}

function stepHtml(key, n, title, why, st, extra = '') {
  return `<div class="step ${st.status}" data-step="${key}">
    <div class="ic">${ICON[st.status] || n}</div>
    <div><h3>${title}</h3><div class="why">${why}</div>
      ${st.message ? `<div class="msg">${esc(st.message)}</div>` : ''}${bar(st)}${extra}</div></div>`;
}

function render(s) {
  const { steps } = s;
  const e = steps.engine; const o = steps.ollama; const w = steps.whisper; const k = steps.speakers;
  const retry = (key) => `<div class="row"><button class="btn sm" data-retry="${key}">Retry</button></div>`;
  const ollamaExtra = o.status === 'action'
    ? `<div class="row"><button class="btn sm primary" data-act="install-ollama">Install Ollama for me</button>
       <button class="btn sm" data-url="https://ollama.com/download">I'll install it myself</button>
       <button class="btn sm ghost" data-skip="ollama">Skip (transcripts only)</button></div>
       <div class="why" style="margin-top:6px">Ollama is free software that runs the AI model on your Mac. “Install for me” downloads the official app into your Applications folder.</div>`
    : o.status === 'error' ? `${retry('ollama')}` : '';
  const speakersExtra = ['pending', 'error'].includes(k.status) ? `
    <ol class="hf">
      <li><a class="link" data-url="${HF_MODEL}">Open the model page</a>, sign in (free account), and click <b>Agree and access repository</b>.</li>
      <li><a class="link" data-url="${HF_TOKENS}">Create a token</a>: choose “Read”, then copy it.</li>
      <li>Paste it here:</li></ol>
    <div class="row"><input id="hf" placeholder="hf_…" value="${esc(hfDraft)}" style="max-width:320px">
      <button class="btn sm primary" data-act="save-hf" ${e.status === 'done' ? '' : 'disabled title="Available once the AI engine is installed"'}>Save</button>
      <button class="btn sm ghost" data-skip="speakers">Later</button></div>
    ${hfError ? `<div class="msg" style="color:var(--amber)">${esc(hfError)}</div>` : ''}` : '';
  document.getElementById('steps').innerHTML = [
    stepHtml('engine', 1, 'AI engine', 'Speech recognition, speaker detection and the MeetFlow server (about 2 GB).', e, e.status === 'error' ? retry('engine') : ''),
    stepHtml('ollama', 2, `Language model <span class="badge plain">${esc(s.llm_model)}</span>`, 'Writes the minutes, action items and roadmap. Runs locally through Ollama (about 3.5 GB).', o, ollamaExtra),
    stepHtml('whisper', 3, `Speech model <span class="badge plain">${esc(s.asr_model)}</span>`, 'Turns speech into text (about 1.5 GB).', w, w.status === 'error' ? retry('whisper') : ''),
    stepHtml('speakers', 4, 'Speaker detection <span class="badge plain">optional</span>', 'Tells voices apart (“who said what”). The model is free but asks you to accept its conditions once.', k, speakersExtra),
  ].join('');
  document.getElementById('log').textContent = s.log.join('\n');
  const open = document.getElementById('open');
  open.disabled = !s.ready;
  document.getElementById('hint').textContent = s.ready
    ? 'All set. Your recordings and data stay in ' + s.home
    : 'You can keep using your Mac. If you quit, setup continues where it left off.';
  if (s.ready && s.auto_open && !autoOpened) { autoOpened = true; openApp(); }
}

async function openApp() {
  const btn = document.getElementById('open');
  btn.disabled = true; btn.textContent = 'Starting MeetFlow…';
  const r = await api.open_app();
  if (!r.ok) { btn.disabled = false; btn.textContent = 'Open MeetFlow'; }
}

let last = '';
async function tick() {
  try {
    const s = await api.status();
    const sig = JSON.stringify(s) + hfError;
    if (sig === last) return;
    last = sig;
    const focused = document.activeElement?.id;
    const caret = focused ? document.activeElement.selectionStart : null;
    render(s);
    if (focused) { const el = document.getElementById(focused); if (el) { el.focus(); if (caret != null) el.setSelectionRange(caret, caret); } }
  } catch (e) { console.error(e); }
}

document.addEventListener('input', (e) => { if (e.target.id === 'hf') hfDraft = e.target.value; });
document.addEventListener('click', async (e) => {
  const t = e.target.closest('[data-retry],[data-skip],[data-url],[data-act],#open');
  if (!t || !api) return;
  if (t.id === 'open') return openApp();
  if (t.dataset.retry) await api.retry(t.dataset.retry);
  if (t.dataset.skip) await api.skip(t.dataset.skip);
  if (t.dataset.url) await api.open_url(t.dataset.url);
  if (t.dataset.act === 'install-ollama') await api.install_ollama();
  if (t.dataset.act === 'save-hf') {
    t.disabled = true; t.textContent = 'Checking…';
    const r = await api.save_hf_token(hfDraft);
    hfError = r.ok ? '' : r.message;
    if (r.ok) hfDraft = '';
  }
  tick();
});

window.addEventListener('pywebviewready', () => {
  api = window.pywebview.api;
  tick();
  setInterval(tick, 1000);
});
