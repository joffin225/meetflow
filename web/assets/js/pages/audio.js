// Extra feature: a diarized transcript ("who said what, when") for ANY audio or video. No minutes or tasks.
import { $, act, api, badge, callout, confirmDialog, emptyState, fmtDate, fmtDuration, html, icon, on, toast, DEMO_MESSAGE } from '../core.js';
import { bindJobActions, isRunning, showJob } from '../jobs.js';
import { mountTranscript } from '../transcript.js';
import { bindUpload, exportCard, TRANSCRIPT_FORMATS, uploadForm } from './meetings.js';

export async function render(view, params, ctx) {
  view.dataset.title = 'Diarized transcript';
  const [items, cfg] = await Promise.all([api.get('/audio'), api.get('/system/config').catch(() => ({}))]);
  const id = params[0];
  if (!id) {
    view.innerHTML = html`<div class="page-head"><div><h1>Diarized transcript</h1>
      <p>Turn any recording into a transcript that shows <b>who said what and when</b>, with timestamps you can click to play.</p></div></div>
      ${uploadForm({ kind: 'audio', cfg })}
      ${items.length ? html`<h2 style="margin:22px 0 10px">Your transcriptions</h2>${items.map((m) => html`<a class="list-item" href="#/audio/${m.id}">
        <div class="avatar" style="background:rgba(34,211,238,.12);color:var(--accent-2)">${icon('mic')}</div>
        <div class="grow"><b>${m.title}</b><div class="meta">${fmtDate(m.created_at)} · ${fmtDuration(m.duration_s)} · ${m.num_speakers || '?'} speakers</div></div>
        ${badge(m.status)}</a>`)}` : ''}`.toString();
    bindUpload(view, { kind: 'audio', onDone: (r) => ctx.go(`audio/${r.meeting.id}`) });
    return;
  }

  const status = await api.get(`/meetings/${id}/status`);
  const m = status.meeting; const job = status.latest_job;
  view.dataset.title = m.title;
  view.innerHTML = html`<div class="page-head"><div><a href="#/audio" class="small muted">${icon('back')} All transcriptions</a>
      <h1 style="margin-top:6px">${m.title}</h1><p>${fmtDuration(m.duration_s)} · ${m.original_filename || ''}</p></div>${badge(m.status)}</div>
    <div class="job-slot" style="margin-bottom:14px"></div><div id="body"></div>`.toString();
  showJob(ctx, $('.job-slot', view), job);
  bindJobActions(view, ctx);
  const body = $('#body', view);
  if (isRunning(job) || m.status === 'failed') return;
  const data = await api.maybe(`/meetings/${id}/transcript`);
  if (!data) { body.innerHTML = emptyState('wave', 'No transcript yet', 'It appears here once processing finishes.').toString(); return; }

  body.innerHTML = html`<div class="stack">${(m.warnings || []).map((w) => callout('warn', w))}</div>
    <div class="grid cols-4" style="margin:14px 0">
      ${[['Duration', fmtDuration(m.duration_s)], ['Speakers', data.speakers.length], ['Segments', data.segments.length], ['Language', (m.detected_language || m.language || '–').toUpperCase()]]
        .map(([l, v]) => html`<div class="card stat"><div class="label">${l}</div><div class="value" style="font-size:20px">${v}</div></div>`)}</div>
    <div id="tx"></div>
    <div class="grid cols-2" style="margin-top:14px">${exportCard('Download the transcript', `/meetings/${id}/export`, 'transcript', TRANSCRIPT_FORMATS)}
      <div class="card"><h3>Delete</h3><p class="small muted" style="margin:6px 0 12px">Removes this transcription and its recording from this machine.</p>
      <button class="btn danger sm" data-act="delete">${icon('trash')} Delete transcription</button></div></div>`.toString();
  mountTranscript($('#tx', body), { ctx, meetingId: id, base: data, confirmSpeakers: false });
  on(body, 'click', '[data-demo-dl]', () => toast(DEMO_MESSAGE, 'info'));
  on(body, 'click', '[data-act=delete]', async () => {
    if (await confirmDialog({ title: `Delete “${m.title}”?`, body: 'The transcript and recording are permanently deleted.', confirm: 'Delete', danger: true })
      && await act(api.del(`/meetings/${id}`), 'Deleted')) ctx.go('audio');
  });
}
