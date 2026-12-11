import { api, postJson } from '../api.js'
import { uiAlert, uiConfirm } from '../dialogs.js'
import { $, $$, esc } from '../dom.js'
import { generic, tag, typeName, typeOption } from '../format.js'
import { DOC_TYPES } from '../health.js'
import { SEV } from '../result.js'
import { isAdminView } from './profiles.js'

// ── Rules tab ───────────────────────────────────────────────────────────
let RULE_OPTS = null
let EDITING = null
export const form = () => $('#rule-form')
export function syncRuleForm() {
  const field = form().kind.value === 'field'
  $$('.field-only').forEach((el) => { el.hidden = !field })
  $('#rule-text-label').textContent = field ? 'Message shown when the test fails' : 'Instruction'
  const op = RULE_OPTS?.ops[form().op.value]
  $('#rule-op-help').textContent = field && op ? op.help : ''
  form().pattern.disabled = !op?.needs_value
}

let FOR_PROFILE_SUBMIT = null // set while adding a rule directly to a project
export function setForProfileSubmit(value) { FOR_PROFILE_SUBMIT = value }

export function resetRuleForm() {
  EDITING = null
  FOR_PROFILE_SUBMIT = null
  form().reset()
  form().kind.disabled = false
  $('#rule-form-title').textContent = 'Add a rule'
  $('#rule-save').textContent = 'Add rule'
  $('#rule-msg').textContent = ''
  syncRuleForm()
}
// The form is a popup: open it to add or edit, close it when done
export const dialog = () => $('#rule-dialog')
function newRule() { resetRuleForm(); dialog().showModal() }
function editRule(r) {
  EDITING = r
  const f = form()
  f.kind.value = r.kind; f.kind.disabled = true
  f.name.value = r.name; f.doc_type.value = r.doc_type || ''; f.text.value = r.text
  f.field.value = r.field || ''; f.op.value = r.op || 'required'; f.pattern.value = r.pattern || ''; f.severity.value = r.severity
  $('#rule-form-title').textContent = `Edit: ${r.name}`
  $('#rule-save').textContent = 'Save changes'
  $('#rule-msg').textContent = ''
  syncRuleForm()
  dialog().showModal()
}
async function loadConfidence() {
  try {
    const { items } = await api('/v1/rules/confidence')
    $('#confidence-list').innerHTML = `<table><tr><th>On</th><th>Module</th><th>Minimum %</th><th></th></tr>${items.map((i) => `<tr>
      <td><input type="checkbox" data-c-on="${i.module}" ${i.enabled ? 'checked' : ''} /></td><td>${esc(i.label)}</td>
      <td><input type="number" min="0" max="100" step="1" value="${i.min_confidence}" data-c-min="${i.module}" style="width:80px" /></td>
      <td><button class="secondary" data-c-save="${i.module}">Save</button> <span class="muted" data-c-msg="${i.module}"></span></td></tr>`).join('')}</table>`
    $$('#confidence-list [data-c-save]').forEach((b) => b.addEventListener('click', async () => {
      const m = b.dataset.cSave
      const msg = $(`[data-c-msg="${m}"]`)
      try {
        await api(`/v1/rules/confidence/${m}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ min_confidence: +$(`[data-c-min="${m}"]`).value, enabled: $(`[data-c-on="${m}"]`).checked, updated_by: $('#reviewer-name').value || null }) })
        msg.textContent = 'Saved.'
      } catch (err) { msg.textContent = err.message }
    }))
  } catch (err) { $('#confidence-list').innerHTML = `<p class="err">${esc(err.message)}</p>` }
}
export function fillRuleOptions(options) {
  RULE_OPTS = options
  const known = ['citizenship', 'national_id', 'drivers_license']
  $('#rule-doc-type').innerHTML = '<option value="">All documents</option>' +
    [...known.map((d) => [d, `${typeName(d)} (front and back)`]), ...options.doc_types.map((d) => [d, typeName(d)])]
      .map(([v, l]) => `<option value="${v}">${l}</option>`).join('')
  $('#rule-op').innerHTML = Object.keys(options.ops).map((o) => `<option value="${o}">${o}</option>`).join('')
  $('#rule-fields').innerHTML = ['*', ...options.fields].map((f) => `<option value="${f}">`).join('')
}
async function loadRules() {
  loadConfidence()
  try {
    const { items, options } = await api('/v1/rules')
    RULE_OPTS = options
    fillRuleOptions(options)
    const sevBadge = (s) => `<span class="badge b-${SEV[s]}">${s}</span>`
    const row = (r) => `<tr class="${r.enabled ? '' : 'muted'}">
      <td><input type="checkbox" data-toggle="${r.id}" ${r.enabled ? 'checked' : ''} title="On / off" /></td>
      <td><b>${esc(r.name)}</b>${r.builtin ? ' <span class="badge b-reviewed">default</span>' : ''}</td>
      <td>${tag(r.doc_type)}</td>
      <td>${r.kind === 'prompt' ? esc(r.text)
        : `<code>${esc(r.field)}</code> · ${esc(r.op)}${r.pattern ? ` <code>${esc(r.pattern)}</code>` : ''}<br><span class="muted">${esc(r.text)}</span>`}</td>
      <td>${r.kind === 'field' ? sevBadge(r.severity)
        : '<span class="badge b-fake" title="The AI reader is told to answer fake and name the rule">marks as fake</span>'}</td>
      <td><button class="secondary" data-edit="${r.id}">Edit</button>${r.builtin ? '' : ` <button class="danger" data-del="${r.id}">Delete</button>`}</td></tr>`
    const tablePrompt = () => `<p class="muted warn-note">Instructions are <b>off by default</b>: with the small AI reader, a block of
      instructions can make it misread the card (it may invent values). Turn them on one at a time and compare the results. The field tests below
      are done in code and are reliable.</p>` + table('Text-based instructions', 'prompt')
    const table = (title, kind) => {
      const rows = items.filter((r) => r.kind === kind)
      return `<div class="card"><h2>${title}</h2>${rows.length
        ? `<table><tr><th>On</th><th>Name</th><th>Applies to</th><th>${kind === 'prompt' ? 'Instruction' : 'Test'}</th><th>If it fails</th><th></th></tr>${rows.map(row).join('')}</table>`
        : '<p class="muted">None yet.</p>'}</div>`
    }
    $('#rules-list').innerHTML = tablePrompt() + table('Field tests', 'field')
    $$('#rules-list [data-toggle]').forEach((c) => c.addEventListener('change', async () => {
      try { await api(`/v1/rules/${c.dataset.toggle}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled: c.checked }) }) } catch (err) { await uiAlert(err.message, { title: 'Could not update rule' }) }
      loadRules()
    }))
    $$('#rules-list [data-edit]').forEach((b) => b.addEventListener('click', () => editRule(items.find((r) => r.id === b.dataset.edit))))
    $$('#rules-list [data-del]').forEach((b) => b.addEventListener('click', async () => {
      if (!await uiConfirm('Delete this rule?', { title: 'Delete rule', okText: 'Delete rule', danger: true })) return
      try { await api(`/v1/rules/${b.dataset.del}`, { method: 'DELETE' }); loadRules() } catch (err) { await uiAlert(err.message, { title: 'Could not delete rule' }) }
    }))
    syncRuleForm()
  } catch (err) { $('#rules-list').innerHTML = `<p class="err">${esc(err.message)}</p>` }
}
form().kind.addEventListener('change', syncRuleForm)
form().op.addEventListener('change', syncRuleForm)
$('#rule-cancel').addEventListener('click', () => dialog().close())
dialog().addEventListener('close', resetRuleForm)
// a click on the dimmed backdrop closes it too
dialog().addEventListener('click', (e) => { if (e.target === dialog()) dialog().close() })
form().addEventListener('submit', async (e) => {
  e.preventDefault()
  const f = form()
  const body = { name: f.name.value, doc_type: f.doc_type.value || null, text: f.text.value }
  if (f.kind.value === 'field') Object.assign(body, { field: f.field.value, op: f.op.value, pattern: f.pattern.value || null, severity: f.severity.value })
  const msg = $('#rule-msg')
  const fromProfile = Boolean(FOR_PROFILE_SUBMIT)
  try {
    if (EDITING) await api(`/v1/rules/${EDITING.id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    else if (FOR_PROFILE_SUBMIT) {
      await FOR_PROFILE_SUBMIT({ ...body, kind: f.kind.value, created_by: $('#reviewer-name').value || null })
    } else {
      await postJson('/v1/rules', { ...body, kind: f.kind.value, enabled: true, created_by: $('#reviewer-name').value || null })
    }
    dialog().close()
    if (!fromProfile && isAdminView() && $('#rules-list')) loadRules()
  } catch (err) { msg.textContent = err.message }
})
export function mountDefaultRules(container) {
  if (!container) return
  const docOpts = '<option value="">Any</option>' + DOC_TYPES.map((d) => typeOption(d)).join('')
  container.innerHTML = `
    <p class="muted">These are the platform defaults. Every project follows them unless it overrides. Engine connections and system limits live in <b>Settings</b>.</p>
    <div class="card">
      <h2>Confidence needed to trust a "real" answer</h2>
      <p class="muted">If an engine says real but is less sure than this percentage, the check is not called likely real: it goes to staff review.</p>
      <div id="confidence-list"></div>
    </div>
    <div class="row-form" style="margin-bottom:16px"><button type="button" id="rule-new">+ Add a rule</button> <button type="button" class="secondary" id="rules-reset">Restore default rules</button><span id="rules-reset-msg" class="muted"></span></div>
    <div id="rules-list"></div>
    <div class="grid2">
      <div class="card">
        <h2>Try the field tests</h2>
        <p class="muted">Type values as they would be read from the document (JSON). Nothing is saved.</p>
        <textarea id="try-fields" rows="5">{"full_name_en": "Prabin Bhattarai", "other_numbers": ["01-000000000 (0000000000)"]}</textarea>
        <div class="row-form" style="margin-top:10px"><label>Document <select id="try-doc-type" class="doc-types">${docOpts}</select></label><button type="button" id="try-run">Run</button></div>
        <div id="try-out"></div>
      </div>
      <div class="card">
        <h2>What the AI reader is asked</h2>
        <div class="row-form"><label>Document <select id="preview-doc-type" class="doc-types">${docOpts}</select></label><button type="button" id="preview-run" class="secondary">Show</button></div>
        <pre id="preview-out" class="qr-text"></pre>
      </div>
    </div>`
  $('#rule-new', container).addEventListener('click', newRule)
  $('#rules-reset', container).addEventListener('click', async () => {
    if (!await uiConfirm('Put every default rule back as shipped? Your own rules are not changed.', { title: 'Restore default rules', okText: 'Restore defaults' })) return
    try { const r = await api('/v1/rules/reset-defaults', { method: 'POST' }); $('#rules-reset-msg', container).textContent = ` ${r.reset} defaults restored.`; loadRules() } catch (err) { $('#rules-reset-msg', container).textContent = err.message }
  })
  $('#try-run', container).addEventListener('click', async () => {
    const out = $('#try-out', container)
    try {
      const { issues } = await postJson('/v1/rules/try', { doc_type: $('#try-doc-type', container).value || null, fields: JSON.parse($('#try-fields', container).value) })
      out.innerHTML = issues.length
        ? `<ul>${issues.map((i) => `<li><span class="badge b-${SEV[i.severity]}">${i.severity}</span> ${esc(generic(i.detail))}</li>`).join('')}</ul>`
        : '<p><span class="badge b-real">pass</span> No field test failed.</p>'
    } catch (err) { out.innerHTML = `<p class="err">${esc(err.message)}</p>` }
  })
  $('#preview-run', container).addEventListener('click', async () => {
    try {
      const q = $('#preview-doc-type', container).value
      $('#preview-out', container).textContent = (await api(`/v1/rules/prompt-preview${q ? `?doc_type=${q}` : ''}`)).prompt
    } catch (err) { $('#preview-out', container).textContent = err.message }
  })
  loadRules()
}
