import { $, act, api, badge, confirmDialog, emptyState, fmtDate, html, icon, on } from '../core.js';

export async function render(view, params, ctx) {
  view.dataset.title = 'Projects';
  const details = await Promise.all(ctx.projects.map((p) => api.get(`/projects/${p.id}`)));
  const meetings = await api.get('/meetings');

  view.innerHTML = html`
    <div class="page-head"><div><h1>Projects</h1><p>A project groups recurring meetings, so a commitment made in one meeting is tracked, updated and closed in the next.</p></div>
      <button class="btn primary" data-act="toggle-new">${icon('plus')} New project</button></div>
    <form class="card ${ctx.projects.length ? 'hidden' : ''}" id="new-project" style="margin-bottom:14px">
      <h3 style="margin-bottom:12px">Create a project</h3>
      <div class="form-grid"><label class="field">Project name<input name="name" required maxlength="255" placeholder="e.g. Maternal health survey 2027"></label>
      <label class="field">Description (optional)<input name="description" placeholder="What is this project about?"></label></div>
      <div class="row" style="margin-top:12px"><button class="btn primary" type="submit">Create project</button></div>
    </form>
    ${ctx.projects.length ? html`<div class="grid cols-2">${details.map((d) => {
      const tc = d.task_counts || {};
      const ms = meetings.filter((m) => m.project_id === d.id);
      return html`<div class="card hover">
        <div class="card-head"><div class="row"><div class="avatar" style="background:var(--accent-soft);color:var(--accent)">${icon('folder')}</div>
          <div><h2>${d.name}</h2><div class="sub">${d.description || `Created ${fmtDate(d.created_at)}`}</div></div></div></div>
        <div class="grid cols-3">
          <div><div class="muted small">Meetings</div><div style="font-size:20px;font-weight:650">${d.meeting_count}</div></div>
          <div><div class="muted small">Approved tasks</div><div style="font-size:20px;font-weight:650">${tc.approved || 0}</div></div>
          <div><div class="muted small">Pending review</div><div style="font-size:20px;font-weight:650;color:${tc.pending_approval ? 'var(--amber)' : 'inherit'}">${tc.pending_approval || 0}</div></div>
        </div>
        <div class="row" style="margin-top:14px">
          <button class="btn primary sm" data-open="meetings" data-id="${d.id}">${icon('users')} Meetings</button>
          <button class="btn sm" data-open="tasks" data-id="${d.id}">${icon('tasks')} Tasks</button>
          <button class="btn sm" data-open="roadmap" data-id="${d.id}">${icon('roadmap')} Roadmap</button>
        </div>
        <details class="more"><summary>Participants and meetings</summary><div>
          <p class="small muted">Participants are added automatically when you name speakers, or add them here.</p>
          <div class="badges" style="margin:8px 0">${(d.participants || []).map((x) => html`<span class="badge plain">${x.name}${x.role ? ` · ${x.role}` : ''}</span>`)}</div>
          <form class="row" data-participant="${d.id}"><input name="name" placeholder="Name" required style="max-width:180px"><input name="role" placeholder="Role (optional)" style="max-width:180px"><button class="btn sm" type="submit">Add</button></form>
          <div style="margin-top:12px">${ms.map((m) => html`<a class="list-item" href="#/meetings/${m.id}"><div class="grow"><b>${m.title}</b><div class="meta">${fmtDate(m.meeting_date)}</div></div>${badge(m.status)}</a>`)}</div>
          <hr class="divider"><button class="btn danger sm" data-delete="${d.id}" data-name="${d.name}">${icon('trash')} Delete project</button>
        </div></details>
      </div>`;
    })}</div>` : emptyState('folder', 'No projects yet', 'Create one above to start uploading meetings.')}`.toString();

  on(view, 'click', '[data-act=toggle-new]', () => { const f = $('#new-project', view); f.classList.toggle('hidden'); $('input', f).focus(); });
  $('#new-project', view).addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target;
    const p = await act(api.post('/projects', { name: f.name.value.trim(), description: f.description.value.trim() || null }), 'Project created');
    if (p) { ctx.setProject(p.id); ctx.go('meetings/new'); }
  });
  on(view, 'click', '[data-open]', (e, b) => { ctx.setProject(b.dataset.id); ctx.go(b.dataset.open); });
  on(view, 'submit', 'form[data-participant]', async (e, f) => {
    e.preventDefault();
    if (await act(api.post(`/projects/${f.dataset.participant}/participants`, { name: f.name.value.trim(), role: f.role.value.trim() || null }), 'Participant added')) ctx.refresh();
  });
  on(view, 'click', '[data-delete]', async (e, b) => {
    const ok = await confirmDialog({ title: `Delete “${b.dataset.name}”?`, body: 'This permanently deletes the project, its recordings, transcripts, minutes, tasks and roadmaps.', confirm: 'Delete project', danger: true });
    if (ok && await act(api.del(`/projects/${b.dataset.delete}`), 'Project deleted')) ctx.refresh();
  });
}
