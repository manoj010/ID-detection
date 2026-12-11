import { esc } from './dom.js'
import { LABELS } from './format.js'
import { PROJECT } from './router.js'
import { PROFILES, fetchProfiles } from './views/profiles.js'

// ── Dashboard, Results, Reports ─────────────────────────────────────────
export const nepalDay = (ago = 0) => new Date(Date.now() - ago * 86400000).toLocaleDateString('en-CA', { timeZone: 'Asia/Kathmandu' })
export const seconds = (ms) => (ms == null ? '–' : `${(ms / 1000).toFixed(1)} s`)
export const num = (n) => Number(n || 0).toLocaleString()
export const VERDICT_COLOR = { likely_real: 'var(--ok)', suspected_fake: 'var(--bad)', inconclusive: 'var(--warn)' }
export const words = (v) => LABELS[v] || String(v).replace(/_/g, ' ')
export async function apiOptions(select) {
  const chosen = select.value
  await fetchProfiles()
  select.innerHTML = '<option value="">All projects</option>' + PROFILES.map((p) => `<option value="${esc(p.slug)}">${esc(p.name)}</option>`).join('')
  select.value = PROJECT || (select.dataset.ws ? '' : chosen)
  select.dataset.ws = PROJECT ? '1' : ''
  select.closest('label').hidden = !!PROJECT
}
export const projectName = (slug) => PROFILES.find((p) => p.slug === slug)?.name || slug
// The filter row of a page as a query string; empty boxes are left out
export const query = (form) => new URLSearchParams([...new FormData(form)].filter(([, v]) => v)).toString()
export const tile = (label, value, note = '') => `<div class="card tile"><span class="muted">${label}</span><b>${value}</b><span class="muted small">${note}</span></div>`
// One measure per list, so one colour; verdicts pass their status colour and always carry a name
export function bars(entries, color) {
  const max = Math.max(1, ...entries.map(([, n]) => n))
  return entries.length ? entries.map(([k, n, label]) => `<div class="hbar"><span>${esc(label || k)}</span>
    <i><em style="width:${(n / max) * 100}%;background:${color?.(k) || 'var(--accent)'}"></em></i><b>${num(n)}</b></div>`).join('')
    : '<p class="muted">Nothing in this period.</p>'
}
export function columns(days) {
  const max = Math.max(1, ...days.map((d) => d.documents))
  return `<div class="columns">${days.map((d) => `<i title="${d.date}: ${d.documents} documents, ${d.flagged} flagged" tabindex="0"><em style="height:${(d.documents / max) * 100}%"></em></i>`).join('')}</div>
    <div class="columns-axis muted small"><span>${days[0]?.date || ''}</span><span>busiest day: ${num(max === 1 && !days.some((d) => d.documents) ? 0 : max)}</span><span>${days[days.length - 1]?.date || ''}</span></div>`
}
