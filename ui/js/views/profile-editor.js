import { setKeyDoneHandler } from '../access-dialogs.js'
import { mountApiTools } from '../api-tools.js'
import { api, postJson, putJson } from '../api.js'
import { uiConfirm, uiPrompt } from '../dialogs.js'
import { $, $$, esc } from '../dom.js'
import { pctSim, tag, when } from '../format.js'
import { PROJECT, goProject, push } from '../router.js'
import { confRow, faceRow, ruleGroups } from '../rule-rows.js'
import { PROFILES, isAdminView, loadProfiles, setSelectedProfile } from './profiles.js'
import { dialog, fillRuleOptions, form, mountDefaultRules, resetRuleForm, setForProfileSubmit, syncRuleForm } from './rules.js'

// One project: its keys, rules and settings
export async function openProfile(slug) {
  const admin = isAdminView()
  const base = '/v1/profiles'
  const detail = $('#profile-detail')
  setSelectedProfile(slug)
  if (!PROJECT) $('#tab-profiles').classList.add('is-detail')
  const d = await api(`${base}/${encodeURIComponent(slug)}`)
  const keys = (await api(`${base}/${encodeURIComponent(slug)}/keys`)).items
  const renderKeyRows = (items) => (items.length ? items.map((k) => `<tr>
      <td><code>${esc(k.prefix)}…</code></td>
      <td>${k.label ? esc(k.label) : '<span class="muted">No label</span>'}</td>
      ${admin ? `<td class="muted">${k.created_by ? esc(k.created_by) : '–'}</td>` : ''}
      <td class="muted">${when(k.created_at)}</td>
      <td class="muted">${k.last_used_at ? when(k.last_used_at) : 'never'}</td>
      <td class="end key-actions">
        <button type="button" class="secondary p-key-edit" data-id="${k.id}" data-label="${esc(k.label || '')}">${k.label ? 'Edit label' : 'Add label'}</button>
        <button type="button" class="ghost-danger p-revoke" data-id="${k.id}">Revoke</button>
      </td></tr>`).join('')
    : `<tr><td colspan="${admin ? 6 : 5}" class="muted">No keys yet. Create one to call this project.</td></tr>`)
  const keyRows = renderKeyRows(keys)
  const canEdit = admin && !d.is_default
  const mayEdit = canEdit || (!admin && !d.is_default && PROFILES.some((p) => p.slug === slug))
  const readOnly = ''
  const own = d.is_default ? '<div id="default-rules-mount"></div>' : `
    <div class="card set-card"><div class="set-head"><div><h2>Confidence bars</h2><p class="muted">An engine that is less sure than the bar sends the check to review.${readOnly}</p></div></div>
      ${Object.entries(d.confidence).map(([m, c]) => confRow(m, c, mayEdit)).join('')}</div>
    <div class="card set-card"><div class="set-head"><div><h2>Face matching</h2><p class="muted">How alike two photos must be, as a match %. 80% is the usual same-person line.${readOnly}</p></div></div>
      ${Object.entries(d.face).map(([n, f]) => faceRow(n, f, mayEdit)).join('')}</div>
    <div class="card set-card"><div class="set-head"><div><h2>Rules</h2><p class="muted">Switch a rule on or off for this project, or change its value (for example the minimum age).${readOnly}</p></div>
      <button type="button" id="p-rule-new">+ Add a rule</button></div>
      ${ruleGroups(d.rules, mayEdit, true)}
      <p class="muted small">A rule added here applies to this project only.</p></div>
    <div class="card set-card"><div class="set-head"><div><h2>Documents and extras</h2>${mayEdit ? '' : '<p class="muted">Only an owner can change these.</p>'}</div></div>
      <div class="set-row set-row-top"><div class="set-label"><label>Accepted document types</label><div class="muted small">None ticked = every type.</div></div>
        <div class="set-input doc-type-grid" id="p-doctypes">${d.doc_types.all.map((t) => `<label class="doc-pill"><input type="checkbox" value="${t}" ${d.doc_types.allowed.includes(t) ? 'checked' : ''} ${mayEdit ? '' : 'disabled'} /> ${tag(t)}</label>`).join('')}</div></div>
      <div class="set-row"><div class="set-label"><label for="p-ocr">Text reader (second reader)</label><div class="muted small">Default: ${d.ocr_enabled.default ? 'on' : 'off'}</div></div>
        <div class="set-input"><select id="p-ocr" ${mayEdit ? '' : 'disabled'}><option value="default">Use the default</option><option value="on" ${d.ocr_enabled.overridden && d.ocr_enabled.value ? 'selected' : ''}>On</option><option value="off" ${d.ocr_enabled.overridden && !d.ocr_enabled.value ? 'selected' : ''}>Off</option></select></div></div>
      ${!mayEdit ? '' : `<div class="set-row"><div class="set-label"><label for="p-secret">Callback secret</label><div class="muted small">Signs this project's callbacks. ${d.callback_secret_set ? 'One is set.' : 'None: the main secret is used.'} It is never shown.</div></div>
        <div class="set-input secret-wrap"><input type="password" id="p-secret" autocomplete="new-password" placeholder="${d.callback_secret_set ? 'unchanged' : 'optional'}" />
        ${d.callback_secret_set ? '<label class="check secret-clear"><input type="checkbox" id="p-secret-clear" /> Remove it</label>' : ''}</div></div>`}</div>
    ${mayEdit ? `<div class="profile-actions-bar">
      ${canEdit ? `<button type="button" class="ghost-danger" id="p-delete">Delete project</button>` : ''}
      <span id="p-msg" class="muted"></span><button type="button" id="p-save">Save changes</button></div>` : ''}`
  const quickSave = !d.is_default && admin
    ? `<div class="set-card-foot"><span class="p-save-msg muted small"></span><button type="button" class="p-save-trigger">Save project</button></div>` : ''
  const keysCard = `<div class="card set-card" id="p-keys-card">
      <div class="set-head">
        <div><h2>API keys</h2><p class="muted small">Send a key as the <code>X-API-Key</code> header: the key decides the project, and it can only see that project's checks and customers.</p></div>
        <button type="button" id="p-key-new">+ Create key</button>
      </div>
      <div class="table-shell"><table id="p-keys-table"><thead><tr><th>Key</th><th>Label</th>${admin ? '<th>Created by</th>' : ''}<th>Created</th><th>Last used</th><th class="end"></th></tr></thead><tbody>${keyRows}</tbody></table></div>
    </div>`
  const backBar = PROJECT ? '' : `<div class="detail-nav"><button type="button" class="secondary" id="p-back">← Back to Rules & API</button></div>`
  detail.innerHTML = `
    ${backBar}
    <div class="card set-card"><div class="set-head"><div><h2>${esc(d.name)} <code class="slug">${esc(d.slug)}</code></h2></div>${PROJECT ? '' : '<button type="button" class="secondary" id="p-open">Open workspace</button>'}</div>
      ${d.is_default ? '' : `<div class="set-row"><div class="set-label"><label for="p-name">Name</label></div><div class="set-input">${admin ? `<input id="p-name" value="${esc(d.name)}" />` : `<span>${esc(d.name)}</span>`}</div></div>`}
      ${quickSave}
    </div>
    ${keysCard}
    <div class="p-own">${PROJECT ? '<div class="page-head"><div><h1>Rules</h1><p>Verify applies these in this project.</p></div></div>' : ''}${own}</div>`
  $('#p-back')?.addEventListener('click', () => {
    push('/profiles')
    scrollTo(0, 0)
    loadProfiles()
  })
  $('#p-open')?.addEventListener('click', () => goProject(slug))
  const bindKeyButtons = () => {
    $$('.p-key-edit').forEach((b) => b.addEventListener('click', async () => {
      const next = await uiPrompt({ title: 'API key label', label: 'Label', value: b.dataset.label, placeholder: 'e.g. production', okText: 'Save', required: false })
      if (next === null) return
      await api(`/v1/profiles/${encodeURIComponent(slug)}/keys/${b.dataset.id}`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ label: next }),
      })
      await refreshKeys()
    }))
    $$('.p-revoke').forEach((b) => b.addEventListener('click', async () => {
      if (!await uiConfirm('Revoke this key? Anything using it stops working.', { title: 'Revoke API key', okText: 'Revoke key', danger: true })) return
      await api(`/v1/profiles/${encodeURIComponent(slug)}/keys/${b.dataset.id}`, { method: 'DELETE' })
      await loadProfiles()
      await refreshKeys()
    }))
  }
  const refreshKeys = async () => {
    const tbody = $('#p-keys-table tbody')
    if (!tbody) return
    const items = (await api(`${base}/${encodeURIComponent(slug)}/keys`)).items
    tbody.innerHTML = renderKeyRows(items)
    bindKeyButtons()
  }
  bindKeyButtons()
  $('#p-key-new')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget
    btn.disabled = true
    try {
      const k = await postJson(`/v1/profiles/${encodeURIComponent(slug)}/keys`, { label: null })
      await loadProfiles()
      await refreshKeys()
      $('#key-modal-secret').textContent = k.key
      $('#key-modal-copy').textContent = 'Copy'
      $('#key-modal-label').value = ''
      $('#key-modal-msg').textContent = ''
      $('#key-modal-done').textContent = 'Done'
      setKeyDoneHandler(async (label) => {
        if (!label) return
        await api(`/v1/profiles/${encodeURIComponent(slug)}/keys/${k.id}`, {
          method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ label }),
        })
        await refreshKeys()
      })
      $('#key-dialog').showModal()
      $('#key-modal-label').focus()
    } finally { btn.disabled = false }
  })
  mountApiTools(detail, slug)
  if (d.is_default) { mountDefaultRules($('#default-rules-mount', detail)); return }
  $$('[data-p-rule-del]').forEach((b) => b.addEventListener('click', async () => {
    if (!await uiConfirm('Remove this project rule?', { title: 'Remove rule', okText: 'Remove', danger: true })) return
    await api(`/v1/profiles/${encodeURIComponent(slug)}/rules/${b.dataset.pRuleDel}`, { method: 'DELETE' })
    await loadProfiles()
    openProfile(slug)
  }))
  $('#p-rule-new')?.addEventListener('click', async () => {
    const options = await api('/v1/profiles/rule-options')
    fillRuleOptions(options)
    resetRuleForm()
    setForProfileSubmit(async (ruleBody) => {
      await postJson(`/v1/profiles/${encodeURIComponent(slug)}/rules`, ruleBody)
      await loadProfiles()
      openProfile(slug)
    })
    form().kind.value = 'field'
    form().kind.disabled = false
    $('#rule-form-title').textContent = `Add a rule for ${d.name}`
    syncRuleForm()
    dialog().showModal()
  })
  if (!mayEdit) return
  $$('[data-conf] .p-mode, [data-face] .p-mode').forEach((s) => s.addEventListener('change', () => {
    $('.p-val', s.closest('.set-row')).disabled = s.value !== 'own'
  }))
  const collect = () => {
    const ov = {}
    const conf = {}
    $$('[data-conf]').forEach((row) => {
      const mode = $('.p-mode', row).value
      if (mode === 'own') conf[row.dataset.conf] = Number($('.p-val', row).value)
      if (mode === 'off') conf[row.dataset.conf] = false
    })
    if (Object.keys(conf).length) ov.confidence = conf
    const face = {}
    $$('[data-face]').forEach((row) => {
      if ($('.p-mode', row).value !== 'own') return
      const el = $('.p-val', row), name = row.dataset.face
      // an untouched box keeps the exact stored number, so rounding never moves it
      face[name] = el.value === el.dataset.shown ? Number(el.dataset.stored) : name === 'large_age_gap_years' ? Number(el.value) : pctSim(el.value)
    })
    if (Object.keys(face).length) ov.face = face
    const rules = {}
    $$('[data-rule]').forEach((row) => {
      const c = {}
      const en = $('.p-enabled', row).value
      if (en !== 'default') c.enabled = en === 'on'
      const pat = $('.p-pattern', row)
      if (pat && pat.value.trim() !== row.dataset.defaultPattern) c.pattern = pat.value.trim()
      const sev = $('.p-severity', row)?.value
      if (sev && sev !== row.dataset.defaultSeverity) c.severity = sev
      if (Object.keys(c).length) rules[row.dataset.rule] = c
    })
    if (Object.keys(rules).length) ov.rules = rules
    const types = $$('#p-doctypes input:checked').map((i) => i.value)
    if (types.length) ov.doc_types = types
    const ocr = $('#p-ocr').value
    if (ocr !== 'default') ov.ocr_enabled = ocr === 'on'
    if ($('#p-secret')?.value) ov.callback_secret = $('#p-secret').value
    if ($('#p-secret-clear')?.checked) ov.callback_secret = ''
    return ov
  }
  const save = async (ov) => {
    const payload = { overrides: ov, ...(admin && { name: $('#p-name').value }) }
    await putJson(`${base}/${slug}`, payload)
    await loadProfiles()
    openProfile(slug)
  }
  const runSave = async () => {
    try {
      await save(collect())
      const freshDetail = $('#profile-detail')
      for (const m of [$('#p-msg', freshDetail), $('.p-save-msg', freshDetail)].filter(Boolean)) {
        m.className = 'ok p-save-msg'
        m.textContent = 'Saved'
        setTimeout(() => { if (m.isConnected) { m.textContent = ''; m.className = 'muted small p-save-msg' } }, 2500)
      }
    } catch (err) {
      for (const m of [$('#p-msg', detail), $('.p-save-msg', detail)].filter(Boolean)) {
        m.className = 'err p-save-msg'
        m.textContent = err.message
      }
    }
  }
  $('#p-save')?.addEventListener('click', runSave)
  $('.p-save-trigger', detail)?.addEventListener('click', runSave)
  $('#p-delete')?.addEventListener('click', async () => {
    if (!await uiConfirm(`Delete the project "${d.name}" and its keys?`, { title: `Delete project`, okText: `Delete project`, danger: true })) return
    // checks and their images go too, so the name has to be typed
    const checks = PROFILES.find((p) => p.slug === slug)?.checks || 0
    if (checks && await uiPrompt({ title: 'Delete the checks too?', label: `${checks} check(s) of this project and their images will be deleted for good. Type ${d.name} to confirm.`, okText: 'Delete everything' }) !== d.name) return
    try {
      await api(`${base}/${slug}${checks ? '?with_checks=true' : ''}`, { method: 'DELETE' })
      push('/profiles')
      scrollTo(0, 0)
      await loadProfiles()
    }
    catch (err) { $('#p-msg').className = 'err'; $('#p-msg').textContent = err.message }
  })
}
