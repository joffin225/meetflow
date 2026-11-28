import {
  $, $$, act, api, badge, callout, emptyState, esc, fmtDate, html, icon, on, parseDate, raw, SPEAKER_COLORS, tag, toast, DEMO_MESSAGE,
} from '../core.js';
import { bindJobActions, showJob } from '../jobs.js';
import { exportCard } from './meetings.js';

const TABS = [['plan', 'Workstreams'], ['timeline', 'Timeline'], ['graph', 'Dependency graph'], ['ai', 'AI suggestions'], ['edit', 'Edit'], ['export', 'Export']];
const short = (s, n) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

export async function render(view, params, ctx) {
  view.dataset.title = 'Roadmap';
  if (!ctx.project) { view.innerHTML = emptyState('folder', 'Create a project first', 'A roadmap is built from the approved tasks of a project.', html`<a class="btn primary" href="#/projects">Create a project</a>`).toString(); return; }
  const pid = ctx.project.id;
  const tab = params[0] || 'plan';
  const [jobs, approved, rm] = await Promise.all([api.get('/jobs', { project_id: pid, limit: 10 }), api.get(`/projects/${pid}/tasks`, { status: 'approved' }), api.maybe(`/projects/${pid}/roadmap`)]);
  const rjob = jobs.find((j) => j.job_type === 'roadmap');

  view.innerHTML = html`
    <div class="page-head"><div><h1>Execution roadmap</h1><p>Built only from <b>approved</b> tasks of <b>${ctx.project.name}</b> (${approved.length} so far). Meeting commitments, AI-inferred dependencies and AI suggestions are always kept apart.</p></div>
      <div class="row">${rm && rm.validation_status !== 'approved' ? html`<button class="btn success" data-act="approve">${icon('verified')} Approve roadmap</button>` : ''}
      <button class="btn primary" data-act="generate" ${approved.length ? '' : 'disabled'}>${icon('sparkles')} Generate a new roadmap</button></div></div>
    <div class="job-slot" style="margin-bottom:14px"></div>
    <div id="rm"></div>`.toString();
  const running = showJob(ctx, $('.job-slot', view), rjob);
  bindJobActions(view, ctx);
  if (running) $('[data-act=generate]', view).disabled = true;
  on(view, 'click', '[data-act=generate]', async () => { if (await act(api.post('/roadmaps/generate', { project_id: pid }), 'Planning started')) ctx.refresh(); });
  on(view, 'click', '[data-act=approve]', async () => { if (await act(api.post(`/roadmaps/${rm.id}/approve`), 'Roadmap approved')) ctx.refresh(); });
  on(view, 'click', '[data-demo-dl]', () => toast(DEMO_MESSAGE, 'info'));

  const el = $('#rm', view);
  if (!rm) {
    el.innerHTML = emptyState('roadmap', 'No roadmap yet', approved.length ? 'Click “Generate a new roadmap” to plan workstreams, order and milestones.' : 'Approve some action items first. Only approved tasks are planned.').toString();
    return;
  }
  const c = rm.content; const v = rm.validation; const cats = c.categories || {};
  const wsColor = Object.fromEntries(c.workstreams.map((w, i) => [w.name, SPEAKER_COLORS[i % SPEAKER_COLORS.length]]));
  const tasks = c.workstreams.flatMap((w) => w.tasks.map((t) => ({ ...t, workstream: w.name })));
  const byId = Object.fromEntries(tasks.map((t) => [t.task_id, t]));
  const stat = (label, value, color = '') => html`<div class="card stat"><div class="label">${label}</div><div class="value" style="font-size:22px;${color ? `color:${color}` : ''}">${value}</div></div>`;

  el.innerHTML = html`
    <div class="row between" style="margin-bottom:12px"><div class="row"><h2>Version ${rm.version}</h2>${badge(rm.validation_status)}
      <span class="muted small">${rm.created_by === 'user' ? 'edited by a person' : 'AI-generated'} · ${fmtDate(rm.created_at)}</span></div></div>
    <div class="grid cols-5">${stat('Workstreams', c.workstreams.length)}${stat('Confirmed commitments', cats.confirmed_commitments || 0)}
      ${stat('Dependencies from meetings', cats.explicit_dependencies || 0, 'var(--green)')}${stat('AI-inferred dependencies', cats.ai_inferred_dependencies || 0, 'var(--violet)')}
      ${stat('Errors / warnings', `${v.error_count || 0} / ${v.warning_count || 0}`, v.error_count ? 'var(--red)' : '')}</div>
    ${v.issues?.length ? html`<details class="more card" style="margin-top:14px" ${v.error_count ? 'open' : ''}><summary>Validation: ${v.error_count || 0} error(s), ${v.warning_count || 0} warning(s)</summary>
      <div class="stack">${v.issues.map((i) => callout(i.severity === 'error' ? 'error' : 'warn', html`<b>${i.type.replace(/_/g, ' ')}:</b> ${i.message}`))}</div></details>` : ''}
    <nav class="tabs" style="margin-top:18px">${TABS.map(([k, l]) => html`<a href="#/roadmap/${k}" class="${k === tab ? 'active' : ''}">${l}</a>`)}</nav>
    <div id="rm-tab"></div>`.toString();

  const t = $('#rm-tab', el);
  const views = { plan, timeline, graph, ai, edit, export: exp };
  (views[tab] || plan)(t, { c, rm, tasks, byId, wsColor, ctx, pid });
}

function depChips(t, byId) {
  return t.dependencies.map((d) => html`<span class="badge plain ${d.kind === 'explicit' ? 'green' : 'violet'}" title="${d.kind === 'explicit' ? 'Stated in a meeting' : 'Inferred by AI'}">${short(byId[d.task_id]?.description || d.task_id, 34)}</span>`);
}

function plan(el, { c, byId, wsColor }) {
  el.innerHTML = html`<div class="legend" style="margin-bottom:6px"><span><i style="background:var(--green)"></i>dependency stated in a meeting</span>
    <span><i style="background:var(--violet)"></i>dependency inferred by AI</span><span>${icon('flag')} milestone (AI suggestion)</span></div>
    ${c.workstreams.map((w) => html`<div class="ws-head"><span class="ws-dot" style="background:${wsColor[w.name]}"></span><h2>${w.name}</h2><span class="muted small">${w.description || ''}</span></div>
      <div class="table-wrap"><table><thead><tr><th style="width:40px">#</th><th>Task</th><th>Owner</th><th>Start</th><th>End</th><th>Waits for</th><th>Status</th></tr></thead><tbody>
      ${w.tasks.map((x) => html`<tr><td class="muted">${x.sequence ?? '–'}</td>
        <td>${x.milestone ? html`<span style="color:var(--amber)" title="Milestone">${icon('flag')}</span> ` : ''}${x.description}</td>
        <td>${x.owner}</td><td>${x.start_date ? fmtDate(x.start_date, { day: 'numeric', month: 'short' }) : '–'}</td>
        <td>${x.end_date ? fmtDate(x.end_date, { day: 'numeric', month: 'short' }) : '–'}${x.schedule_estimated ? html` <span class="muted small">(est.)</span>` : ''}</td>
        <td><div class="badges">${depChips(x, byId)}</div></td><td>${badge(x.execution_status)}</td></tr>`)}</tbody></table></div>`)}`.toString();
}

function timeline(el, { tasks, wsColor }) {
  const rows = tasks.filter((t) => t.start_date && t.end_date);
  if (!rows.length) { el.innerHTML = emptyState('calendar', 'No dates to plot', 'Tasks need deadlines, or dependencies on tasks with deadlines, to be scheduled.').toString(); return; }
  const day = 86400000;
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const starts = rows.map((t) => parseDate(t.start_date).getTime());
  const ends = rows.map((t) => parseDate(t.end_date).getTime() + day);
  const min = Math.min(...starts, today.getTime()) - day; const max = Math.max(...ends, today.getTime() + day) + day;
  const pos = (ms) => (100 * (ms - min)) / (max - min);
  const ticks = Array.from({ length: 6 }, (_, i) => min + ((max - min) * i) / 5);
  el.innerHTML = html`<div class="card"><div class="gantt">
    <div class="gantt-axis"><span></span><div class="ticks">${ticks.map((ms) => html`<span style="left:${pos(ms)}%">${new Date(ms).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })}</span>`)}</div></div>
    ${rows.map((t) => {
      const s = parseDate(t.start_date).getTime(); const e = parseDate(t.end_date).getTime() + day;
      return html`<div class="gantt-row"><div class="gantt-label" title="${t.description}">${t.milestone ? '⚑ ' : ''}${t.description}<br><small>${t.owner} · ${t.workstream}</small></div>
        <div class="gantt-track"><div class="gantt-today" style="left:${pos(today.getTime())}%"></div>
        <div class="gantt-bar ${t.schedule_estimated ? 'est' : ''}" style="left:${pos(s)}%;width:${Math.max(pos(e) - pos(s), 0.8)}%;background:${wsColor[t.workstream]}"
          title="${t.description}: ${fmtDate(t.start_date)} → ${fmtDate(t.end_date)}${t.schedule_estimated ? ' (estimated)' : ''}"></div></div></div>`;
    })}</div>
    <div class="legend" style="margin-top:14px">${Object.entries(wsColor).map(([n, col]) => html`<span><i style="background:${col};height:8px"></i>${n}</span>`)}
      <span><i style="border-top:2px dashed var(--accent-2);height:0"></i>today</span><span>Striped bars: no agreed deadline, dates estimated from dependencies</span></div></div>`.toString();
}

function graph(el, { c, tasks }) {
  const deps = c.dependencies || [];
  if (!tasks.length) { el.innerHTML = emptyState('roadmap', 'No tasks', '').toString(); return; }
  const layers = {};
  tasks.forEach((t) => { (layers[t.sequence || 1] ||= []).push(t.task_id); });
  const keys = Object.keys(layers).map(Number).sort((a, b) => a - b);
  const W = 220; const H = 54; const GX = 90; const GY = 26; const P = 20;
  const pos = {};
  keys.forEach((k, xi) => layers[k].forEach((id, yi) => { pos[id] = { x: P + xi * (W + GX), y: P + yi * (H + GY) }; }));
  const width = P * 2 + keys.length * W + (keys.length - 1) * GX;
  const height = P * 2 + Math.max(...keys.map((k) => layers[k].length)) * (H + GY) - GY;
  const edges = deps.filter((d) => pos[d.task_id] && pos[d.depends_on]).map((d) => {
    const a = pos[d.depends_on]; const b = pos[d.task_id];
    const x1 = a.x + W; const y1 = a.y + H / 2; const x2 = b.x - 6; const y2 = b.y + H / 2; const mx = (x1 + x2) / 2;
    const col = d.kind === 'explicit' ? 'var(--green)' : 'var(--violet)';
    return `<path d="M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}" fill="none" stroke="${col}" stroke-width="1.8" ${d.kind === 'explicit' ? '' : 'stroke-dasharray="5 4"'} marker-end="url(#arr-${d.kind})"><title>${esc(d.rationale || '')}</title></path>`;
  }).join('');
  const nodes = tasks.map((t) => {
    const p = pos[t.task_id];
    return `<g class="node ${t.milestone ? 'milestone' : ''}" transform="translate(${p.x},${p.y})"><title>${esc(t.description)}</title>
      <rect width="${W}" height="${H}" rx="10" stroke-width="1.3"/>
      <text x="12" y="22">${t.milestone ? '⚑ ' : ''}${esc(short(t.description, 28))}</text><text class="sub" x="12" y="40">${esc(short(t.owner, 18))} · step ${t.sequence ?? '?'}</text></g>`;
  }).join('');
  el.innerHTML = html`<div class="card"><div style="overflow-x:auto"><svg class="graph" viewBox="0 0 ${width} ${height}" style="min-width:${Math.min(width, 900)}px" role="img" aria-label="Task dependency graph">
    <defs>${['explicit', 'inferred'].map((k) => raw(`<marker id="arr-${k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="${k === 'explicit' ? 'var(--green)' : 'var(--violet)'}"/></marker>`))}</defs>
    ${raw(edges)}${raw(nodes)}</svg></div>
    <div class="legend" style="margin-top:12px"><span><i style="background:var(--green)"></i>stated in a meeting</span><span><i style="background:var(--violet)"></i>inferred by AI</span>
    <span>Left to right = execution order</span></div></div>`.toString();
}

function ai(el, { c, byId }) {
  const inferred = (c.dependencies || []).filter((d) => d.kind === 'inferred');
  el.innerHTML = html`<div class="stack">${callout('warn', html`Everything on this tab is an <b>AI suggestion</b>. None of it was decided in a meeting.`, 'bot')}
    <div class="grid cols-2">
      <div class="card"><h3>Suggested milestones</h3>${c.milestones?.length ? html`<ul class="clean" style="margin-top:8px">${c.milestones.map((m) => html`<li><b>${m.name}</b>: reached when “${byId[m.task_id]?.description || m.task_id}” is done. <span class="muted">${m.rationale || ''}</span></li>`)}</ul>` : html`<p class="muted small" style="margin-top:6px">None.</p>`}</div>
      <div class="card"><h3>Suggested additional tasks</h3>${c.recommended_tasks?.length ? html`<ul class="clean" style="margin-top:8px">${c.recommended_tasks.map((r) => html`<li>${r.description} <span class="muted">${r.rationale || ''}</span></li>`)}</ul>
        <p class="small muted" style="margin-top:8px">To adopt one, add it as an action item in the relevant meeting and approve it.</p>` : html`<p class="muted small" style="margin-top:6px">None.</p>`}</div>
      <div class="card"><h3>Possible missing prerequisites</h3>${c.missing_prerequisites?.length ? html`<ul class="clean" style="margin-top:8px">${c.missing_prerequisites.map((x) => html`<li>${x}</li>`)}</ul>` : html`<p class="muted small" style="margin-top:6px">None.</p>`}</div>
      <div class="card"><h3>AI-inferred dependencies</h3>${inferred.length ? html`<ul class="clean" style="margin-top:8px">${inferred.map((d) => html`<li>“${byId[d.task_id]?.description || d.task_id}” waits for “${byId[d.depends_on]?.description || d.depends_on}”. <span class="muted">${d.rationale || ''}</span></li>`)}</ul>` : html`<p class="muted small" style="margin-top:6px">None.</p>`}</div>
    </div></div>`.toString();
}

function edit(el, { c, rm, tasks, byId, ctx }) {
  const names = c.workstreams.map((w) => w.name);
  const opts = (sel) => tasks.map((t) => html`<option value="${t.task_id}" ${t.task_id === sel ? 'selected' : ''}>${short(t.description, 60)}</option>`);
  const depRow = (d = {}) => html`<tr class="dep-row"><td><select name="task">${opts(d.task_id)}</select></td><td><select name="dep">${opts(d.depends_on)}</select></td>
    <td><input name="why" value="${d.rationale || ''}" placeholder="Why?"></td><td><button class="btn sm ghost icon" type="button" data-del-row aria-label="Remove">${icon('x')}</button></td></tr>`;
  const milestoneIds = new Set((c.milestones || []).map((m) => m.task_id));
  el.innerHTML = html`<form class="stack" id="rm-edit">
    ${callout('info', 'Edits are saved as a new roadmap version and re-validated. Dependencies stated in meetings are edited on the task itself (Meetings → Action items).')}
    <div class="card"><h3>Workstreams and milestones</h3><p class="small muted" style="margin:4px 0 10px">Type a new name to create a workstream.</p>
      <datalist id="ws-names">${names.map((n) => html`<option value="${n}">`)}</datalist>
      <div class="table-wrap"><table><thead><tr><th>Task</th><th style="width:240px">Workstream</th><th style="width:90px">Milestone</th></tr></thead><tbody>
      ${tasks.map((t) => html`<tr data-task="${t.task_id}"><td>${t.description}<div class="small muted">${t.owner}</div></td><td><input name="ws" list="ws-names" value="${t.workstream}"></td>
        <td><input type="checkbox" name="ms" ${milestoneIds.has(t.task_id) ? 'checked' : ''}></td></tr>`)}</tbody></table></div></div>
    <div class="card"><div class="card-head"><h3>AI-inferred dependencies</h3><button class="btn sm" type="button" data-add-row>${icon('plus')} Add dependency</button></div>
      <div class="table-wrap"><table><thead><tr><th>Task</th><th>Must wait for</th><th>Why</th><th></th></tr></thead><tbody id="dep-rows">
      ${(c.dependencies || []).filter((d) => d.kind === 'inferred').map(depRow)}</tbody></table></div></div>
    <div class="row"><button class="btn primary" type="submit">${icon('save')} Save as new version and re-validate</button>
      <button class="btn" type="button" data-act="revalidate" title="After approving more tasks or changing deadlines">${icon('refresh')} Re-validate against current tasks</button></div>
  </form>`.toString();
  on(el, 'click', '[data-add-row]', () => $('#dep-rows', el).insertAdjacentHTML('beforeend', depRow().toString()));
  on(el, 'click', '[data-del-row]', (e, b) => b.closest('tr').remove());
  on(el, 'click', '[data-act=revalidate]', async () => { if (await act(api.post(`/roadmaps/${rm.id}/validate`), 'Re-validated')) ctx.refresh(); });
  $('#rm-edit', el).addEventListener('submit', async (e) => {
    e.preventDefault();
    const desc = Object.fromEntries(c.workstreams.map((w) => [w.name, w.description]));
    const wsMap = {}; const ms = [];
    $$('tr[data-task]', el).forEach((tr) => {
      const name = $('[name=ws]', tr).value.trim() || 'Unsorted';
      (wsMap[name] ||= []).push(tr.dataset.task);
      if ($('[name=ms]', tr).checked) ms.push(tr.dataset.task);
    });
    const oldMs = Object.fromEntries((c.milestones || []).map((m) => [m.task_id, m]));
    const body = {
      workstreams: Object.entries(wsMap).map(([name, ids]) => ({ name, description: desc[name] || null, task_ids: ids })),
      dependencies: $$('.dep-row', el).map((tr) => ({ task_id: $('[name=task]', tr).value, depends_on: $('[name=dep]', tr).value, kind: 'inferred', rationale: $('[name=why]', tr).value.trim() || 'Added by user' }))
        .filter((d) => d.task_id && d.depends_on && d.task_id !== d.depends_on),
      milestones: ms.map((id) => oldMs[id] || { name: `${short(byId[id].description, 40)} done`, task_id: id, rationale: 'Set by user' }),
    };
    if (await act(api.put(`/roadmaps/${rm.id}`, body), 'Saved as a new version')) ctx.go('roadmap/plan');
  });
}

function exp(el, { pid }) {
  el.innerHTML = html`<div class="grid cols-2">${exportCard('Roadmap', `/projects/${pid}/export`, 'roadmap', { docx: 'Word', pdf: 'PDF', csv: 'CSV (Excel)', md: 'Markdown' })}
    ${exportCard('All tasks', `/projects/${pid}/export`, 'tasks', { csv: 'CSV (Excel)', docx: 'Word', pdf: 'PDF', md: 'Markdown' })}</div>`.toString();
}
