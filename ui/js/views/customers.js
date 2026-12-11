import { api, imgUrl } from '../api.js'
import { showDetail } from '../detail-window.js'
import { $, $$, esc } from '../dom.js'
import { LABELS, simPct, when } from '../format.js'
import { FIELD_LABELS, issueList } from '../result.js'
import { PROJECT, push } from '../router.js'
import { PROFILES } from './profiles.js'

// ── Customers ───────────────────────────────────────────────────────────
export async function loadCustomers() {
  const q = $('#customer-q').value.trim()
  try {
    const { items } = await api(`/v1/customers?${new URLSearchParams({ ...(q && { q }), ...(PROJECT && { profile: PROJECT }) })}`)
    $('#customer-list').innerHTML = items.length ? items.map((c) => `
      <li data-ref="${esc(c.external_ref)}" data-profile="${esc(c.profile || '')}" tabindex="0">
        <div><b>${esc(c.external_ref)}</b>${PROFILES.length > 1 && c.profile ? ` <span class="badge b-pending">${esc(c.profile)}</span>` : ''}</div>
        <div class="muted">${c.documents} document${c.documents === 1 ? '' : 's'}${c.flagged ? ` · <span class="err">${c.flagged} flagged</span>` : ''} · ${when(c.last_at)}</div>
      </li>`).join('') : '<li class="muted">No customers yet. Send checks with an external ref.</li>'
    $$('#customer-list li[data-ref]').forEach((li) => {
      const open = () => {
        push(`/customers/${encodeURIComponent(li.dataset.ref)}${li.dataset.profile ? `?profile=${encodeURIComponent(li.dataset.profile)}` : ''}`)
        openCustomer(li.dataset.ref, li.dataset.profile)
      }
      li.addEventListener('click', open)
      li.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open() } })
    })
  } catch (err) { $('#customer-list').innerHTML = `<li class="err">${esc(err.message)}</li>` }
}
export async function openCustomer(ref, profile = '') {
  $$('#customer-list li').forEach((li) => li.classList.toggle('sel', li.dataset.ref === ref && li.dataset.profile === profile))
  const v = await api(`/v1/customers/${encodeURIComponent(ref)}?profile=${encodeURIComponent(profile)}`)
  const docs = v.documents
  const faces = await Promise.all(docs.map((d) => (d.face_url ? imgUrl(d.face_url) : '')))
  const keys = Object.keys(FIELD_LABELS).filter((k) => docs.some((d) => d.fields[k]))
  const cell = (s) => (s == null ? '<td class="muted">–</td>'
    : `<td><span class="badge b-${s >= 0.35 ? 'real' : s >= 0.12 ? 'pending' : 'fake'}">${Math.round(simPct(s))}%</span></td>`)
  $('#customer-detail').innerHTML = `
    <div class="card">
      <h2>${esc(ref)}</h2>
      <table class="cust-table">
        <tr><th></th>${docs.map((d, i) => `<th>${faces[i] ? `<img class="face-crop" src="${faces[i]}" alt="" />` : '<span class="muted">no face</span>'}
          <div>${esc(d.doc_type || 'document')}</div><span class="badge b-${d.verdict}">${LABELS[d.verdict]}</span>
          <div class="muted">${when(d.created_at)}${d.age_at_photo != null ? ` · age ~${Math.round(d.age_at_photo)}` : ''}</div></th>`).join('')}</tr>
        ${keys.map((k) => `<tr><td class="muted">${FIELD_LABELS[k]}</td>${docs.map((d) => `<td>${esc(d.fields[k] || '')}</td>`).join('')}</tr>`).join('')}
      </table>
      <h3>Face match</h3>
      <table><tr><th></th>${docs.map((d) => `<th>${esc(d.doc_type || '')}</th>`).join('')}</tr>
        ${v.face_similarity.map((row, i) => `<tr><td class="muted">${esc(docs[i].doc_type || '')}</td>${row.map(cell).join('')}</tr>`).join('')}</table>
      <p class="muted">80% or more: same person. 60% is enough for photos 10+ years apart. Under 35%: clearly different.</p>
      ${docs.map((d) => (d.identity_issues.length ? `<p><b>${esc(d.doc_type || '')}</b></p>${issueList(d.identity_issues)}` : '')).join('')}
    </div>`
  showDetail('customers')
}
$('#customer-refresh').addEventListener('click', loadCustomers)
