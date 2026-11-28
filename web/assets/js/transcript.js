// Transcript review: audio player, "who is who" speaker naming, readable view with search, and a correction editor.
import {
  $, $$, act, api, esc, fmtDuration, fmtTs, html, icon, initials, mediaUrl, on, raw, SPEAKER_COLORS,
} from './core.js';

const state = {}; // per meeting: { mode, query, version }

export const speakerColors = (speakers, segments = []) => {
  const ids = [...new Set([...speakers.map((s) => s.speaker_id), ...segments.map((s) => s.speaker_id)])].sort();
  return Object.fromEntries(ids.map((id, i) => [id, SPEAKER_COLORS[i % SPEAKER_COLORS.length]]));
};
export const speakerNames = (speakers) => Object.fromEntries(speakers.map((s) => [s.speaker_id, s.participant_name || s.display_name || null]));

function highlight(text, q) {
  if (!q) return esc(text);
  const re = new RegExp(`(${q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')})`, 'ig');
  return text.split(re).map((p, i) => (i % 2 ? `<mark>${esc(p)}</mark>` : esc(p))).join('');
}

export function turnsHtml(segments, names, colors, query = '') {
  const q = query.trim().toLowerCase();
  const shown = q ? segments.filter((s) => s.text.toLowerCase().includes(q)) : segments;
  if (!shown.length) return html`<p class="muted">${q ? 'No part of the transcript matches your search.' : 'The transcript is empty.'}</p>`;
  const turns = [];
  for (const s of shown) {
    const last = turns[turns.length - 1];
    if (last && !q && last.speaker === s.speaker_id) last.segs.push(s);
    else turns.push({ speaker: s.speaker_id, start: s.start_time, segs: [s] });
  }
  return html`<div class="turns">${turns.map((t) => {
    const name = names[t.speaker] || t.speaker;
    return html`<div class="turn">
      <div class="avatar" style="background:${colors[t.speaker] || '#444'}22;color:${colors[t.speaker] || '#ccc'}">${initials(name)}</div>
      <div><div class="who"><b style="color:${colors[t.speaker]}">${name}</b>
        <button class="ts" data-seek="${t.start}" title="Play from here">${fmtTs(t.start)}</button></div>
      <div class="text">${t.segs.map((s) => html`${raw(highlight(s.text, q))}${s.is_corrected ? html` <span class="muted small" title="Corrected by a person">✎</span>` : ''} `)}</div></div>
    </div>`;
  })}</div>`;
}

function speakersCard(data, colors, confirm) {
  const total = data.speakers.reduce((a, s) => a + s.speech_seconds, 0) || 1;
  return html`<div class="card">
    <div class="card-head"><div><h3>Who is who?</h3>
      <p class="sub">Give each detected voice a name.${confirm ? ' Names stay unconfirmed, and are not used as task owners, until you tick “Confirmed”.' : ''}</p></div>
      <button class="btn sm" data-act="save-speakers">${icon('save')} Save names</button></div>
    <div class="table-wrap"><table><thead><tr><th>Voice</th><th style="width:28%">Talk time</th><th>Name</th>${confirm ? html`<th>Role</th><th>Confirmed</th>` : ''}</tr></thead>
    <tbody>${data.speakers.map((s) => {
      const pct = Math.round((100 * s.speech_seconds) / total);
      return html`<tr data-speaker="${s.speaker_id}">
        <td><span class="row"><span class="ws-dot" style="background:${colors[s.speaker_id]}"></span><span class="mono">${s.speaker_id}</span></span></td>
        <td><div class="small muted">${fmtDuration(s.speech_seconds)} · ${pct}%</div><div class="talk-bar"><span style="width:${pct}%;background:${colors[s.speaker_id]}"></span></div></td>
        <td><input name="name" value="${s.participant_name || ''}" placeholder="e.g. Priya" aria-label="Name for ${s.speaker_id}"></td>
        ${confirm ? html`<td><input name="role" value="${s.display_name || ''}" placeholder="optional" aria-label="Role for ${s.speaker_id}"></td>
        <td><input type="checkbox" name="confirmed" ${s.confirmed ? 'checked' : ''} aria-label="Confirm ${s.speaker_id}"></td>` : ''}
      </tr>`;
    })}</tbody></table></div></div>`;
}

function editorHtml(data, query) {
  const ids = [...new Set([...data.speakers.map((s) => s.speaker_id), ...data.segments.map((s) => s.speaker_id)])].sort();
  const q = query.trim().toLowerCase();
  const rows = data.segments.filter((s) => !q || s.text.toLowerCase().includes(q));
  if (!rows.length) return html`<p class="muted">No segments match.</p>`;
  return html`<div class="table-wrap"><table><thead><tr><th style="width:90px">Time</th><th style="width:140px">Speaker</th><th>Text</th><th style="width:70px">Conf.</th></tr></thead>
    <tbody>${rows.map((s) => html`<tr class="seg-row" data-seg="${s.segment_id}">
      <td><button class="ts mono" data-seek="${s.start_time}">${fmtTs(s.start_time)}</button><div class="small muted mono">${s.segment_id}</div></td>
      <td><select name="speaker">${ids.map((id) => html`<option ${id === s.speaker_id ? 'selected' : ''}>${id}</option>`)}</select></td>
      <td><textarea name="text" rows="2">${s.text}</textarea></td>
      <td class="small ${s.confidence != null && s.confidence < 0.6 ? '' : 'muted'}" style="${s.confidence != null && s.confidence < 0.6 ? 'color:var(--amber)' : ''}">${s.confidence != null ? s.confidence.toFixed(2) : '–'}</td>
    </tr>`)}</tbody></table></div>
    <div class="row" style="margin-top:12px"><input name="note" placeholder="Note for this correction (optional)" style="max-width:420px">
    <button class="btn primary" data-act="save-corrections">${icon('save')} Save corrections</button>
    <span class="small muted">Saved as a new version. The original speech-to-text output is never overwritten.</span></div>`;
}

/**
 * opts: { ctx, meetingId, base, confirmSpeakers, showVersions }
 * `base` is the latest transcript (GET /meetings/{id}/transcript).
 */
export function mountTranscript(el, opts) {
  const { ctx, meetingId, base, confirmSpeakers = true, showVersions = true } = opts;
  const st = state[meetingId] ||= { mode: 'read', query: '', version: null };
  let data = base;
  const colors = speakerColors(base.speakers, base.segments);
  const latest = base.versions[base.versions.length - 1].version;
  const media = mediaUrl(meetingId);

  el.innerHTML = html`<div class="stack">
    ${media ? html`<div class="card flat" style="padding:12px"><audio controls preload="metadata" src="${media}"></audio></div>` : ''}
    ${speakersCard(base, colors, confirmSpeakers)}
    <div class="card">
      <div class="card-head">
        <div class="seg" role="tablist"><button data-mode="read" class="${st.mode === 'read' ? 'on' : ''}">Read</button>
          <button data-mode="edit" class="${st.mode === 'edit' ? 'on' : ''}">${icon('edit')} Correct</button></div>
        <div class="row grow" style="justify-content:flex-end">
          ${showVersions && base.versions.length > 1 ? html`<select name="version" style="width:auto" aria-label="Transcript version">${[...base.versions].reverse().map((v) => html`
            <option value="${v.version}" ${(st.version || latest) === v.version ? 'selected' : ''}>v${v.version} · ${v.kind} · ${v.created_by}</option>`)}</select>` : ''}
          <label class="search" style="width:260px">${icon('search')}<input name="q" placeholder="Search the transcript" value="${st.query}"></label>
        </div>
      </div>
      <div class="tx-body"></div>
    </div></div>`.toString();

  const body = $('.tx-body', el);
  const names = () => speakerNames(data.speakers);
  const paint = () => {
    if (st.mode === 'edit') {
      body.innerHTML = (data.version.version !== latest
        ? html`<p class="muted small" style="margin-bottom:10px">You are viewing an older version. Corrections always build on the latest version.</p>${editorHtml(base, st.query)}`
        : editorHtml(base, st.query)).toString();
    } else body.innerHTML = turnsHtml(data.segments, names(), colors, st.query).toString();
  };
  const loadVersion = async () => {
    if (!st.version || st.version === latest) { data = base; paint(); return; }
    try { data = await api.get(`/meetings/${meetingId}/transcript`, { version: st.version }); } catch { data = base; }
    paint();
  };
  loadVersion();

  on(el, 'click', '[data-mode]', (e, b) => { st.mode = b.dataset.mode; $$('[data-mode]', el).forEach((x) => x.classList.toggle('on', x === b)); paint(); });
  on(el, 'input', 'input[name=q]', (e, inp) => { st.query = inp.value; paint(); });
  on(el, 'change', 'select[name=version]', (e, s) => { st.version = Number(s.value); loadVersion(); });
  on(el, 'click', '[data-seek]', (e, b) => {
    const audio = $('audio', el);
    if (audio) { audio.currentTime = Number(b.dataset.seek); audio.play().catch(() => {}); }
  });
  on(el, 'click', '[data-act=save-speakers]', async () => {
    const rows = $$('tr[data-speaker]', el).map((tr) => {
      const name = $('[name=name]', tr).value.trim() || null;
      return {
        speaker_id: tr.dataset.speaker, participant_name: name,
        display_name: confirmSpeakers ? ($('[name=role]', tr).value.trim() || null) : null,
        confirmed: confirmSpeakers ? $('[name=confirmed]', tr).checked : !!name,
      };
    });
    if (await act(api.put(`/meetings/${meetingId}/speakers`, rows), 'Speaker names saved')) ctx.refresh();
  });
  on(el, 'click', '[data-act=save-corrections]', async (e, b) => {
    const orig = Object.fromEntries(base.segments.map((s) => [s.segment_id, s]));
    const edits = $$('tr[data-seg]', el).map((tr) => {
      const o = orig[tr.dataset.seg]; const ed = { segment_id: o.segment_id };
      const text = $('[name=text]', tr).value; const spk = $('[name=speaker]', tr).value;
      if (text.trim() !== o.text.trim()) ed.text = text.trim();
      if (spk !== o.speaker_id) ed.speaker_id = spk;
      return ed;
    }).filter((x) => Object.keys(x).length > 1);
    if (!edits.length) { act(Promise.reject(new Error('Nothing changed yet. Edit a line first.'))); return; }
    b.disabled = true;
    const note = $('[name=note]', el).value.trim() || null;
    if (await act(api.put(`/meetings/${meetingId}/transcript`, { edits, note }), `Saved ${edits.length} correction(s) as a new version`)) {
      st.version = null; ctx.refresh();
    } else b.disabled = false;
  });
}
