import { api, postJson, putJson } from '../api.js'
import { uiConfirm } from '../dialogs.js'
import { $, $$, esc } from '../dom.js'
import { SIM_SETTINGS, pctSim, simPct, suffixed } from '../format.js'
import { pollHealth } from '../health.js'

// ── Settings tab ────────────────────────────────────────────────────────
// Rarely changed options go under "Advanced" in their card
const ADVANCED = new Set(['docshield_auth_header', 'docshield_auth_scheme', 'docshield_temperature', 'docshield_structured', 'docshield_probe_seconds',
  'ocr_timeout', 'ocr_structured', 'face_match_threshold', 'face_match_threshold_aged', 'face_different_threshold'])
const GROUPS = {
  'Text and content check': { blurb: 'Reads the document and judges it. Runs on an OpenAI-compatible server such as LM Studio.', test: '/v1/settings/test-docshield', toggle: 'docshield_enabled' },
  'Text reader (second reader / OCR)': { blurb: 'A second vision model (for example a Qwen VL) that only reads the text. Compared with the text check field by field.', test: '/v1/settings/test-ocr', toggle: 'ocr_enabled' },
  'Image forgery check': { blurb: 'Image models that look for editing and tampering. Runs on this server.', toggle: 'docuguard_enabled' },
  'Photo check (faces)': { blurb: 'Finds the holder\'s photo and compares photos across a customer\'s documents.', toggle: 'face_enabled' },
  'Limits and old data': { blurb: 'How fast one account may send checks, and how long they are kept.' },
  Email: { blurb: 'Confirms new addresses and resets forgotten passwords. Save, then send yourself a test.', test: '/v1/settings/test-email' },
  Other: { blurb: 'Uploads, duplicate detection and when a trained model goes live.' },
  'Selfie check': { title: 'Anti-spoofing', blurb: 'Tells a live person from a photo or a screen. When off, every selfie goes to review.', toggle: 'liveness_enabled' },
}
// All setup is one page, in categories. A group not named here falls under System
const CATEGORIES = { 'ID check': ['Text and content check', 'Text reader (second reader / OCR)', 'Image forgery check', 'Photo check (faces)'], Selfie: ['Selfie check'] }
function settingField(i) {
  const id = `set-${i.key}`
  const b = { 'data-orig': i.type === 'secret' ? '' : String(i.value) }
  const attrs = (o) => Object.entries(o).map(([k, v]) => `${k}="${esc(v)}"`).join(' ')
  let input
  if (i.type === 'choice') {
    input = `<select id="${id}" name="${i.key}" ${attrs(b)}>${i.options.map((o) => `<option value="${o}" ${i.value === o ? 'selected' : ''}>${o === 'docshield' ? 'text check' : o}</option>`).join('')}</select>`
  } else if (i.type === 'bool') {
    input = `<label class="switch"><input type="checkbox" id="${id}" name="${i.key}" ${i.value ? 'checked' : ''} data-orig="${i.value}" /><span class="slider"></span></label>`
  } else if (i.type === 'secret') {
    input = `<span class="secret"><input id="${id}" name="${i.key}" type="password" autocomplete="new-password" data-orig="" placeholder="${i.is_set ? '•••••••• saved. Type to replace' : 'not set'}" />
      <button type="button" class="ghost" data-peek="${id}" title="Show what you typed">Show</button></span>`
  } else {
    if (SIM_SETTINGS.includes(i.key)) {
      const shown = simPct(i.value)
      input = suffixed(`<input id="${id}" name="${i.key}" type="number" min="0" max="100" step="any" value="${shown}" data-orig="${shown}" data-stored="${i.value}" data-sim />`)
    } else {
    const num = ['int', 'float'].includes(i.type)
    input = `<input id="${id}" name="${i.key}" ${num ? 'type="number" step="any"' : ''} value="${esc(i.value)}" ${attrs(b)} />`
    }
  }
  const src = i.from_web
    ? `<span class="badge b-reviewed">saved</span> <a href="#" data-reset="${i.key}" title="Restore the default value">Reset</a>`
    : ''
  return `<div class="set-row">
    <div class="set-label"><label for="${id}">${esc(i.label)}</label>${i.help ? `<div class="muted small">${esc(i.help)}</div>` : ''}</div>
    <div class="set-input">${input}</div>
    <div class="set-src">${src}</div></div>`
}
function settingsGroup(name, items) {
  const g = GROUPS[name] || { blurb: '' }
  const main = items.filter((i) => !ADVANCED.has(i.key) && i.key !== g.toggle)
  const adv = items.filter((i) => ADVANCED.has(i.key))
  const toggle = items.find((i) => i.key === g.toggle)
  return `<section class="card set-card" data-group="${esc(name)}">
    <div class="set-head">
      <div><h2>${esc(g.title || name)}</h2><p class="muted">${esc(g.blurb)}</p></div>
      ${toggle ? `<div class="set-switch"><span class="muted">${toggle.value ? 'In use' : 'Off'}</span>${settingField({ ...toggle, label: '', help: '' }).match(/<label class="switch">[\s\S]*?<\/label>/)[0]}</div>` : ''}
    </div>
    ${main.map(settingField).join('')}
    ${adv.length ? `<details class="set-adv"><summary>Advanced (${adv.length})</summary>${adv.map(settingField).join('')}</details>` : ''}
    ${g.test ? `<div class="set-test"><button type="button" class="secondary" data-test="${g.test}">Test the connection</button><span class="muted" data-test-out></span>
      <span class="muted small">Save first to test new values.</span></div>` : ''}
  </section>`
}
function markDirty() {
  const form = $('#settings-form')
  const changed = $$('#settings-form [name]').filter((el) => (el.type === 'checkbox' ? String(el.checked) !== el.dataset.orig : el.value !== (el.dataset.orig ?? el.value)))
  $('#set-save').disabled = changed.length === 0
  $$('#settings-form .set-switch').forEach((w) => { w.querySelector('.muted').textContent = w.querySelector('input').checked ? 'In use' : 'Off' })
  $('#set-state').textContent = changed.length ? `${changed.length} unsaved change${changed.length > 1 ? 's' : ''}` : 'All changes saved'
  form.classList.toggle('dirty', changed.length > 0)
}
const fmtBytes = (n) => (n > 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n > 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.round(n / 1e3)} KB`)
async function loadDanger() {
  try {
    const s = await api('/v1/data/summary')
    $('#danger-summary').innerHTML = `Right now: <b>${s.checks}</b> checks for <b>${s.customers}</b> customers, <b>${s.training_samples}</b> training samples, <b>${s.trained_models}</b> trained models, <b>${s.files}</b> files (${fmtBytes(s.bytes)}).`
  } catch (err) { $('#danger-summary').textContent = err.message }
}
$('#danger-confirm').addEventListener('input', () => { $('#danger-go').disabled = $('#danger-confirm').value !== 'DELETE ALL DATA' })
$('#danger-go').addEventListener('click', async () => {
  const msg = $('#danger-msg')
  if (!await uiConfirm('Delete ALL data? This cannot be undone.', { title: 'Delete all data', okText: 'Delete all data', danger: true })) return
  try {
    const r = await postJson('/v1/data/reset', { confirm: $('#danger-confirm').value, include_config: $('#danger-config').checked })
    msg.textContent = `Done: ${r.deleted.checks} checks, ${r.deleted.training_samples} samples, ${r.deleted.trained_models} trained models and ${r.files_removed} files deleted${r.config_reset ? '; rules and settings reset' : ''}.`
    $('#danger-confirm').value = ''; $('#danger-go').disabled = true
    loadDanger(); pollHealth(); if (r.config_reset) loadSettings()
  } catch (err) { msg.textContent = err.message }
})
export async function loadSettings(note = '') {
  loadDanger()
  const form = $('#settings-form')
  try {
    const { items } = await api('/v1/settings')
    const names = [...new Set(items.map((i) => i.group))]
    const cards = (list) => list.filter((g) => names.includes(g)).map((g) => settingsGroup(g, items.filter((i) => i.group === g))).join('')
    const rest = names.filter((g) => !Object.values(CATEGORIES).flat().includes(g))
    form.innerHTML = `<h2 class="set-cat" id="cat-id">ID check</h2>${cards(CATEGORIES['ID check'])}
      <h2 class="set-cat" id="cat-selfie">Selfie</h2>${cards(CATEGORIES.Selfie)}
      <h2 class="set-cat" id="cat-system">System</h2>${cards(rest)}` +
      `<div class="set-bar"><span id="set-state" class="muted"></span><span id="set-msg" class="muted">${esc(note)}</span>
       <button type="button" class="secondary" id="set-discard">Discard</button><button type="submit" id="set-save" disabled>Save settings</button></div>`
    form.addEventListener('input', markDirty)
    form.addEventListener('change', markDirty)
    $('#set-discard').addEventListener('click', () => loadSettings())
    $$('#settings-form [data-peek]').forEach((b) => b.addEventListener('click', () => {
      const el = document.getElementById(b.dataset.peek)
      el.type = el.type === 'password' ? 'text' : 'password'
    }))
    $$('#settings-form [data-reset]').forEach((a) => a.addEventListener('click', async (e) => {
      e.preventDefault()
      try { await api(`/v1/settings/${a.dataset.reset}`, { method: 'DELETE' }); await loadSettings('Reset to default.'); pollHealth() } catch (err) { $('#set-msg').textContent = err.message }
    }))
    $$('#settings-form [data-test]').forEach((btn) => btn.addEventListener('click', async () => {
      const out = btn.parentElement.querySelector('[data-test-out]')
      out.textContent = 'Testing…'
      try {
        const r = await api(btn.dataset.test, { method: 'POST' })
        out.innerHTML = r.ok ? `<span class="badge b-real">working</span> answered in ${r.latency_ms} ms` : `<span class="badge b-fake">failed</span> ${esc(r.error || '')}`
      } catch (err) { out.textContent = err.message }
    }))
    markDirty()
  } catch (err) { form.innerHTML = `<p class="err">${esc(err.message)}</p>` }
}
$$('[data-setcat]').forEach((b) => b.addEventListener('click', () => $(`#${b.dataset.setcat}`)?.scrollIntoView({ behavior: 'smooth' })))
$('#settings-form').addEventListener('submit', async (e) => {
  e.preventDefault()
  const values = {}
  $$('#settings-form [name]').forEach((el) => { values[el.name] = el.type === 'checkbox' ? String(el.checked)
    : !('sim' in el.dataset) || el.value === '' ? el.value
    : el.value === el.dataset.orig ? el.dataset.stored : String(pctSim(el.value)) })
  try {
    const r = await api('/v1/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ values, updated_by: $('#reviewer-name')?.value || null }) })
    await loadSettings(r.changed.length ? `Saved (${r.changed.length} changed).` : 'Nothing changed.')
    pollHealth()
  } catch (err) { $('#set-msg').textContent = err.message }
})
