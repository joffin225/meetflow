import {
  $, $$, act, api, badge, callout, deadlineBadge, ownerBadge, confirmDialog, emptyState, exportUrl, flags, fmtDate, fmtDuration, fmtSize, fmtTs,
  html, icon, isDemo, on, tag, todayISO, toast, DEMO_MESSAGE,
} from '../core.js';
import { bindJobActions, isRunning, showJob, stageList } from '../jobs.js';
import { mountTranscript, speakerNames } from '../transcript.js';

export const MEDIA_ACCEPT = '.wav,.mp3,.m4a,.flac,.aac,.ogg,.opus,.mp4,.mov,.mkv,.webm';
export const LANGUAGES = {
  auto: 'Detect automatically', en: 'English', hi: 'Hindi', ta: 'Tamil', te: 'Telugu', kn: 'Kannada', ml: 'Malayalam',
  mr: 'Marathi', bn: 'Bengali', gu: 'Gujarati', ur: 'Urdu', fr: 'French', de: 'German', es: 'Spanish',
};
const NEXT_STEP = {
  awaiting_transcript_review: ['transcript', 'Check the transcript: name the speakers, fix any errors, then approve it.'],
  transcript_approved: ['transcript', 'Generate the minutes and action items.'],
  transcribed: ['transcript', 'Review the transcript, then generate the minutes.'],
  awaiting_action_approval: ['actions', 'Review and approve the action items. Only approved items go into the roadmap.'],
  minutes_ready: ['actions', 'Minutes are ready. Extract the action items.'],
  completed: ['roadmap', 'All action items are reviewed. Generate or refresh the project roadmap.'],
};
const TABS = [['overview', 'Overview'], ['transcript', 'Transcript'], ['minutes', 'Minutes'], ['actions', 'Action items'], ['export', 'Export']];

export async function render(view, params, ctx) {
  if (params[0] && params[0] !== 'new') return renderMeeting(view, params[0], params[1] || 'overview', ctx);
  return renderList(view, ctx, params[0] === 'new');
}

// ------------------------------------------------------------------ upload form (shared with the audio page)
export function uploadForm({ kind = 'meeting', cfg = {}, projectName = '' }) {
  const meeting = kind === 'meeting';
  return html`<form class="card" id="upload-form">
    <div class="card-head"><div><h2>${meeting ? 'Upload a meeting recording' : 'Transcribe any recording'}</h2>
      <p class="sub">${meeting ? html`Into project <b>${projectName}</b>. Audio or video, up to ${cfg.app?.max_upload_mb ? `${Math.round(cfg.app.max_upload_mb / 1024)} GB` : 'several GB'}.`
        : 'Interviews, podcasts, lectures, calls, focus groups. You get a transcript showing who said what and when. No minutes or tasks are created.'}</p></div></div>
    <label class="dropzone" id="drop">${icon('upload')}<div class="big">Drop a file here or click to choose</div>
      <div class="muted small" id="file-name">WAV, MP3, M4A, FLAC, AAC, OGG, MP4, MOV, MKV, WEBM</div>
      <input type="file" name="file" accept="${MEDIA_ACCEPT}" hidden></label>
    <div class="form-grid" style="margin-top:14px">
      <label class="field">Title<input name="title" placeholder="Defaults to the file name"></label>
      <label class="field">${meeting ? 'Meeting date' : 'Recorded on'}<input type="date" name="date" value="${todayISO()}"></label>
      <label class="field">Spoken language<select name="language">${Object.entries(LANGUAGES).map(([k, v]) => html`<option value="${k}">${v}</option>`)}</select></label>
      <label class="field">Min speakers<input type="number" name="min" min="0" max="30" placeholder="auto"></label>
      <label class="field">Max speakers<input type="number" name="max" min="0" max="30" placeholder="auto"></label>
    </div>
    ${meeting ? html`<label class="check" style="margin-top:12px"><input type="checkbox" name="auto"> Skip my transcript review and run the whole pipeline automatically</label>` : ''}
    <p class="small muted" style="margin-top:10px">${icon('lock')} Only process recordings where everyone agreed to be recorded.
      ${meeting ? 'Meeting date is used to resolve deadlines like “by Friday”.' : 'Tip: if you know the exact number of speakers, set min and max to the same value.'}</p>
    <div class="upload-progress hidden" style="margin-top:12px"><div class="progress"><span style="width:0%"></span></div><p class="small muted" style="margin-top:6px">Uploading…</p></div>
    <div class="row" style="margin-top:14px"><button class="btn primary" type="submit">${icon(meeting ? 'sparkles' : 'mic')} ${meeting ? 'Upload and process' : 'Transcribe'}</button></div>
    ${cfg.app?.allow_path_import ? html`<hr class="divider"><div class="small muted" style="margin-bottom:8px"><b>Very large file?</b> Import it straight from a folder on this computer instead of uploading:</div>
      <div class="row"><input name="path" placeholder="/Users/you/Recordings/meeting.mp4" class="grow" style="flex:1"><button class="btn" type="button" data-act="import-path">Import</button></div>` : ''}
  </form>`;
}

/** Wire the upload form. onDone(result) receives {meeting, job_id}. */
export function bindUpload(root, { kind, projectId, onDone }) {
  const form = $('#upload-form', root);
  const input = $('input[type=file]', form);
  const drop = $('#drop', form);
  const showName = () => { $('#file-name', form).textContent = input.files[0] ? `${input.files[0].name} · ${fmtSize(input.files[0].size)}` : ''; };
  input.addEventListener('change', showName);
  ['dragenter', 'dragover'].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add('drag'); }));
  ['dragleave', 'drop'].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove('drag'); }));
  drop.addEventListener('drop', (e) => { if (e.dataTransfer.files.length) { input.files = e.dataTransfer.files; showName(); } });
  const fields = () => ({
    title: form.title.value.trim() || null, language: form.language.value,
    min_speakers: form.min.value || null, max_speakers: form.max.value || null,
  });
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (isDemo) { toast(DEMO_MESSAGE, 'info'); return; }
    const file = input.files[0];
    if (!file) { toast('Choose a file first', 'error'); return; }
    const btn = $('button[type=submit]', form); btn.disabled = true;
    const bar = $('.upload-progress', form); bar.classList.remove('hidden');
    const path = kind === 'meeting' ? '/meetings/upload' : '/audio/transcribe';
    const extra = kind === 'meeting'
      ? { project_id: projectId, meeting_date: form.date.value, auto_process: 'true', auto_continue: String(form.auto.checked) }
      : { recorded_on: form.date.value };
    try {
      const res = await api.upload(path, file, { ...fields(), ...extra }, (p) => {
        $('.progress span', bar).style.width = `${Math.round(p * 100)}%`;
        $('p', bar).textContent = p < 1 ? `Uploading… ${Math.round(p * 100)}%` : 'Checking the file…';
      });
      toast('Uploaded. Processing has started.');
      onDone(res);
    } catch (err) {
      toast(err.message, 'error'); btn.disabled = false; bar.classList.add('hidden');
    }
  });
  on(form, 'click', '[data-act=import-path]', async () => {
    const path = form.path.value.trim();
    if (!path) return;
    const res = await act(api.post('/meetings/import-path', {
      path, project_id: projectId || 'none', kind, meeting_date: form.date.value || todayISO(),
      title: form.title.value.trim() || null, language: form.language.value,
      min_speakers: Number(form.min.value) || null, max_speakers: Number(form.max.value) || null,
    }), 'Imported. Processing has started.');
    if (res) onDone(res);
  });
}

// ------------------------------------------------------------------ list
async function renderList(view, ctx, focusUpload) {
  view.dataset.title = 'Meetings';
  if (!ctx.project) {
    view.innerHTML = emptyState('folder', 'Create a project first', 'Meetings live inside a project.', html`<a class="btn primary" href="#/projects">${icon('plus')} Create a project</a>`).toString();
    return;
  }
  const [meetings, cfg] = await Promise.all([api.get('/meetings', { project_id: ctx.project.id }), api.get('/system/config').catch(() => ({}))]);
  const showUpload = focusUpload || !meetings.length;
  view.innerHTML = html`
    <div class="page-head"><div><h1>Meetings</h1><p>Every recording in <b>${ctx.project.name}</b>. Open one to review its transcript, minutes and action items.</p></div>
      <button class="btn primary" data-act="show-upload">${icon('upload')} Upload a meeting</button></div>
    <div id="upload-wrap" class="${showUpload ? '' : 'hidden'}" style="margin-bottom:16px">${uploadForm({ kind: 'meeting', cfg, projectName: ctx.project.name })}</div>
    ${meetings.length ? html`<div>${meetings.map((m) => html`<a class="list-item" href="#/meetings/${m.id}">
      <div class="avatar" style="background:var(--accent-soft);color:var(--accent)">${icon(m.media_type === 'video' ? 'file' : 'wave')}</div>
      <div class="grow"><b>${m.title}</b><div class="meta">${fmtDate(m.meeting_date)} · ${fmtDuration(m.duration_s)} · ${m.num_speakers || '?'} speakers · ${m.original_filename || ''}</div></div>
      ${m.warnings?.length ? html`<span title="${m.warnings.join('\n')}" style="color:var(--amber)">${icon('alert')}</span>` : ''}
      ${badge(m.status)}</a>`)}</div>` : ''}`.toString();
  bindUpload(view, { kind: 'meeting', projectId: ctx.project.id, onDone: (r) => ctx.go(`meetings/${r.meeting.id}`) });
  on(view, 'click', '[data-act=show-upload]', () => { $('#upload-wrap', view).classList.remove('hidden'); $('#drop', view).scrollIntoView({ behavior: 'smooth', block: 'center' }); });
  if (focusUpload) setTimeout(() => $('#drop', view)?.focus?.(), 50);
}

// ------------------------------------------------------------------ detail
async function renderMeeting(view, id, tab, ctx) {
  const status = await api.get(`/meetings/${id}/status`);
  const m = status.meeting; const job = status.latest_job;
  if (m.kind === 'audio') { ctx.go(`audio/${id}`); return; }
  if (m.project_id !== ctx.project?.id) ctx.setProject(m.project_id);
  view.dataset.title = m.title;
  const running = isRunning(job);
  const actions = await api.get(`/meetings/${id}/actions`);
  const pending = actions.filter((a) => a.status === 'pending_approval').length;
  const next = NEXT_STEP[m.status];

  view.innerHTML = html`
    <div class="page-head"><div>
      <a href="#/meetings" class="small muted">${icon('back')} All meetings</a>
      <h1 style="margin-top:6px">${m.title}</h1>
      <p>${fmtDate(m.meeting_date)} · ${fmtDuration(m.duration_s)} · ${m.num_speakers || '?'} speakers · language: ${(m.detected_language || m.language || 'auto').toUpperCase()}</p></div>
      ${badge(m.status)}</div>
    <div class="stack" style="margin-bottom:16px">
      <div class="job-slot"></div>
      ${!running && next && m.status !== 'failed' ? callout('next', html`<b>Next:</b> ${next[1]} ${next[0] === 'roadmap' ? html`<a href="#/roadmap">Open the roadmap ${icon('arrow')}</a>` : next[0] !== tab ? html`<a href="#/meetings/${id}/${next[0]}">Go there ${icon('arrow')}</a>` : ''}`) : ''}
      ${(m.warnings || []).map((w) => callout('warn', w))}
    </div>
    <nav class="tabs">${TABS.map(([k, label]) => html`<a href="#/meetings/${id}/${k}" class="${k === tab ? 'active' : ''}">${label}${k === 'actions' && pending ? html`<span class="n">${pending}</span>` : ''}</a>`)}</nav>
    <div id="tab"></div>`.toString();

  showJob(ctx, $('.job-slot', view), job);
  bindJobActions(view, ctx);
  const el = $('#tab', view);
  const tabs = { overview, transcript, minutes, actions: actionsTab, export: exportTab };
  await (tabs[tab] || overview)(el, { m, job, running, actions, ctx, id });
}

async function overview(el, { m, job, running, ctx, id }) {
  const mins = await api.maybe(`/meetings/${id}/minutes`);
  const c = mins?.content || {};
  const metric = (label, value, sub = '') => html`<div class="card stat"><div class="label">${label}</div><div class="value" style="font-size:20px">${value}</div>${sub ? html`<div class="hint">${sub}</div>` : ''}</div>`;
  el.innerHTML = html`<div class="grid cols-4">
      ${metric('Duration', fmtDuration(m.duration_s))}${metric('Format', (m.media_format || '–').toUpperCase(), m.media_type)}
      ${metric('File size', fmtSize(m.size_bytes))}${metric('Speakers', m.num_speakers || '–')}</div>
    <div class="grid split" style="margin-top:14px">
      <div class="card">${mins ? html`<h2>Executive summary</h2><p style="margin-top:10px;color:var(--text-2)">${c.executive_summary}</p>
        ${c.key_outcomes?.length ? html`<h3 style="margin-top:16px">Key outcomes</h3><ul class="clean" style="margin-top:8px">${c.key_outcomes.map((x) => html`<li>${x}</li>`)}</ul>` : ''}`
        : emptyState('file', 'No minutes yet', 'Approve the transcript, then generate minutes and action items.', html`<a class="btn" href="#/meetings/${id}/transcript">Open transcript</a>`)}</div>
      <div class="stack">
        ${job ? html`<div class="card"><h3>Processing steps</h3>${stageList(job)}</div>` : ''}
        <div class="card flat"><h3>Re-process or delete</h3>
          <p class="small muted" style="margin:6px 0 12px">Re-processing (e.g. after changing the speech model) creates a new transcript version. Earlier versions are kept.</p>
          <div class="row"><button class="btn sm" data-act="reprocess" ${running || m.media_deleted ? 'disabled' : ''}>${icon('refresh')} Re-process recording</button>
          <button class="btn sm" data-act="delete-media" ${running || m.media_deleted ? 'disabled' : ''}>Delete recording only</button>
          <button class="btn sm danger" data-act="delete-meeting" ${running ? 'disabled' : ''}>${icon('trash')} Delete meeting</button></div>
          ${m.media_deleted ? html`<p class="small muted" style="margin-top:8px">The original recording was deleted. Transcript and minutes are kept.</p>` : ''}</div>
      </div></div>`.toString();
  on(el, 'click', '[data-act=reprocess]', async () => {
    if (await act(api.post(`/meetings/${id}/process`, { force: true, auto_continue: false }), 'Re-processing started')) ctx.refresh();
  });
  on(el, 'click', '[data-act=delete-media]', async () => {
    if (await confirmDialog({ title: 'Delete the recording?', body: 'The audio/video file is deleted. The transcript, minutes and tasks are kept.', confirm: 'Delete recording', danger: true })
      && await act(api.del(`/meetings/${id}`, { media_only: 'true' }), 'Recording deleted')) ctx.refresh();
  });
  on(el, 'click', '[data-act=delete-meeting]', async () => {
    if (await confirmDialog({ title: `Delete “${m.title}”?`, body: 'This deletes the meeting and everything derived from it: transcript, minutes and action items.', confirm: 'Delete meeting', danger: true })
      && await act(api.del(`/meetings/${id}`), 'Meeting deleted')) ctx.go('meetings');
  });
}

async function transcript(el, { running, ctx, id }) {
  const base = await api.maybe(`/meetings/${id}/transcript`);
  if (!base) { el.innerHTML = emptyState('wave', 'Transcript not ready yet', 'It appears here as soon as speech-to-text finishes.').toString(); return; }
  const approved = base.versions[base.versions.length - 1].kind === 'approved';
  el.innerHTML = html`<div id="tx"></div>
    <div class="card" style="margin-top:14px"><div class="row between">
      <div>${approved ? html`<span class="badge green">Transcript approved</span>` : html`<b>Happy with the transcript?</b> <span class="muted small">Approving locks in this version as the source for minutes and tasks.</span>`}</div>
      <div class="row">${approved ? '' : html`<button class="btn success" data-act="approve-tx" ${running ? 'disabled' : ''}>${icon('verified')} Approve transcript</button>`}
      <button class="btn ${approved ? 'primary' : ''}" data-act="gen-minutes" ${running ? 'disabled' : ''} title="Uses the approved transcript if there is one, otherwise the latest version">${icon('sparkles')} Generate minutes and action items</button></div>
    </div></div>`.toString();
  mountTranscript($('#tx', el), { ctx, meetingId: id, base, confirmSpeakers: true });
  on(el, 'click', '[data-act=approve-tx]', async () => { if (await act(api.post(`/meetings/${id}/transcript/approve`), 'Transcript approved')) ctx.refresh(); });
  on(el, 'click', '[data-act=gen-minutes]', async () => { if (await act(api.post(`/meetings/${id}/generate-minutes`), 'Analysis started')) ctx.refresh(); });
}

// ------------------------------------------------------------------ minutes
let editingMinutes = false;
async function minutes(el, { ctx, id }) {
  const mins = await api.maybe(`/meetings/${id}/minutes`);
  if (!mins) { el.innerHTML = emptyState('file', 'No minutes yet', 'Approve the transcript, then click “Generate minutes and action items”.', html`<a class="btn primary" href="#/meetings/${id}/transcript">Open transcript</a>`).toString(); return; }
  const c = mins.content; const info = c.meeting_info || {};
  const list = (title, items) => (items?.length ? html`<h3 style="margin-top:18px">${title}</h3><ul class="clean" style="margin-top:8px">${items.map((x) => html`<li>${x}</li>`)}</ul>` : '');
  const lines = (a) => (a || []).join('\n');
  el.innerHTML = html`<div class="grid split">
    <div class="card">
      <div class="card-head"><div class="sub">Version ${mins.version} · ${mins.created_by === 'user' ? 'edited by a person' : 'AI-generated'}${mins.approved ? ' · approved' : ''}${info.participants?.length ? ` · ${info.participants.join(', ')}` : ''}</div>
        <div class="row">${mins.approved ? html`<span class="badge green">Approved</span>` : html`<button class="btn sm success" data-act="approve-min">${icon('verified')} Approve minutes</button>`}
        <button class="btn sm" data-act="edit-min">${icon('edit')} ${editingMinutes ? 'Cancel' : 'Edit'}</button></div></div>
      ${editingMinutes ? html`<form id="min-form" class="stack">
        <label class="field">Executive summary<textarea name="es" rows="6">${c.executive_summary}</textarea></label>
        <label class="field">Objectives (one per line)<textarea name="obj">${lines(c.objectives)}</textarea></label>
        <label class="field">Key outcomes (one per line)<textarea name="out">${lines(c.key_outcomes)}</textarea></label>
        <label class="field">Unresolved issues (one per line)<textarea name="unres">${lines(c.unresolved_issues)}</textarea></label>
        <label class="field">Observations (one per line)<textarea name="obs">${lines(c.important_observations)}</textarea></label>
        <div class="row"><button class="btn primary" type="submit">${icon('save')} Save as new version</button></div></form>`
      : html`<h2>Executive summary</h2><p style="margin-top:10px;color:var(--text-2)">${c.executive_summary}</p>
        ${list('Objectives', c.objectives)}
        ${c.discussion_topics?.length ? html`<h3 style="margin-top:18px">Discussion points</h3>${c.discussion_topics.map((t) => html`<div style="margin-top:10px"><b>${t.topic}</b>
          <p class="muted" style="margin-top:2px">${t.summary} ${t.source_segments?.length ? html`<span class="mono small">${t.source_segments.join(', ')}</span>` : ''}</p></div>`)}` : ''}
        ${list('Key outcomes', c.key_outcomes)}${list('Observations', c.important_observations)}`}
    </div>
    <div class="stack">
      <div class="card"><h3>Decisions and proposals</h3><p class="sub muted small" style="margin:4px 0 12px">A proposal is never treated as a decision. Confirm, reclassify or reject each one.</p>
        ${mins.decisions.length ? mins.decisions.map((d) => html`<div class="item-card ${d.status === 'confirmed' ? 'approved' : d.status === 'rejected' ? 'rejected' : 'pending'}">
          <div class="badges">${d.category === 'decision' ? tag('Decision', 'green') : tag('Proposal', 'violet')}${badge(d.status)}</div>
          <div class="item-title" style="margin-top:8px">${d.description}</div>
          <div class="kv"><span>By <b>${d.decided_by || 'unclear'}</b></span>${d.evidence?.segment_ids?.length ? html`<span>at <b>${fmtTs(d.evidence.timestamp_start)}</b></span>` : ''}</div>
          ${d.evidence?.quote ? html`<div class="quote" style="margin-top:8px">“${d.evidence.quote}”</div>` : ''}
          <div style="margin-top:6px">${flags(d.flags)}</div>
          <div class="row" style="margin-top:10px">
            ${d.status !== 'confirmed' ? html`<button class="btn sm success" data-dec="${d.id}" data-body='{"status":"confirmed"}'>${icon('check')} Confirm</button>` : ''}
            <button class="btn sm" data-dec="${d.id}" data-body='{"category":"${d.category === 'decision' ? 'proposal' : 'decision'}"}'>Make ${d.category === 'decision' ? 'proposal' : 'decision'}</button>
            ${d.status !== 'rejected' ? html`<button class="btn sm ghost" data-dec="${d.id}" data-body='{"status":"rejected"}'>Reject</button>` : ''}</div>
        </div>`) : html`<p class="muted">No decisions or proposals were found.</p>`}</div>
      ${c.risks?.length ? html`<div class="card"><h3>Risks and blockers</h3>${c.risks.map((r) => html`<div style="margin-top:10px"><b>${r.issue}</b>
        <div class="small muted">Impact: ${r.impact || '–'} · Mitigation: ${r.mitigation || 'not discussed'}</div></div>`)}</div>` : ''}
      ${c.open_questions?.length || c.unresolved_issues?.length ? html`<div class="card"><h3>Open questions</h3><ul class="clean" style="margin-top:8px">
        ${(c.open_questions || []).map((q) => html`<li>${q.question} <span class="muted small">(owner: ${q.responsible || 'unknown'})</span></li>`)}
        ${(c.unresolved_issues || []).map((q) => html`<li>${q}</li>`)}</ul></div>` : ''}
    </div></div>`.toString();
  on(el, 'click', '[data-act=edit-min]', () => { editingMinutes = !editingMinutes; ctx.refresh(); });
  on(el, 'click', '[data-act=approve-min]', async () => { if (await act(api.post(`/meetings/${id}/minutes/approve`), 'Minutes approved')) ctx.refresh(); });
  on(el, 'click', '[data-dec]', async (e, b) => { if (await act(api.put(`/decisions/${b.dataset.dec}`, JSON.parse(b.dataset.body)), 'Updated')) ctx.refresh(); });
  const form = $('#min-form', el);
  form?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const split = (t) => t.split('\n').map((x) => x.trim()).filter(Boolean);
    const body = { ...c, executive_summary: form.es.value.trim(), objectives: split(form.obj.value), key_outcomes: split(form.out.value),
      unresolved_issues: split(form.unres.value), important_observations: split(form.obs.value) };
    if (await act(api.put(`/meetings/${id}/minutes`, { content: body }), 'Minutes saved as a new version')) { editingMinutes = false; ctx.refresh(); }
  });
}

// ------------------------------------------------------------------ action items
let actionFilter = 'pending';
async function actionsTab(el, { m, running, actions, ctx, id }) {
  const pid = m.project_id;
  const [projectTasks, working, detail] = await Promise.all([
    api.get(`/projects/${pid}/tasks`), api.maybe(`/meetings/${id}/transcript`, { version: 'working' }), api.get(`/projects/${pid}`)]);
  const segMap = Object.fromEntries((working?.segments || []).map((s) => [s.segment_id, s]));
  const names = speakerNames(working?.speakers || []);
  const people = [...new Set([...(detail.participants || []).map((p) => p.name), ...projectTasks.map((t) => t.owner_name)])].filter((p) => p && p !== 'Unassigned').sort();
  const taskById = Object.fromEntries(projectTasks.map((t) => [t.id, t]));
  const clean = actions.filter((a) => a.status === 'pending_approval' && !a.flags.length);
  const shown = actions.filter((a) => actionFilter === 'all' || (actionFilter === 'pending' ? a.status === 'pending_approval' : a.status === 'approved'));
  const pendingList = actions.filter((a) => a.status === 'pending_approval');

  const card = (a) => {
    const rel = a.related_task_id && a.status === 'pending_approval' ? taskById[a.related_task_id] : null;
    const pc = a.proposed_changes || {};
    const others = projectTasks.filter((t) => t.id !== a.id && ['approved', 'pending_approval'].includes(t.status));
    return html`<div class="item-card ${a.status === 'pending_approval' ? 'pending' : a.status}">
      <div class="row between top"><div class="grow">
        <div class="item-title">${a.description}</div>
        <div class="badges" style="margin-top:8px">${badge(a.status)}${ownerBadge(a.owner_status)}${deadlineBadge(a.deadline_status)}${tag(`${a.priority} priority`)}${tag(a.statement_type)}
          ${a.confidence != null ? tag(`confidence ${a.confidence.toFixed(2)}`) : ''}${a.origin === 'manual' ? tag('added manually', 'blue') : ''}</div>
        <div class="kv"><span>Owner <b>${a.owner_name}</b></span><span>Deadline <b>${a.deadline_date ? fmtDate(a.deadline_date) : 'none'}</b>${a.deadline_expression ? ` (said “${a.deadline_expression}”)` : ''}</span>
          <span>Commitment <b>${a.commitment_status}</b></span><span>Raised by <b>${names[a.mentioned_by_speaker_id] || a.mentioned_by_speaker_id || 'unknown'}</b></span><span class="mono">${a.id}</span></div>
        ${a.dependencies?.length ? html`<div class="kv"><span>Must wait for: ${a.dependencies.map((d) => html`<b title="${taskById[d]?.description || ''}">${taskById[d]?.description?.slice(0, 50) || d}</b> `)}</span></div>` : ''}
        <div style="margin-top:8px">${flags(a.flags)}</div>
      </div>
      <div class="row">${a.status !== 'approved' ? html`<button class="btn sm success" data-approve="${a.id}">${icon('check')} Approve</button>` : ''}
        ${!['rejected', 'merged'].includes(a.status) ? html`<button class="btn sm ghost" data-reject="${a.id}">${icon('x')} Reject</button>` : ''}</div></div>
      ${rel ? html`<div style="margin-top:10px">${callout('info', html`<div>Looks like an update to an existing task: <b>${rel.description}</b></div>
        ${pc.deadline_date ? html`<div>Deadline: ${pc.deadline_date.old || 'none'} → <b>${pc.deadline_date.new}</b></div>` : ''}
        ${pc.owner_name ? html`<div>Owner: ${pc.owner_name.old} → <b>${pc.owner_name.new}</b></div>` : ''}
        <button class="btn sm" data-merge="${a.id}" data-target="${rel.id}">${icon('merge')} Update the existing task instead (keeps history)</button>`, 'link')}</div>` : ''}
      <details class="more"><summary>Evidence from the transcript</summary><div>
        ${a.evidence?.quote ? html`<div class="quote">“${a.evidence.quote}”</div>` : ''}
        ${(a.evidence?.segment_ids || []).map((sid) => segMap[sid] ? html`<div class="evidence-line"><span class="mono muted">${fmtTs(segMap[sid].start_time)}</span>
          <b>${names[segMap[sid].speaker_id] || segMap[sid].speaker_id}:</b> ${segMap[sid].text}</div>` : '')}
        ${!a.evidence?.segment_ids?.length ? html`<p class="small muted">No transcript evidence was found for this item.</p>` : ''}</div></details>
      <details class="more" data-history="${a.id}"><summary>Edit, reassign or change the deadline</summary><div>
        <form class="stack" data-edit="${a.id}">
          <label class="field">Description<textarea name="desc" rows="2">${a.description}</textarea></label>
          <div class="form-grid">
            <label class="field">Owner<select name="owner">${['Unassigned', ...people, ...(people.includes(a.owner_name) || a.owner_name === 'Unassigned' ? [] : [a.owner_name])].map((p) => html`<option ${p === a.owner_name ? 'selected' : ''}>${p}</option>`)}</select></label>
            <label class="field">…or a new name<input name="new_owner" placeholder="Type a name"></label>
            <label class="field">Deadline<input type="date" name="deadline" value="${a.deadline_date || ''}"></label>
            <label class="field">Priority<select name="priority">${['high', 'medium', 'low'].map((p) => html`<option ${p === a.priority ? 'selected' : ''}>${p}</option>`)}</select></label>
          </div>
          ${others.length ? html`<fieldset style="border:1px solid var(--border);border-radius:10px;padding:10px"><legend class="small muted">Must finish first</legend>
            ${others.map((t) => html`<label class="check" style="display:flex;margin:4px 0"><input type="checkbox" name="deps" value="${t.id}" ${a.dependencies.includes(t.id) ? 'checked' : ''}>${t.description.slice(0, 90)} <span class="muted small">(${t.owner_name})</span></label>`)}</fieldset>` : ''}
          <label class="field">Reason for the change (kept in history)<input name="reason"></label>
          <div class="row"><button class="btn primary sm" type="submit">${icon('save')} Save changes</button></div>
        </form><div class="history"></div></div></details>
    </div>`;
  };

  el.innerHTML = html`
    <div class="row between" style="margin-bottom:14px">
      <div class="seg">${[['pending', `Pending (${pendingList.length})`], ['approved', 'Approved'], ['all', 'All']].map(([k, l]) => html`<button data-filter="${k}" class="${k === actionFilter ? 'on' : ''}">${l}</button>`)}</div>
      <div class="row">
        <button class="btn sm" data-act="reextract" ${running || !working ? 'disabled' : ''} title="Untouched AI suggestions are replaced. Anything you approved or edited is kept.">${icon('refresh')} Re-extract</button>
        ${clean.length ? html`<button class="btn sm success" data-act="approve-clean">${icon('check')} Approve ${clean.length} without warnings</button>` : ''}
        <button class="btn sm primary" data-act="add">${icon('plus')} Add manually</button></div></div>
    <form class="card hidden" id="add-form" style="margin-bottom:14px"><h3 style="margin-bottom:10px">Add an action item</h3>
      <div class="form-grid"><label class="field" style="grid-column:1/-1">Task<input name="desc" required></label>
        <label class="field">Owner<input name="owner" list="people"></label><label class="field">Deadline<input type="date" name="deadline"></label>
        <label class="field">Priority<select name="priority"><option>medium</option><option>high</option><option>low</option></select></label></div>
      <datalist id="people">${people.map((p) => html`<option value="${p}">`)}</datalist>
      <div class="row" style="margin-top:12px"><button class="btn primary sm" type="submit">Add</button></div></form>
    ${!actions.length ? emptyState('tasks', 'No action items yet', 'Generate minutes and action items from the Transcript tab.')
      : !shown.length ? emptyState('check', 'Nothing left here', actionFilter === 'pending' ? 'Every action item has been reviewed.' : 'No items in this view.') : shown.map(card)}
    ${pendingList.length > 1 ? html`<details class="more card" style="margin-top:14px"><summary>${icon('merge')} Merge duplicate items</summary><div>
      <form class="stack" id="merge-form"><label class="field">Keep this item<select name="keep">${pendingList.map((a) => html`<option value="${a.id}">${a.description.slice(0, 90)}</option>`)}</select></label>
      <fieldset style="border:1px solid var(--border);border-radius:10px;padding:10px"><legend class="small muted">Merge these into it</legend>
      ${pendingList.map((a) => html`<label class="check" style="display:flex;margin:4px 0"><input type="checkbox" name="src" value="${a.id}">${a.description.slice(0, 90)}</label>`)}</fieldset>
      <div class="row"><button class="btn sm" type="submit">Merge</button></div></form></div></details>` : ''}`.toString();

  on(el, 'click', '[data-filter]', (e, b) => { actionFilter = b.dataset.filter; ctx.refresh(); });
  on(el, 'click', '[data-approve]', async (e, b) => { b.disabled = true; if (await act(api.post(`/actions/${b.dataset.approve}/approve`, {}), 'Approved')) ctx.refresh(); else b.disabled = false; });
  on(el, 'click', '[data-reject]', async (e, b) => { if (await act(api.post(`/actions/${b.dataset.reject}/reject`, {}), 'Rejected')) ctx.refresh(); });
  on(el, 'click', '[data-merge]', async (e, b) => {
    if (await act(api.post('/actions/merge', { target_id: b.dataset.target, source_ids: [b.dataset.merge] }), 'Existing task updated')) ctx.refresh();
  });
  on(el, 'click', '[data-act=reextract]', async () => {
    if (await confirmDialog({ title: 'Re-extract action items?', body: 'Untouched AI suggestions are replaced. Anything you approved or edited is kept.', confirm: 'Re-extract' })
      && await act(api.post(`/meetings/${id}/extract-actions`), 'Extraction started')) ctx.refresh();
  });
  on(el, 'click', '[data-act=approve-clean]', async () => {
    for (const a of clean) { if (!(await act(api.post(`/actions/${a.id}/approve`, {})))) break; }
    toast(`Approved ${clean.length} item(s)`); ctx.refresh();
  });
  on(el, 'click', '[data-act=add]', () => { $('#add-form', el).classList.toggle('hidden'); });
  $('#add-form', el).addEventListener('submit', async (e) => {
    e.preventDefault(); const f = e.target;
    if (await act(api.post(`/meetings/${id}/actions`, { description: f.desc.value.trim(), owner_name: f.owner.value.trim() || null,
      deadline_date: f.deadline.value || null, priority: f.priority.value, evidence_segment_ids: [] }), 'Action item added')) ctx.refresh();
  });
  on(el, 'submit', 'form[data-edit]', async (e, f) => {
    e.preventDefault();
    const body = { description: f.desc.value.trim(), owner_name: f.new_owner.value.trim() || f.owner.value, priority: f.priority.value,
      dependencies: $$('input[name=deps]:checked', f).map((x) => x.value), reason: f.reason.value.trim() || null };
    if (f.deadline.value) body.deadline_date = f.deadline.value; else body.clear_deadline = true;
    if (await act(api.put(`/actions/${f.dataset.edit}`, body), 'Saved')) ctx.refresh();
  });
  $('#merge-form', el)?.addEventListener('submit', async (e) => {
    e.preventDefault(); const f = e.target;
    const src = $$('input[name=src]:checked', f).map((x) => x.value).filter((x) => x !== f.keep.value);
    if (!src.length) { toast('Tick at least one other item to merge', 'error'); return; }
    if (await act(api.post('/actions/merge', { target_id: f.keep.value, source_ids: src, apply_changes: false }), 'Merged')) ctx.refresh();
  });
  el.addEventListener('toggle', async (e) => {
    const d = e.target;
    if (!d.open || !d.dataset?.history || d.dataset.loaded) return;
    d.dataset.loaded = '1';
    const hist = await api.get(`/actions/${d.dataset.history}/history`).catch(() => []);
    if (hist.length) {
      $('.history', d).innerHTML = html`<h3 style="margin-top:14px">History</h3><div class="table-wrap" style="margin-top:8px"><table><thead><tr><th>When</th><th>Field</th><th>From</th><th>To</th><th>By</th><th>Reason</th></tr></thead>
        <tbody>${hist.map((h) => html`<tr><td class="small">${new Date(h.changed_at).toLocaleString()}</td><td>${h.field}</td><td class="muted">${h.old_value ?? '–'}</td><td>${h.new_value ?? '–'}</td><td>${h.changed_by}</td><td class="muted">${h.reason || ''}</td></tr>`)}</tbody></table></div>`.toString();
    }
  }, true);
}

// ------------------------------------------------------------------ export
export function exportCard(title, path, artifact, formats) {
  return html`<div class="card"><h3>${title}</h3><div class="row" style="margin-top:12px">${Object.entries(formats).map(([fmt, label]) => {
    const url = exportUrl(path, { artifact, format: fmt });
    return url ? html`<a class="btn sm" href="${url}" download>${icon('download')} ${label}</a>` : html`<button class="btn sm" data-demo-dl>${icon('download')} ${label}</button>`;
  })}</div></div>`;
}
export const TRANSCRIPT_FORMATS = { txt: 'Text', docx: 'Word', pdf: 'PDF', srt: 'SRT subtitles', vtt: 'VTT subtitles', json: 'JSON', csv: 'CSV', md: 'Markdown' };

async function exportTab(el, { id }) {
  el.innerHTML = html`<div class="grid cols-3">
    ${exportCard('Minutes', `/meetings/${id}/export`, 'minutes', { docx: 'Word', pdf: 'PDF', md: 'Markdown' })}
    ${exportCard('Action items', `/meetings/${id}/export`, 'actions', { csv: 'CSV (Excel)', docx: 'Word', pdf: 'PDF', md: 'Markdown' })}
    ${exportCard('Transcript', `/meetings/${id}/export`, 'transcript', TRANSCRIPT_FORMATS)}</div>`.toString();
  on(el, 'click', '[data-demo-dl]', () => toast(DEMO_MESSAGE, 'info'));
}
