import { api } from '../api.js'
import { mountDecisionBox } from '../decision-box.js'
import { closeDetail, showDetail } from '../detail-window.js'
import { $, $$, esc } from '../dom.js'
import { LABELS, tag, when } from '../format.js'
import { renderCheck } from '../result.js'
import { inProject, push } from '../router.js'
import { PROFILES } from './profiles.js'

// ── Review tab ──────────────────────────────────────────────────────────
$('#reviewer-name').value = localStorage.getItem('id-verify-reviewer') || ''
$('#reviewer-name').addEventListener('change', (e) => localStorage.setItem('id-verify-reviewer', e.target.value))
$('#review-filter').addEventListener('change', loadReview)
$('#review-profile').addEventListener('change', loadReview)
$('#review-refresh').addEventListener('click', loadReview)
export async function loadReview() {
  const f = $('#review-filter').value
  let q = f === 'pending' ? '?review_status=pending' : f === 'flagged' ? '?flagged=true' : f === 'reviewed' ? '?review_status=reviewed' : f === 'approval' ? '?training_status=pending' : ''
  const prof = $('#review-profile').value
  if (prof) q += `${q ? '&' : '?'}profile=${encodeURIComponent(prof)}`
  try {
    const { items, total } = await api(`/v1/checks${q}${q ? '&' : '?'}kind=document&limit=100`)
    $('#review-list').innerHTML = items.length ? items.map((c) => `
      <li data-id="${c.id}" data-verdict="${c.verdict}" tabindex="0">
        <div><span class="badge b-${c.verdict}">${LABELS[c.verdict]}</span> <span class="badge b-${c.review.status}">${c.review.status}${c.review.label ? ': ' + c.review.label : ''}</span></div>
        <div>${c.doc_type ? tag(c.doc_type) : '<span class="tag">Type unknown</span>'}${c.doc_type_hint ? '' : ' <span class="muted small">auto</span>'} ${c.external_ref ? '· ' + esc(c.external_ref) : ''}${PROFILES.length > 1 && c.profile ? ` · <span class="badge b-pending">${esc(c.profile)}</span>` : ''}</div>
        <div class="muted">${when(c.created_at)}</div>
      </li>`).join('') + `<li class="muted">${total} total</li>` : '<li class="muted">Nothing here.</li>'
    $$('#review-list li[data-id]').forEach((li) => {
      const open = () => { push(`/review/${li.dataset.id}`); openReview(li.dataset.id) }
      li.addEventListener('click', open)
      li.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open() } })
    })
  } catch (err) { $('#review-list').innerHTML = `<li class="err">${esc(err.message)}</li>` }
}
export async function openReview(id) {
  $$('#review-list li').forEach((li) => li.classList.toggle('sel', li.dataset.id === id))
  const c = await api(`/v1/checks/${id}`)
  $('#review-detail').innerHTML = await renderCheck(c, '<div id="review-decision"></div>')
  showDetail('review')
  mountDecisionBox($('#review-decision'), c, {
    onSaved: async () => {
      await loadReview()
      $(`#review-list li[data-id="${id}"]`)?.classList.add('sel')
    },
    onDeleted: async () => {
      history.replaceState(null, '', inProject('/review'))
      closeDetail('review')
      await loadReview()
    },
  })
}
