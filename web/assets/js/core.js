// MeetFlow core: safe HTML templating, API client (with a read-only demo mode), icons, formatting, toasts, dialogs.

// ---------------------------------------------------------------- safe HTML
class Safe { constructor(s) { this.s = s; } toString() { return this.s; } }
export const raw = (s) => new Safe(String(s ?? ''));
export function esc(v) {
  return String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
function part(v) {
  if (v instanceof Safe) return v.s;
  if (Array.isArray(v)) return v.map(part).join('');
  if (v === null || v === undefined || v === false) return '';
  return esc(v);
}
/** Tagged template: every interpolation is escaped unless it is itself html`` / raw(). */
export function html(strings, ...values) {
  let out = strings[0];
  values.forEach((v, i) => { out += part(v) + strings[i + 1]; });
  return new Safe(out);
}
export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
/** Delegated events: on(root, 'click', '[data-act=approve]', (e, el) => …) */
export function on(root, type, selector, fn) {
  root.addEventListener(type, (e) => {
    const el = e.target.closest(selector);
    if (el && root.contains(el)) fn(e, el);
  });
}

// ---------------------------------------------------------------- API
export class ApiError extends Error {
  constructor(status, code, message, details) { super(message); Object.assign(this, { status, code, details }); }
}
const DEMO = window.MEETFLOW_DEMO || null;
export const isDemo = !!DEMO;
export const DEMO_MESSAGE = 'This is a read-only demo with a sample meeting. Install MeetFlow to process your own recordings.';
let unauthorizedHandler = null;
export const onUnauthorized = (fn) => { unauthorizedHandler = fn; };

export function urlFor(path, params) {
  const q = Object.entries(params || {})
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`).join('&');
  return q ? `${path}?${q}` : path;
}

async function request(method, path, { params, body, form } = {}) {
  const url = urlFor(path, params);
  if (DEMO) {
    if (method !== 'GET') throw new ApiError(0, 'demo', DEMO_MESSAGE);
    if (!(url in DEMO.get)) throw new ApiError(404, 'not_found', 'Not available in the demo');
    return structuredClone(DEMO.get[url]);
  }
  let res;
  try {
    res = await fetch(url, {
      method, credentials: 'same-origin',
      headers: body !== undefined ? { 'Content-Type': 'application/json' } : {},
      body: body !== undefined ? JSON.stringify(body) : form,
    });
  } catch {
    throw new ApiError(0, 'backend_unreachable', 'Cannot reach MeetFlow. Is it still running? Start it with scripts/run_local.sh');
  }
  if (res.status === 401 && !path.startsWith('/auth/') && unauthorizedHandler) unauthorizedHandler();
  if (!res.ok) {
    let err = {};
    try { err = (await res.json()).error || {}; } catch { /* not JSON */ }
    throw new ApiError(res.status, err.code || 'error', err.message || `${res.status} ${res.statusText}`, err.details);
  }
  if (res.status === 204) return null;
  return (res.headers.get('content-type') || '').includes('json') ? res.json() : res.text();
}

export const api = {
  get: (path, params) => request('GET', path, { params }),
  post: (path, body) => request('POST', path, { body: body ?? {} }),
  put: (path, body) => request('PUT', path, { body }),
  patch: (path, body) => request('PATCH', path, { body }),
  del: (path, params) => request('DELETE', path, { params }),
  /** GET that resolves to null on 404 (resource not created yet). */
  async maybe(path, params) {
    try { return await request('GET', path, { params }); } catch (e) { if (e.status === 404) return null; throw e; }
  },
  /** Multipart upload with progress callback (0..1). */
  upload(path, file, fields, onProgress) {
    if (DEMO) return Promise.reject(new ApiError(0, 'demo', DEMO_MESSAGE));
    return new Promise((resolve, reject) => {
      const fd = new FormData();
      fd.append('file', file, file.name);
      Object.entries(fields).forEach(([k, v]) => { if (v !== null && v !== undefined && v !== '') fd.append(k, v); });
      const xhr = new XMLHttpRequest();
      xhr.open('POST', path);
      xhr.withCredentials = true;
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total);
      xhr.onload = () => {
        let data = null;
        try { data = JSON.parse(xhr.responseText); } catch { /* ignore */ }
        if (xhr.status >= 200 && xhr.status < 300) resolve(data);
        else reject(new ApiError(xhr.status, data?.error?.code || 'error', data?.error?.message || `Upload failed (${xhr.status})`));
      };
      xhr.onerror = () => reject(new ApiError(0, 'backend_unreachable', 'Upload failed: lost connection to MeetFlow'));
      xhr.send(fd);
    });
  },
};
export const mediaUrl = (id) => (DEMO ? DEMO.media?.[id] || null : `/meetings/${id}/media`);
export const exportUrl = (path, params) => (DEMO ? null : urlFor(path, params));

// ---------------------------------------------------------------- icons (24px stroke icons)
const ICONS = {
  dashboard: 'M3 3h7v9H3z M14 3h7v5h-7z M14 12h7v9h-7z M3 16h7v5H3z',
  folder: 'M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z',
  users: 'M16 19v-1a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v1 M9 10a3 3 0 1 0 0-6 3 3 0 0 0 0 6 M22 19v-1a4 4 0 0 0-3-3.87 M16 4.13a3 3 0 0 1 0 5.75',
  tasks: 'M9 11l3 3 8-8 M20 12v6a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h9',
  roadmap: 'M6 3v12 M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6 M6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6 M18 9a9 9 0 0 1-9 9',
  mic: 'M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3z M19 10v2a7 7 0 0 1-14 0v-2 M12 19v3',
  settings: 'M4 21v-7 M4 10V3 M12 21v-9 M12 8V3 M20 21v-5 M20 12V3 M1 14h6 M9 8h6 M17 16h6',
  upload: 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4 M17 8l-5-5-5 5 M12 3v12',
  download: 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4 M7 10l5 5 5-5 M12 15V3',
  check: 'M20 6L9 17l-5-5',
  x: 'M18 6L6 18 M6 6l12 12',
  plus: 'M12 5v14 M5 12h14',
  alert: 'M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z M12 9v4 M12 17h.01',
  info: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z M12 16v-4 M12 8h.01',
  sparkles: 'M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z M19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9z',
  refresh: 'M21 12a9 9 0 1 1-3-6.7L21 8 M21 3v5h-5',
  trash: 'M3 6h18 M8 6V4h8v2 M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6',
  search: 'M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16z M21 21l-4.3-4.3',
  lock: 'M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z',
  arrow: 'M5 12h14 M12 5l7 7-7 7',
  back: 'M19 12H5 M12 19l-7-7 7-7',
  menu: 'M3 6h18 M3 12h18 M3 18h18',
  edit: 'M12 20h9 M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z',
  link: 'M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7 M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7',
  merge: 'M18 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6 M6 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6 M6 21V9a9 9 0 0 0 9 9',
  flag: 'M4 22V4 M4 4h13l-2 4 2 4H4',
  bot: 'M12 8V4H8 M4 8h16v12H4z M2 14h2 M20 14h2 M9 13v2 M15 13v2',
  wave: 'M2 12h2 M6 8v8 M10 4v16 M14 7v10 M18 10v4 M22 12h0',
  logout: 'M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4 M16 17l5-5-5-5 M21 12H9',
  clock: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z M12 6v6l4 2',
  file: 'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z M14 2v6h6',
  external: 'M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6 M15 3h6v6 M10 14L21 3',
  calendar: 'M3 6a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z M16 2v4 M8 2v4 M3 10h18',
  user: 'M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2 M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z',
  verified: 'M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z M9 12l2 2 4-4',
  save: 'M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z M17 21v-8H7v8 M7 3v5h8',
};
export const icon = (name, cls = '') => raw(
  `<svg class="i ${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${ICONS[name] || ICONS.info}"/></svg>`);

// ---------------------------------------------------------------- formatting
export function fmtTs(sec) {
  const s = Math.floor(sec || 0); const h = Math.floor(s / 3600); const m = Math.floor((s % 3600) / 60); const r = s % 60;
  const mm = String(m).padStart(2, '0'); const ss = String(r).padStart(2, '0');
  return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}
export function fmtDuration(sec) {
  if (!sec) return '–';
  const s = Math.round(sec); const h = Math.floor(s / 3600); const m = Math.floor((s % 3600) / 60);
  return h ? `${h}h ${String(m).padStart(2, '0')}m` : `${m}m ${String(s % 60).padStart(2, '0')}s`;
}
export function fmtSize(n) {
  if (!n) return '–';
  const u = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i += 1; }
  return `${n.toFixed(i >= 3 ? 1 : 0)} ${u[i]}`;
}
export function parseDate(v) {
  if (!v) return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(v);
  return m ? new Date(+m[1], +m[2] - 1, +m[3]) : new Date(v);
}
export function fmtDate(v, opts = { day: 'numeric', month: 'short', year: 'numeric' }) {
  const d = parseDate(v); return d ? d.toLocaleDateString(undefined, opts) : '–';
}
export function fmtDateTime(v) {
  const d = parseDate(v); return d ? d.toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '–';
}
export const todayISO = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
export const initials = (name) => String(name || '?').split(/[\s_]+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('');
export const SPEAKER_COLORS = ['#8b7cff', '#22d3ee', '#34d399', '#fbbf24', '#f472b6', '#60a5fa', '#fb923c', '#a3e635'];

// ---------------------------------------------------------------- statuses, flags, stages
const STATUS = {
  uploaded: ['Uploaded', ''], queued: ['Queued', ''], processing: ['Processing', 'blue'], transcribed: ['Transcribed', 'blue'],
  awaiting_transcript_review: ['Review transcript', 'orange'], transcript_approved: ['Transcript approved', 'blue'],
  analysing: ['Analysing', 'blue'], minutes_ready: ['Minutes ready', 'blue'], awaiting_action_approval: ['Approve action items', 'orange'],
  completed: ['Completed', 'green'], failed: ['Failed', 'red'], pending_approval: ['Pending approval', 'orange'],
  approved: ['Approved', 'green'], rejected: ['Rejected', ''], merged: ['Merged', ''], todo: ['To do', ''],
  in_progress: ['In progress', 'blue'], blocked: ['Blocked', 'red'], done: ['Done', 'green'], pending_review: ['Pending review', 'orange'],
  confirmed: ['Confirmed', 'green'], uncertain: ['Needs review', 'orange'], needs_confirmation: ['Confirm date', 'orange'],
  proposed: ['Proposed', 'orange'], unassigned: ['Unassigned', 'red'], none: ['No deadline', ''], running: ['Running', 'blue'],
  accepted: ['Accepted', 'green'], explicit: ['Explicit', 'green'], inferred: ['Inferred', 'violet'],
};
const OWNER_LABEL = { confirmed: 'Owner confirmed', proposed: 'Owner proposed', unassigned: 'No owner' };
const DEADLINE_LABEL = { confirmed: 'Date confirmed', needs_confirmation: 'Confirm date', none: 'No deadline' };
export const ownerBadge = (s) => badge(s, '', OWNER_LABEL[s]);
export const deadlineBadge = (s) => badge(s, '', DEADLINE_LABEL[s]);
export function badge(status, extra = '', labelOverride = null) {
  const [defaultLabel, color] = STATUS[status] || [String(status || '–').replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase()), ''];
  return html`<span class="badge ${color} ${extra}">${labelOverride || defaultLabel}</span>`;
}
export const tag = (label, color = '') => html`<span class="badge plain ${color}">${label}</span>`;

const FLAGS = {
  no_evidence: 'No supporting transcript evidence',
  invalid_segment_reference: 'AI cited a segment that does not exist',
  evidence_relinked: 'Evidence re-linked by matching the quote',
  quote_not_found_in_evidence: 'Quoted words not found in the cited segment',
  missing_owner: 'No owner identified',
  collective_owner: "Owner was a group ('we', 'the team')",
  owner_not_supported_by_transcript: 'Suggested owner not found in transcript, removed',
  speaker_identity_unconfirmed: "Owner is a speaker whose identity isn't confirmed",
  missing_deadline: 'No deadline mentioned',
  ambiguous_deadline: 'Deadline is ambiguous, please confirm the date',
  deadline_not_in_transcript: 'Suggested deadline not in transcript, removed',
  inferred_task: 'Inferred by AI, not stated explicitly',
  proposed_not_accepted: 'Proposed to the owner, not clearly accepted',
  possible_update_of_existing_task: 'Looks like an update to an existing task',
  added_manually_without_evidence: 'Added manually (no transcript evidence)',
};
export function flagText(f) {
  if (f.startsWith('contradictory_commitment')) return `Contradicts another item (${f.split(':').pop().replace(/_/g, ' ')})`;
  return FLAGS[f] || f.replace(/_/g, ' ');
}
export const flags = (list) => html`${(list || []).map((f) => html`<div class="flag">${icon('alert')}<span>${flagText(f)}</span></div>`)}`;

export const STAGES = {
  media_validation: 'Check the file', audio_extraction: 'Extract audio', audio_preprocessing: 'Prepare audio',
  transcription: 'Speech to text', diarization: 'Identify speakers', transcript_alignment: 'Build transcript',
  transcript_review: 'Your transcript review', topic_segmentation: 'Split into sections', summary_generation: 'Write minutes',
  decision_extraction: 'Find decisions', action_extraction: 'Find action items', evidence_validation: 'Check evidence',
  project_state_update: 'Compare with earlier meetings', human_approval: 'Your approval', roadmap_generation: 'Plan workstreams',
  dependency_validation: 'Validate dependencies',
};

// ---------------------------------------------------------------- toasts & dialogs
export function toast(message, kind = 'ok') {
  let box = $('.toasts');
  if (!box) { box = document.createElement('div'); box.className = 'toasts'; box.setAttribute('role', 'status'); document.body.append(box); }
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.innerHTML = html`${icon(kind === 'error' ? 'alert' : kind === 'info' ? 'info' : 'check')}<span>${message}</span>`.toString();
  box.append(el);
  setTimeout(() => el.remove(), kind === 'error' ? 7000 : 3500);
}

/** Run an API call; toast the outcome; return the result, or undefined on failure. */
export async function act(promise, success) {
  try {
    const res = await promise;
    if (success) toast(success);
    return res ?? true;
  } catch (e) {
    toast(e.message || String(e), e.code === 'demo' ? 'info' : 'error');
    return undefined;
  }
}

export function confirmDialog({ title, body = '', confirm = 'Confirm', danger = false }) {
  return new Promise((resolve) => {
    const d = document.createElement('dialog');
    d.innerHTML = html`<h3>${title}</h3><p class="muted">${body}</p>
      <div class="row"><button class="btn" value="no">Cancel</button>
      <button class="btn ${danger ? 'danger' : 'primary'}" value="yes">${confirm}</button></div>`.toString();
    document.body.append(d);
    d.addEventListener('click', (e) => {
      const b = e.target.closest('button');
      if (b) { d.close(); resolve(b.value === 'yes'); }
    });
    d.addEventListener('close', () => { d.remove(); resolve(false); });
    d.showModal();
  });
}

export const emptyState = (iconName, title, text, action = '') => html`
  <div class="empty">${icon(iconName)}<h3>${title}</h3><p>${text}</p>${action}</div>`;

export const callout = (kind, text, iconName) => html`
  <div class="callout ${kind}">${icon(iconName || { info: 'info', warn: 'alert', error: 'alert', ok: 'check', next: 'arrow' }[kind])}
  <div class="grow">${text}</div></div>`;

export function storeGet(key) { try { return localStorage.getItem(key); } catch { return null; } }
export function storeSet(key, v) { try { if (v == null) localStorage.removeItem(key); else localStorage.setItem(key, v); } catch { /* private mode */ } }
