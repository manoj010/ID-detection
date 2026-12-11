import { api } from '../api.js'
import { apiOptions, nepalDay, num, projectName, query, seconds, words } from '../charts.js'
import { $, esc } from '../dom.js'
import { typeName } from '../format.js'

export async function loadReports() {
  const form = $('#report-filter')
  if (!form.elements.start.value) { form.elements.start.value = nepalDay(29); form.elements.end.value = nepalDay() }
  await apiOptions(form.elements.profile)
  const q = query(form)
  $('#report-csv').href = `/v1/stats/export.csv?${q}`
  try {
    const d = await api(`/v1/stats?${q}`)
    const t = d.totals
    const table = (head, rows, empty) => `<table><tr>${head.map((h) => `<th>${h}</th>`).join('')}</tr>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join('')}</tr>`).join('') || `<tr><td colspan="${head.length}" class="muted">${empty}</td></tr>`}</table>`
    $('#report-body').innerHTML = `
      <div class="card"><h2>Report ${esc(d.start)} to ${esc(d.end)}${form.elements.profile.value ? ` · ${esc(form.elements.profile.value)}` : ''}</h2>
        ${table(['Documents', 'Flagged', 'Calls', 'Refused', 'Average time'], [[num(t.documents), num(t.flagged), num(t.calls), num(t.refused), seconds(t.average_ms)]])}</div>
      <div class="card"><h2>By project</h2>${table(['Project', 'Documents', 'Flagged', 'Refused calls', 'Average time'], d.by_api.map((a) => [esc(projectName(a.api)), num(a.documents), num(a.flagged), num(a.refused), seconds(a.average_ms)]), 'No activity.')}</div>
      <div class="grid2">
        <div class="card"><h2>By result</h2>${table(['Result', 'Documents'], Object.entries(d.verdicts).map(([k, n]) => [esc(words(k)), num(n)]), 'No documents.')}</div>
        <div class="card"><h2>By document type</h2>${table(['Type', 'Documents'], Object.entries(d.doc_types).map(([k, n]) => [esc(k === 'unknown' ? 'Unknown' : typeName(k)), num(n)]), 'No documents.')}</div>
      </div>
      <div class="card"><h2>By day</h2>${table(['Day', 'Documents', 'Flagged'], d.by_day.filter((x) => x.documents).map((x) => [x.date, num(x.documents), num(x.flagged)]), 'No documents.')}</div>`
  } catch (err) { $('#report-body').innerHTML = `<p class="err">${esc(err.message)}</p>` }
}
$('#report-filter').addEventListener('change', loadReports)
$('#report-filter').addEventListener('submit', (e) => e.preventDefault())
$('#report-print').addEventListener('click', () => print())
