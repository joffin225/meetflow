// MeetFlow web app: shell, hash router, project context, sign-in.
import {
  $, $$, act, api, callout, html, icon, isDemo, on, onUnauthorized, storeGet, storeSet, toast,
} from './core.js';
import * as dashboard from './pages/dashboard.js';
import * as projects from './pages/projects.js';
import * as meetings from './pages/meetings.js';
import * as tasks from './pages/tasks.js';
import * as roadmap from './pages/roadmap.js';
import * as audio from './pages/audio.js';
import * as settings from './pages/settings.js';

const NAV = [
  ['Workspace', [['', 'Dashboard', 'dashboard'], ['projects', 'Projects', 'folder'], ['meetings', 'Meetings', 'users'],
    ['tasks', 'Tasks', 'tasks'], ['roadmap', 'Roadmap', 'roadmap']]],
  ['Tools', [['audio', 'Diarized transcript', 'mic']]],
  ['System', [['settings', 'Settings', 'settings']]],
];
const PAGES = { '': dashboard, projects, meetings, tasks, roadmap, audio, settings };
const PROJECT_SCOPED = new Set(['meetings', 'tasks', 'roadmap']);

const app = $('#app');
let timers = [];
let renderSeq = 0;
const ctx = {
  projects: [], project: null, health: null, stats: {}, auth: { auth_required: false },
  go: (hash) => { if (location.hash === `#/${hash}`) render(); else location.hash = `#/${hash}`; },
  refresh: () => render({ keepScroll: true }),
  every(fn, ms) { const id = setInterval(fn, ms); timers.push(id); return id; },
  setProject(id) {
    ctx.project = ctx.projects.find((p) => p.id === id) || null;
    storeSet('meetflow.project', ctx.project?.id);
  },
  async loadProjects() {
    ctx.projects = (await api.get('/projects')).filter((p) => !p.is_system);
    const saved = storeGet('meetflow.project');
    ctx.setProject(ctx.projects.some((p) => p.id === (ctx.project?.id || saved)) ? (ctx.project?.id || saved) : ctx.projects[0]?.id);
  },
};

function parseRoute() {
  const parts = location.hash.replace(/^#\/?/, '').split('?')[0].split('/').filter(Boolean).map(decodeURIComponent);
  return { page: parts[0] || '', params: parts.slice(1) };
}

function shell() {
  app.innerHTML = html`
    <div class="shell">
      <aside class="sidebar" aria-label="Main navigation">
        <a class="brand" href="#/"><img src="assets/img/logo.svg" alt=""><span><b>MeetFlow</b><small>Meetings → execution</small></span></a>
        ${NAV.map(([label, items]) => html`<nav class="nav"><div class="nav-label">${label}</div>${items.map(([path, title, ic]) => html`
          <a href="#/${path}" data-nav="${path}">${icon(ic)}<span>${title}</span>${path === 'meetings' ? html`<span class="count hidden" id="pending-count"></span>` : ''}</a>`)}</nav>`)}
        <div class="sidebar-foot">
          <div class="pill-status off" id="status-pill"><span class="wave"><i></i><i></i><i></i><i></i></span><span>Checking…</span></div>
          <button class="btn ghost sm hidden" id="logout">${icon('logout')} Sign out</button>
        </div>
      </aside>
      <div class="main">
        ${isDemo ? html`<div class="demo-banner">${icon('sparkles')} <span>You're exploring a <b>live demo</b> with a real sample meeting processed by MeetFlow. It's read-only.</span>
          <a class="btn sm primary" href="../#download">Get MeetFlow</a></div>` : ''}
        <header class="topbar">
          <button class="btn icon ghost menu-btn" id="menu" aria-label="Open menu">${icon('menu')}</button>
          <div class="row" id="project-switch"></div>
          <div class="spacer"></div>
          <a class="btn sm ghost" href="#/audio" title="Diarized transcript of any audio">${icon('mic')}<span>Any audio</span></a>
          <a class="btn sm primary" href="#/meetings/new">${icon('upload')}<span>New meeting</span></a>
        </header>
        <main class="content" id="content" tabindex="-1"></main>
      </div>
    </div>`.toString();
  on(app, 'click', '#menu', () => $('.shell').classList.toggle('nav-open'));
  on(app, 'click', '.nav a', () => $('.shell').classList.remove('nav-open'));
  on(app, 'click', '#logout', async () => { await act(api.post('/auth/logout')); location.reload(); });
  on(app, 'change', '#project-select', (e, s) => {
    ctx.setProject(s.value);
    const { page } = parseRoute();
    ctx.go(page === 'meetings' ? 'meetings' : page);
  });
}

function paintChrome(page) {
  $$('[data-nav]').forEach((a) => a.classList.toggle('active', a.dataset.nav === page));
  const sw = $('#project-switch');
  sw.innerHTML = PROJECT_SCOPED.has(page) && ctx.projects.length ? html`
    ${icon('folder')}<select id="project-select" aria-label="Current project">
    ${ctx.projects.map((p) => html`<option value="${p.id}" ${p.id === ctx.project?.id ? 'selected' : ''}>${p.name}</option>`)}</select>`.toString() : '';
  const n = ctx.stats.pending_approval || 0;
  const c = $('#pending-count');
  c.textContent = n; c.classList.toggle('hidden', !n);
  c.title = `${n} action item(s) awaiting approval`;
}

function paintStatus() {
  const pill = $('#status-pill');
  const h = ctx.health;
  if (isDemo) { pill.className = 'pill-status'; pill.lastElementChild.textContent = 'Demo · sample data'; return; }
  if (!h?.checks) { pill.className = 'pill-status off'; pill.lastElementChild.textContent = h ? 'Signed out' : 'Offline'; return; }
  const llm = h.checks.llm || {};
  pill.className = `pill-status ${h.ok ? '' : 'off'}`;
  pill.lastElementChild.innerHTML = h.ok
    ? html`${llm.local ? 'Local AI' : 'External AI'} · <span class="mono">${llm.model}</span>`.toString()
    : html`<a href="#/settings">Setup needs attention</a>`.toString();
  $('#logout').classList.toggle('hidden', !ctx.auth.auth_required);
}

async function render({ keepScroll = false } = {}) {
  const seq = ++renderSeq;
  timers.forEach(clearInterval); timers = [];
  const { page, params } = parseRoute();
  const mod = PAGES[page] || dashboard;
  const content = $('#content');
  const y = window.scrollY;
  const view = document.createElement('div');
  try {
    await ctx.loadProjects();
    ctx.stats = await api.get('/stats').catch(() => ({}));
  } catch (e) {
    if (seq === renderSeq) content.replaceChildren(errorView(e));
    return;
  }
  if (seq !== renderSeq) return;
  paintChrome(page);
  if (!keepScroll) content.innerHTML = '<div class="skeleton"></div>';
  try {
    await mod.render(view, params, ctx);
    if (seq !== renderSeq) return;
    content.replaceChildren(view);
    document.title = `${view.dataset.title || 'MeetFlow'} · MeetFlow`;
    if (keepScroll) window.scrollTo(0, y); else { window.scrollTo(0, 0); content.focus({ preventScroll: true }); }
  } catch (e) {
    if (seq === renderSeq) content.replaceChildren(errorView(e));
    console.error(e);
  }
}

function errorView(e) {
  const d = document.createElement('div');
  d.innerHTML = callout('error', html`<b>Something went wrong.</b> ${e.message || e}`).toString();
  return d;
}

function loginView() {
  app.innerHTML = html`<div class="login"><div class="card">
    <img src="assets/img/logo.svg" alt=""><h1>MeetFlow</h1><p class="muted">Sign in to continue</p>
    <form id="login-form"><label class="field">Password<input type="password" name="password" autocomplete="current-password" required autofocus></label>
    <div id="login-error"></div><button class="btn primary" type="submit">Sign in</button></form></div></div>`.toString();
  $('#login-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const btn = $('button', e.target); btn.disabled = true;
    try {
      await api.post('/auth/login', { password: e.target.password.value });
      start();
    } catch (err) {
      $('#login-error').innerHTML = callout('error', err.message).toString();
      btn.disabled = false;
    }
  });
}

async function start() {
  if (!isDemo) {
    try { ctx.auth = await api.get('/auth/status'); } catch (e) { app.replaceChildren(errorView(e)); return; }
    if (ctx.auth.auth_required && !ctx.auth.authenticated) { loginView(); return; }
  }
  shell();
  api.get('/system/health').then((h) => { ctx.health = h; paintStatus(); }).catch(() => paintStatus());
  window.onhashchange = () => render();
  render();
}

// Desktop app (pywebview window): exports open a native "Save as…" dialog instead of a browser download.
document.addEventListener('click', async (e) => {
  const a = e.target.closest('a[download]');
  const native = window.pywebview?.api?.save_export;
  if (!a || !native) return;
  e.preventDefault();
  const r = await window.pywebview.api.save_export(a.getAttribute('href'));
  if (r?.ok) toast(`Saved to ${r.path}`);
  else if (!r?.cancelled) toast(r?.message || 'Could not save the file', 'error');
});

onUnauthorized(() => { timers.forEach(clearInterval); loginView(); });
start();
