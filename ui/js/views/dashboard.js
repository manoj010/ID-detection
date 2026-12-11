import { api } from '../api.js'
import { VERDICT_COLOR, apiOptions, bars, columns, nepalDay, num, projectName, seconds, tile, words } from '../charts.js'
import { $, esc } from '../dom.js'
import { typeName, when } from '../format.js'
import { PROJECT } from '../router.js'

export async function loadDashboard() {
  const form = $('#dash-filter')
  await apiOptions(form.elements.profile)
  const days = Number($('#dash-days').value)
  const q = new URLSearchParams({ start: nepalDay(days - 1), end: nepalDay() })
  if (form.elements.profile.value) q.set('profile', form.elements.profile.value)
  try {
    const d = await api(`/v1/stats?${q}`)
    const t = d.totals
    const u = d.usage
    const left = u && (u.limit == null ? 'no monthly limit' : `of ${num(u.limit)} this month`)
    const ends = u?.expires_at ? ` · plan ends ${new Date(u.expires_at).toLocaleDateString()}` : ''
    $('#dash-body').innerHTML = `
      <div class="tiles">
        ${tile('Documents checked', num(t.documents), `last ${days} days`)}
        ${tile('Flagged', num(t.flagged), t.documents ? `${Math.round((t.flagged / t.documents) * 100)}% of documents` : '')}
        ${tile('Refused calls', num(t.refused), `of ${num(t.calls)} calls`)}
        ${tile('Average time', seconds(t.average_ms), 'per document')}
        ${u ? tile('Used', num(u.used), `${left}${ends}`) : ''}
      </div>
      <div class="card"><h2>Documents per day</h2>${columns(d.by_day)}</div>
      <div class="grid2">
        <div class="card"><h2>Most used projects</h2>${bars(d.by_api.map((a) => [a.api, a.documents, projectName(a.api)]))}</div>
        <div class="card"><h2>Results</h2>${bars(Object.entries(d.verdicts).map(([k, n]) => [k, n, words(k)]), (k) => VERDICT_COLOR[k] || 'var(--muted)')}</div>
        <div class="card"><h2>Document types received</h2>${bars(Object.entries(d.doc_types).map(([k, n]) => [k, n, k === 'unknown' ? 'Unknown' : typeName(k)]))}</div>
        <div class="card"><h2>Recently refused calls</h2>${d.recent_refusals.length ? `<table><tr><th>Date &amp; Time</th>${PROJECT ? '' : '<th>Project</th>'}<th>Why</th></tr>${d.recent_refusals.map((r) => `<tr><td class="muted">${when(r.at)}</td><td>${esc(r.api || '')}</td><td>${r.status} · ${esc(r.error || '')}</td></tr>`).join('')}</table>` : '<p class="muted">None in this period.</p>'}</div>
      </div>`
  } catch (err) { $('#dash-body').innerHTML = `<p class="err">${esc(err.message)}</p>` }
}
$('#dash-filter').addEventListener('change', loadDashboard)
$('#dash-filter').addEventListener('submit', (e) => e.preventDefault())
