import { api, imgUrl, postJson } from '../api.js'
import { closeDetail, showDetail } from '../detail-window.js'
import { uiConfirm } from '../dialogs.js'
import { $, $$, esc } from '../dom.js'
import { reasonLabel, when } from '../format.js'
import { renderIdentity, renderSelfie } from '../result.js'
import { PROJECT, inProject, push } from '../router.js'
import { SELFIE_VERDICT, livenessBadge } from './selfie.js'

export async function loadSelfieReview() {
  const f = $('#selfie-review-filter').value
  const q = new URLSearchParams({ kind: 'selfie', limit: 100 })
  if (f === 'pending') q.set('review_status', 'pending')
  if (f === 'reviewed') q.set('review_status', 'reviewed')
  if (f === 'flagged') q.set('flagged', 'true')
  if (PROJECT) q.set('profile', PROJECT)
  try {
    const { items, total } = await api(`/v1/checks?${q}`)
    $('#selfie-review-list').innerHTML = items.length ? items.map((c) => `
      <li data-id="${c.id}" tabindex="0">
        <div>${livenessBadge(c)} <span class="badge b-${c.review.status}">${c.review.label ? SELFIE_VERDICT[c.review.label] : c.flagged ? 'needs review' : 'passed'}</span></div>
        <div>${c.external_ref ? esc(c.external_ref) : '–'}</div>
        <div class="muted">${when(c.created_at)}</div>
      </li>`).join('') + `<li class="muted">${total} total</li>` : '<li class="muted">Nothing here.</li>'
    $$('#selfie-review-list li[data-id]').forEach((li) => {
      const open = () => { push(`/selfie-review/${li.dataset.id}`); openSelfieReview(li.dataset.id) }
      li.addEventListener('click', open)
      li.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open() } })
    })
  } catch (err) { $('#selfie-review-list').innerHTML = `<li class="err">${esc(err.message)}</li>` }
}
$('#selfie-review-filter').addEventListener('change', loadSelfieReview)
export async function openSelfieReview(id) {
  const c = await api(`/v1/checks/${id}`)
  const src = await imgUrl(c.image.url)
  const r = c.review
  const box = $('#selfie-review-detail')
  box.innerHTML = `
    <div class="result card">
      <div class="result-top"><div class="verdict v-${c.verdict}">
        <div class="verdict-main"><span class="verdict-title">${r.label ? SELFIE_VERDICT[r.label] : c.flagged ? 'Needs review' : 'Passed'}</span></div>
        ${c.flag_reasons.length ? `<div class="chips">${c.flag_reasons.map((x) => `<span class="chip">${esc(reasonLabel(x))}</span>`).join('')}</div>` : ''}
        <div class="verdict-meta">Selfie${c.external_ref ? ' · ref ' + esc(c.external_ref) : ''} · ${when(c.created_at)}${r.by ? ` · decided by ${esc(r.by)}` : ''}</div>
      </div></div>
      <div><div class="imgbox"><img src="${src}" alt="selfie" /></div></div>
      <div class="engines">${renderSelfie(c.rules)}${renderIdentity(c.rules?.identity, c.external_ref)}</div>
    </div>
    <form class="card row-form decision-form">
      <label style="flex:1">Note <input name="note" value="${esc(r.note || '')}" placeholder="optional note" /></label>
      <div class="decision-actions">
        <button type="button" class="btn-real" data-label="real">Real person</button>
        <button type="button" class="btn-fake" data-label="fake">Spoof</button>
        <button type="button" class="ghost-danger" data-delete>Delete</button>
      </div>
      <p class="err" role="alert" style="width:100%;margin:0"></p>
    </form>`
  showDetail('selfie-review')
  const form = $('form', box)
  const fail = (err) => { $('.err', form).textContent = err.message }
  form.addEventListener('submit', (e) => e.preventDefault())
  $$('button[data-label]', form).forEach((b) => b.addEventListener('click', async () => {
    try {
      await postJson(`/v1/checks/${id}/review`, { label: b.dataset.label, doc_type: 'selfie', note: form.elements.note.value, reviewer: $('#reviewer-name').value })
      await loadSelfieReview()
      await openSelfieReview(id)
    } catch (err) { fail(err) }
  }))
  $('[data-delete]', form).addEventListener('click', async () => {
    if (!await uiConfirm('Delete this selfie and its image?', { title: 'Delete selfie', okText: 'Delete', danger: true })) return
    try {
      await api(`/v1/checks/${id}`, { method: 'DELETE' })
      closeDetail('selfie-review')
      history.replaceState(null, '', inProject('/selfie-review'))
      await loadSelfieReview()
    } catch (err) { fail(err) }
  })
}
