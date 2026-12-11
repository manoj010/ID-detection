import { api, postJson } from './api.js'
import { uiConfirm } from './dialogs.js'
import { $, $$, esc } from './dom.js'
import { typeOption, when } from './format.js'
import { DOC_TYPES } from './health.js'
import { ME } from './views/sign-in.js'

// ── Shared Decision Box (used by Check and Review) ───────────────────────
export function mountDecisionBox(container, c, { onSaved, onDeleted, savedMsg = '' } = {}) {
  const r = c.review || {}
  const reviewed = r.status === 'reviewed'
  const docType = r.doc_type || c.doc_type || c.rules?.doc_type?.guess || c.docuguard?.judged_as || ''
  const opts = [...new Set([...DOC_TYPES, docType].filter(Boolean))]
    .map((d) => typeOption(d, d === docType)).join('')
  const fraudDefault = reviewed ? (r.fraud_type || '') : (c.docuguard?.fraud_type?.predicted || '')

  const admin = !ME || ME.role === 'superadmin'
  const waiting = r.training_status === 'pending'
  const what = !admin ? 'Your decision is saved on this check. The super admin approves it before it is used for training.'
    : waiting ? 'A user made this decision. Save it (as it is, or corrected) to add the image to the training set.'
      : `Saving adds this image to the training set with your label${r.training_sample_id ? ' (already in the set; saving updates its label)' : ''}.`
  container.innerHTML = `
    <form class="card row-form decision-form">
      <div class="decision-head">
        ${reviewed
          ? `<span class="badge b-${esc(r.label)}">Saved: ${esc(r.label)}</span>
             <span>${esc(r.doc_type || '')}${r.fraud_type ? ' · ' + esc(r.fraud_type) : ''}${r.by ? ' · by ' + esc(r.by) : ''}${r.at ? ' · ' + when(r.at) : ''}</span>`
          : '<span class="badge b-pending">Not reviewed yet</span>'}
        ${savedMsg ? `<span class="ok">${esc(savedMsg)}</span>` : '<span class="decision-feedback"></span>'}
      </div>
      <label>Document type <select name="doc_type">${opts}</select></label>
      <label>Fraud type (fake only) <input name="fraud_type" value="${esc(fraudDefault)}" placeholder="e.g. face_morphing" /></label>
      <label style="flex:1">Note <input name="note" value="${esc(r.note || '')}" placeholder="optional note" /></label>
      <div class="decision-actions">
        <button type="button" class="btn-real" data-label="real">Save as Real</button>
        <button type="button" class="btn-fake" data-label="fake">Save as Fake</button>
        ${admin && waiting ? '<button type="button" class="secondary" data-reject>Do not train on it</button>' : ''}
        ${onDeleted ? '<button type="button" class="ghost-danger" data-delete>Delete</button>' : ''}
      </div>
      <p class="muted" style="width:100%;margin:0">${what}</p>
    </form>`

  const form = $('.decision-form', container)
  const feedback = $('.decision-feedback', form)
  const buttons = $$('button[data-label], button[data-delete]', form)
  const labelButtons = $$('button[data-label]', form)
  const delBtn = $('button[data-delete]', form)
  form.addEventListener('submit', (e) => e.preventDefault())

  labelButtons.forEach((btn) => btn.addEventListener('click', async () => {
    const label = btn.dataset.label
    const fd = new FormData(form)
    const body = {
      label,
      doc_type: fd.get('doc_type'),
      fraud_type: label === 'fake' ? (fd.get('fraud_type') || '').trim() || null : null,
      note: fd.get('note') || null,
      reviewer: $('#reviewer-name')?.value || localStorage.getItem('id-verify-reviewer') || null,
    }
    buttons.forEach((b) => { b.disabled = true })
    if (feedback) { feedback.className = 'decision-feedback muted'; feedback.textContent = 'Saving…' }
    try {
      const updated = await postJson(`/v1/checks/${c.id}/review`, body)
      const msg = `✓ Saved as ${label} (${admin ? 'in training set' : 'waiting for approval'})`
      mountDecisionBox(container, updated, { onSaved, onDeleted, savedMsg: msg })
      await onSaved?.(updated)
    } catch (err) {
      buttons.forEach((b) => { b.disabled = false })
      if (feedback) { feedback.className = 'decision-feedback err'; feedback.textContent = `Save failed: ${err.message}` }
    }
  }))

  $('button[data-reject]', form)?.addEventListener('click', async () => {
    try {
      const updated = await postJson(`/v1/checks/${c.id}/training/reject`, {})
      mountDecisionBox(container, updated, { onSaved, onDeleted, savedMsg: 'Kept out of the training set' })
      await onSaved?.(updated)
    } catch (err) { if (feedback) { feedback.className = 'decision-feedback err'; feedback.textContent = err.message } }
  })

  delBtn?.addEventListener('click', async () => {
    if (!await uiConfirm('Delete this check? Any training sample already saved from it will be kept.', { title: 'Delete check', okText: 'Delete check', danger: true })) return
    buttons.forEach((b) => { b.disabled = true })
    if (feedback) { feedback.className = 'decision-feedback muted'; feedback.textContent = 'Deleting…' }
    try {
      await api(`/v1/checks/${c.id}`, { method: 'DELETE' })
      await onDeleted?.(c)
    } catch (err) {
      buttons.forEach((b) => { b.disabled = false })
      if (feedback) { feedback.className = 'decision-feedback err'; feedback.textContent = `Delete failed: ${err.message}` }
    }
  })
}
