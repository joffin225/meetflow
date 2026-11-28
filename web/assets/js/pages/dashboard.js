import { api, badge, callout, emptyState, fmtDate, fmtDuration, html, icon } from '../core.js';

export async function render(view, params, ctx) {
  view.dataset.title = 'Dashboard';
  const [health, meetings] = await Promise.all([api.get('/system/health').catch(() => null), api.get('/meetings')]);
  const s = ctx.stats;
  const recent = meetings.filter((m) => m.kind === 'meeting').slice(0, 7);
  const projectName = Object.fromEntries(ctx.projects.map((p) => [p.id, p.name]));
  const stat = (label, value, ic, hint = '', grad = false) => html`<div class="card stat"><div class="label">${icon(ic)}${label}</div>
    <div class="value ${grad ? 'grad' : ''}">${value ?? 0}</div>${hint ? html`<div class="hint">${hint}</div>` : ''}</div>`;
  const problems = health?.checks ? Object.entries(health.checks).filter(([, c]) => !c.ok).map(([k]) => k) : [];

  view.innerHTML = html`
    <div class="page-head"><div><h1>Turn conversations into execution</h1>
      <p>Upload a recording, review the transcript, approve the action items, and MeetFlow builds the plan, all on your own machine.</p></div>
      <div class="row"><a class="btn" href="#/audio">${icon('mic')} Transcribe any audio</a>
      <a class="btn primary" href="#/meetings/new">${icon('upload')} Upload a meeting</a></div></div>
    ${problems.length ? html`<div style="margin-bottom:14px">${callout('warn', html`Some components need attention: <b>${problems.join(', ')}</b>. <a href="#/settings">Open Settings</a> for the fix.`)}</div>` : ''}
    <div class="grid cols-5">
      ${stat('Projects', s.projects, 'folder')}
      ${stat('Meetings', s.meetings, 'users')}
      ${stat('Awaiting approval', s.pending_approval, 'alert', 'action items to review', true)}
      ${stat('Open tasks', s.open_tasks, 'tasks')}
      ${stat('Overdue', s.overdue_tasks, 'clock')}
    </div>
    <div class="grid split" style="margin-top:14px">
      <div class="card"><div class="card-head"><h2>Recent meetings</h2><a href="#/meetings" class="small">View all ${icon('arrow')}</a></div>
        ${recent.length ? recent.map((m) => html`<a class="list-item" href="#/meetings/${m.id}">
          <div class="avatar" style="background:var(--accent-soft);color:var(--accent)">${icon('users')}</div>
          <div class="grow"><div><b>${m.title}</b></div><div class="meta">${projectName[m.project_id] || ''} · ${fmtDate(m.meeting_date)} · ${fmtDuration(m.duration_s)}</div></div>
          ${badge(m.status)}</a>`)
        : ctx.projects.length ? emptyState('upload', 'No meetings yet', 'Upload your first recording to get a transcript, minutes and action items.',
          html`<a class="btn primary" href="#/meetings/new">${icon('upload')} Upload a meeting</a>`)
          : emptyState('folder', 'Start with a project', 'A project groups recurring meetings so commitments are tracked from one meeting to the next.',
            html`<a class="btn primary" href="#/projects">${icon('plus')} Create a project</a>`)}
      </div>
      <div class="stack">
        <div class="card"><h2 style="margin-bottom:14px">How it works</h2><ol class="steps">
          <li><span><b>Upload</b> an audio or video recording.</span></li>
          <li><span><b>Review the transcript</b>: name the speakers, fix any errors, approve it.</span></li>
          <li><span><b>Get minutes</b>: summary, decisions, risks and action items, each linked to the exact words spoken.</span></li>
          <li><span><b>Approve action items</b>. Nothing becomes a task until you say so.</span></li>
          <li><span><b>Generate the roadmap</b>: workstreams, dependencies, milestones and a timeline.</span></li>
        </ol></div>
        ${health?.checks ? html`<div class="card flat"><div class="row">${icon('lock')}<b>Privacy</b></div>
          <p class="muted small" style="margin-top:6px">AI model <span class="mono">${health.checks.llm?.model}</span> runs
          ${health.checks.llm?.local ? 'locally. Recordings and transcripts never leave this machine.' : 'on an external API you configured.'}
          Speech model: <span class="mono">${health.checks.asr?.model}</span>.</p></div>` : ''}
      </div>
    </div>`.toString();
}
