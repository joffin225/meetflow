// Processing-job widgets: live progress, step list, failure + retry.
import { $, act, api, callout, html, icon, on, STAGES } from './core.js';

export const isRunning = (job) => !!job && ['queued', 'running'].includes(job.status);

export function stageList(job) {
  const order = job.params?.stage_list || Object.keys(job.stages || {});
  return html`<div class="stage-list">${order.map((s) => {
    const d = (job.stages || {})[s] || {};
    const st = d.status || 'pending';
    const t = d.skipped ? 'reused' : d.duration_s ? `${d.duration_s.toFixed(1)}s` : '';
    return html`<div class="stage ${st}" title="${d.error || ''}"><span class="dot"></span>${STAGES[s] || s}<span class="t">${t}</span></div>`;
  })}</div>`;
}

export function jobCard(job) {
  const pct = Math.round(Math.min(job.progress || 0, 1) * 100);
  const stage = STAGES[job.current_stage] || 'Waiting for the worker';
  return html`<div class="card" aria-live="polite">
    <div class="card-head"><div class="row"><span class="spinner"></span><h3>${stage}</h3></div><span class="muted mono">${pct}%</span></div>
    <div class="progress"><span style="width:${pct}%"></span></div>
    <p class="muted small" style="margin-top:8px">${job.message || 'Working… you can leave this page; processing continues in the background.'}</p>
    ${stageList(job)}
  </div>`;
}

/** Poll a running job every 2 s and refresh the page when it finishes. */
export function trackJob(ctx, jobId, el) {
  ctx.every(async () => {
    let job;
    try { job = await api.get(`/jobs/${jobId}`); } catch { return; }
    if (isRunning(job)) el.innerHTML = jobCard(job).toString();
    else ctx.refresh();
  }, 2000);
}

export function failedJob(job) {
  if (!job || job.status !== 'failed') return '';
  return html`<div class="stack">${callout('error', html`
    <div><b>Processing stopped at “${STAGES[job.current_stage] || job.current_stage}”.</b> ${job.error || ''}</div>
    <div class="row"><button class="btn primary sm" data-act="retry-job" data-id="${job.id}">${icon('refresh')} Retry from the failed step</button>
    <span class="small muted">Finished steps (e.g. transcription) are reused, so nothing is redone unnecessarily.</span></div>`)}
    <details class="more"><summary>Step details</summary><div>${stageList(job)}</div></details></div>`;
}

export function bindJobActions(root, ctx) {
  on(root, 'click', '[data-act=retry-job]', async (e, b) => {
    b.disabled = true;
    if (await act(api.post(`/jobs/${b.dataset.id}/retry`), 'Retry started')) ctx.refresh();
    else b.disabled = false;
  });
}

/** Render the right job widget into `el` (progress, failure or nothing). Returns true while running. */
export function showJob(ctx, el, job) {
  if (isRunning(job)) {
    el.innerHTML = jobCard(job).toString();
    trackJob(ctx, job.id, el);
    return true;
  }
  el.innerHTML = failedJob(job).toString();
  return false;
}

export const jobSlot = () => html`<div class="job-slot"></div>`;
export const findJobSlot = (root) => $('.job-slot', root);
