import { $, $$, act, api, emptyState, fmtDate, html, icon, on, parseDate, tag, toast, DEMO_MESSAGE } from '../core.js';
import { exportCard } from './meetings.js';

const COLUMNS = [['todo', 'To do'], ['in_progress', 'In progress'], ['blocked', 'Blocked'], ['done', 'Done']];
const TABS = [['board', 'Board'], ['table', 'Table'], ['owners', 'By owner'], ['changes', 'Changes across meetings']];
let ownerFilter = '';

export async function render(view, params, ctx) {
  view.dataset.title = 'Tasks';
  if (!ctx.project) { view.innerHTML = emptyState('folder', 'Create a project first', 'Tasks come from approved action items in a project.', html`<a class="btn primary" href="#/projects">Create a project</a>`).toString(); return; }
  const tab = params[0] || 'board';
  const pid = ctx.project.id;
  const [progress, tasks] = await Promise.all([api.get(`/projects/${pid}/progress`), api.get(`/projects/${pid}/tasks`, { status: 'approved' })]);
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const overdue = (t) => t.deadline_date && parseDate(t.deadline_date) < today && t.execution_status !== 'done';
  const stat = (label, value, color = '') => html`<div class="card stat"><div class="label">${label}</div><div class="value" style="${color ? `color:${color}` : ''}">${value}</div></div>`;

  const taskCard = (t) => html`<div class="task" draggable="true" data-task="${t.id}">
    <div class="d">${t.description}</div>
    <div class="m"><span>${icon('user')} ${t.owner_name}</span><span class="${overdue(t) ? 'over' : ''}">${icon('calendar')} ${t.deadline_date ? fmtDate(t.deadline_date, { day: 'numeric', month: 'short' }) : 'no date'}</span>${tag(t.priority, t.priority === 'high' ? 'red' : '')}</div>
    <select data-move="${t.id}" aria-label="Move task">${COLUMNS.map(([s, l]) => html`<option value="${s}" ${s === t.execution_status ? 'selected' : ''}>${l}</option>`)}</select></div>`;

  let body;
  if (!tasks.length && tab !== 'changes') body = emptyState('tasks', 'No approved tasks yet', 'Approve action items in a meeting and they appear here.', html`<a class="btn primary" href="#/meetings">Open meetings</a>`);
  else if (tab === 'board') {
    body = html`<div class="board">${COLUMNS.map(([s, label]) => {
      const items = tasks.filter((t) => t.execution_status === s);
      return html`<div class="col" data-col="${s}"><div class="col-head"><span>${label}</span><span class="n">${items.length}</span></div>${items.map(taskCard)}</div>`;
    })}</div><p class="small muted" style="margin-top:10px">Drag cards between columns, or use the menu on each card.</p>`;
  } else if (tab === 'table') {
    const owners = [...new Set(tasks.map((t) => t.owner_name))].sort();
    const rows = tasks.filter((t) => !ownerFilter || t.owner_name === ownerFilter);
    body = html`<div class="row" style="margin-bottom:12px"><select id="owner-filter" style="width:auto"><option value="">All owners</option>${owners.map((o) => html`<option ${o === ownerFilter ? 'selected' : ''}>${o}</option>`)}</select></div>
      <div class="table-wrap"><table><thead><tr><th>Task</th><th>Owner</th><th>Deadline</th><th>Priority</th><th>Status</th><th>Meeting</th></tr></thead><tbody>
      ${rows.map((t) => html`<tr><td>${t.description}<div class="mono small muted">${t.id}</div></td><td>${t.owner_name}</td>
        <td style="${overdue(t) ? 'color:var(--red)' : ''}">${t.deadline_date ? fmtDate(t.deadline_date) : '–'}</td><td>${t.priority}</td>
        <td><select data-move="${t.id}" style="width:auto">${COLUMNS.map(([s, l]) => html`<option value="${s}" ${s === t.execution_status ? 'selected' : ''}>${l}</option>`)}</select></td>
        <td><a href="#/meetings/${t.meeting_id}" class="small">Open</a></td></tr>`)}</tbody></table></div>
      <div style="margin-top:14px">${exportCard('Export all tasks', `/projects/${pid}/export`, 'tasks', { csv: 'CSV (Excel)', docx: 'Word', pdf: 'PDF', md: 'Markdown' })}</div>`;
  } else if (tab === 'owners') {
    const rows = Object.entries(progress.by_owner || {});
    body = html`<div class="grid cols-3">${rows.map(([o, v]) => {
      const total = v.open + v.done; const pct = total ? Math.round((100 * v.done) / total) : 0;
      return html`<div class="card"><div class="row"><div class="avatar" style="background:var(--accent-soft);color:var(--accent)">${icon('user')}</div><div class="grow"><b>${o}</b>
        <div class="small muted">${v.open} open · ${v.done} done${v.overdue ? html` · <span style="color:var(--red)">${v.overdue} overdue</span>` : ''}</div></div></div>
        <div class="progress" style="margin-top:12px"><span style="width:${pct}%"></span></div></div>`;
    })}</div>`;
  } else {
    const ch = progress.recent_changes || [];
    body = ch.length ? html`<div class="table-wrap"><table><thead><tr><th>When</th><th>Task</th><th>Field</th><th>From</th><th>To</th><th>By</th><th>Reason</th></tr></thead><tbody>
      ${ch.map((x) => html`<tr><td class="small">${new Date(x.changed_at).toLocaleString()}</td><td class="mono small">${x.task_id}</td><td>${x.field}</td><td class="muted">${x.old ?? '–'}</td><td>${x.new ?? '–'}</td><td>${x.changed_by}</td><td class="muted">${x.reason || ''}</td></tr>`)}</tbody></table></div>`
      : emptyState('clock', 'No changes yet', 'Deadline changes, reassignments and status updates, including those carried over from later meetings, are listed here.');
  }

  view.innerHTML = html`
    <div class="page-head"><div><h1>Tasks</h1><p>Approved action items from every meeting in <b>${ctx.project.name}</b>. Move them across the board as work progresses.</p></div></div>
    <div class="grid cols-5">${stat('Approved tasks', progress.approved_tasks)}${stat('Completed', `${progress.completion_pct}%`)}
      ${stat('Overdue', progress.overdue.length, progress.overdue.length ? 'var(--red)' : '')}${stat('Due in 7 days', progress.upcoming_7_days.length)}
      ${stat('Awaiting approval', progress.pending_approval, progress.pending_approval ? 'var(--amber)' : '')}</div>
    ${progress.approved_tasks ? html`<div class="progress" style="margin:14px 0 4px"><span style="width:${progress.completion_pct}%"></span></div>` : ''}
    <nav class="tabs" style="margin-top:16px">${TABS.map(([k, l]) => html`<a href="#/tasks/${k}" class="${k === tab ? 'active' : ''}">${l}</a>`)}</nav>
    ${body}`.toString();

  const move = async (id, status) => {
    await act(api.put(`/tasks/${id}/status`, { execution_status: status }), 'Task moved');
    ctx.refresh();
  };
  on(view, 'change', '[data-move]', (e, s) => move(s.dataset.move, s.value));
  on(view, 'change', '#owner-filter', (e, s) => { ownerFilter = s.value; ctx.refresh(); });
  on(view, 'click', '[data-demo-dl]', () => toast(DEMO_MESSAGE, 'info'));
  // drag and drop
  on(view, 'dragstart', '[data-task]', (e, c) => { e.dataTransfer.setData('text/plain', c.dataset.task); c.classList.add('dragging'); });
  on(view, 'dragend', '[data-task]', (e, c) => c.classList.remove('dragging'));
  $$('[data-col]', view).forEach((col) => {
    col.addEventListener('dragover', (e) => { e.preventDefault(); col.classList.add('over'); });
    col.addEventListener('dragleave', () => col.classList.remove('over'));
    col.addEventListener('drop', (e) => {
      e.preventDefault(); col.classList.remove('over');
      const id = e.dataTransfer.getData('text/plain');
      const card = $(`[data-task="${CSS.escape(id)}"]`, view);
      if (card && card.closest('[data-col]') !== col) move(id, col.dataset.col);
    });
  });
}
