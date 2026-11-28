import { $, act, api, callout, html, icon } from '../core.js';

const LABELS = {
  ffmpeg: ['FFmpeg (reads audio and video)', 'Install FFmpeg: brew install ffmpeg (macOS) or apt install ffmpeg (Linux).'],
  asr: ['Speech-to-text', 'Install faster-whisper: pip install faster-whisper.'],
  diarization: ['Speaker detection', 'Accept the model terms on Hugging Face, then run “hf auth login” or set HF_TOKEN in .env.'],
  llm: ['AI model (minutes, tasks, roadmap)', 'Start Ollama (ollama serve) and pull the model: ollama pull <model>.'],
  storage: ['Disk space', 'Free up disk space. Recordings and models need room.'],
};

export async function render(view, params, ctx) {
  view.dataset.title = 'Settings';
  const [health, cfg] = await Promise.all([api.get('/system/health'), api.get('/system/config')]);
  ctx.health = health;
  const checks = health.checks || {};
  const { llm, asr, diarization } = cfg;
  const available = checks.llm?.available_models || [];
  const models = [...new Set([...available, llm.model])].sort();
  const detail = (c) => Object.entries(c).filter(([k, v]) => !['ok', 'available_models'].includes(k) && v !== null && v !== '')
    .map(([k, v]) => `${k}: ${typeof v === 'boolean' ? (v ? 'yes' : 'no') : v}`).join(' · ');

  view.innerHTML = html`
    <div class="page-head"><div><h1>Settings</h1><p>MeetFlow ${health.version || ''}. Model changes apply to the next processing job.</p></div></div>
    <div class="grid split">
      <div class="stack">
        <div class="card"><h2 style="margin-bottom:12px">System check</h2><div class="stack">
          ${Object.entries(LABELS).map(([k, [label, hint]]) => {
            const c = checks[k] || {};
            return callout(c.ok ? 'ok' : 'error', html`<div><b>${label}</b></div><div class="small" style="opacity:.85">${detail(c)}</div>${c.ok ? '' : html`<div class="small">${hint}</div>`}`, c.ok ? 'check' : 'alert');
          })}</div></div>
        <form class="card" id="models"><h2>Models</h2><p class="muted small" style="margin:4px 0 14px">Saved in storage/runtime_config.json.</p>
          <h3 style="margin-bottom:10px">AI model <span class="muted small">(minutes, decisions, action items, roadmap)</span></h3>
          <div class="form-grid">
            <label class="field">Provider<select name="provider">${['ollama', 'openai_compatible'].map((p) => html`<option ${p === llm.provider ? 'selected' : ''}>${p}</option>`)}</select></label>
            <label class="field">Model<input name="model" list="model-list" value="${llm.model}"></label>
            <label class="field">Endpoint URL<input name="base_url" value="${llm.base_url}"></label>
            <label class="field">Context window (tokens)<input type="number" name="num_ctx" min="2048" max="262144" step="1024" value="${llm.num_ctx}"></label>
            <label class="field">Temperature<input type="number" name="temperature" min="0" max="1" step="0.05" value="${llm.temperature}"></label>
          </div>
          <datalist id="model-list">${models.map((m) => html`<option value="${m}">`)}</datalist>
          <p class="small muted" style="margin-top:8px">openai_compatible works with LM Studio, llama.cpp server, vLLM, Groq, OpenAI… For Ollama, run <code>ollama pull &lt;model&gt;</code> first.</p>
          <h3 style="margin:18px 0 10px">Speech-to-text and speaker detection</h3>
          <div class="form-grid">
            <label class="field">Whisper model<select name="asr_model">${cfg.asr_model_choices.map((m) => html`<option ${m === asr.model ? 'selected' : ''}>${m}</option>`)}</select></label>
            <label class="field">Default language (blank = auto)<input name="language" value="${asr.language || ''}" placeholder="auto"></label>
            <label class="check" style="align-self:end;padding-bottom:9px"><input type="checkbox" name="diarization" ${diarization.enabled ? 'checked' : ''}> Speaker detection</label>
          </div>
          <p class="small muted" style="margin-top:8px">large-v3-turbo is the best balance. small/base are much faster but less accurate.</p>
          <div class="row" style="margin-top:16px"><button class="btn primary" type="submit">${icon('save')} Save settings</button></div>
        </form>
      </div>
      <div class="stack">
        <div class="card"><h2 style="margin-bottom:12px">Privacy</h2>
          ${cfg.llm_is_local ? callout('ok', html`Transcripts are processed by a <b>local</b> AI model. Nothing leaves this machine.`, 'lock')
            : cfg.app.allow_external_llm ? callout('warn', html`Transcripts are sent to an <b>external</b> AI API because MI_ALLOW_EXTERNAL_LLM=true.`)
              : callout('error', 'The AI endpoint is external, but sending transcripts out is not allowed (MI_ALLOW_EXTERNAL_LLM is false). Processing is blocked until you switch back to a local model or explicitly allow it.')}
          <p class="small muted" style="margin-top:12px"><b>Recording retention:</b> ${cfg.app.delete_media_after_days ? `original recordings are deleted after ${cfg.app.delete_media_after_days} days (transcripts are kept).` : 'recordings are kept until you delete them.'} Set MI_DELETE_MEDIA_AFTER_DAYS to change this.</p>
          ${cfg.app.delete_media_after_days ? html`<button class="btn sm" data-act="retention" style="margin-top:10px">Apply retention policy now</button>` : ''}
          <p class="small muted" style="margin-top:12px">Data folder: <code>${cfg.app.storage_dir}</code> · Database: ${(cfg.app.database_url || '').startsWith('postgres') ? 'PostgreSQL' : 'SQLite'}</p></div>
        <form class="card" id="hf-form"><h2>Speaker detection</h2>
          <p class="small muted" style="margin:6px 0 10px">${checks.diarization?.hf_token === false || !checks.diarization?.ok
            ? 'Needs a free Hugging Face token, once.' : 'Connected. Paste a new token to replace it.'}</p>
          <ol class="clean small" style="margin-bottom:10px">
            <li><a href="https://huggingface.co/${diarization.model}" target="_blank" rel="noopener">Open the model page</a> and click <b>Agree and access repository</b>.</li>
            <li><a href="https://huggingface.co/settings/tokens" target="_blank" rel="noopener">Create a “Read” token</a> and paste it below.</li></ol>
          <div class="row"><input name="token" placeholder="hf_…" autocomplete="off" style="flex:1;min-width:180px"><button class="btn primary sm" type="submit">Connect</button></div>
        </form>
        ${cfg.desktop ? html`<div class="card flat"><h3>This Mac</h3><p class="small muted" style="margin:6px 0 10px">Recordings, transcripts and the database live in your MeetFlow data folder.</p>
          <div class="row"><button class="btn sm" data-reveal="data">Open data folder</button><button class="btn sm" data-reveal="logs">Show logs</button></div></div>` : ''}
        <div class="card flat"><h3>For developers</h3><p class="small muted" style="margin-top:6px">Interactive API documentation: <a href="/docs" target="_blank" rel="noopener">/docs</a>. Scripts can authenticate with the <code>X-API-Key</code> header when MI_API_KEY is set.</p></div>
      </div>
    </div>`.toString();

  $('#models', view).addEventListener('submit', async (e) => {
    e.preventDefault(); const f = e.target;
    const res = await act(api.put('/system/config', {
      llm: { provider: f.provider.value, model: f.model.value.trim(), base_url: f.base_url.value.trim(), num_ctx: Number(f.num_ctx.value), temperature: Number(f.temperature.value) },
      asr: { model: f.asr_model.value, language: f.language.value.trim() || null },
      diarization: { enabled: f.diarization.checked },
    }), 'Settings saved');
    if (res) ctx.refresh();
  });
  $('#hf-form', view).addEventListener('submit', async (e) => {
    e.preventDefault();
    const r = await act(api.post('/system/hf-token', { token: e.target.token.value.trim() }), 'Speaker detection connected');
    if (r) ctx.refresh();
  });
  view.addEventListener('click', (e) => {
    const b = e.target.closest('[data-reveal]');
    if (b && window.pywebview?.api?.reveal) window.pywebview.api.reveal(b.dataset.reveal);
  });
  view.addEventListener('click', async (e) => {
    if (!e.target.closest('[data-act=retention]')) return;
    const r = await act(api.post('/system/retention/run'));
    if (r) act(Promise.resolve(), `Deleted recordings for ${r.deleted_media_for.length} meeting(s)`);
  });
}
