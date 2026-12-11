import { api } from '../api.js'
import { apiOptions, nepalDay, num, query, words } from '../charts.js'
import { $, $$, esc } from '../dom.js'
import { tag, when } from '../format.js'
import { PROJECT, push, route } from '../router.js'

const PAGE = 50
let resultsOffset = 0
export function setResultsoffset(value) { resultsOffset = value }

export async function loadResults() {
  const form = $('#results-filter')
  if (!form.elements.start.value) { form.elements.start.value = nepalDay(29); form.elements.end.value = nepalDay() }
  await apiOptions(form.elements.profile)
  const q = query(form)
  $('#results-csv').href = `/v1/stats/export.csv?${q}`
  try {
    const { items, total } = await api(`/v1/stats/results?${q}&limit=${PAGE}&offset=${resultsOffset}`)
    $('#results-body').innerHTML = `<div class="card table-wrap"><table>
      <tr><th>Date &amp; Time</th>${PROJECT ? '' : '<th>Project</th>'}<th>Reference</th><th>Document</th><th>Name read</th><th>Number read</th><th>Result</th></tr>
      ${items.map((r) => `<tr class="row-link" data-id="${r.id}" tabindex="0"><td class="muted">${when(r.created_at)}</td>${PROJECT ? '' : `<td>${esc(r.api || '')}</td>`}<td>${esc(r.reference || '')}</td>
        <td>${r.document_type ? tag(r.document_type) : '<span class="muted">unknown</span>'}</td><td>${esc(r.full_name_en || r.full_name_np || '')}</td>
        <td>${esc(r.citizenship_number || r.document_number || '')}</td><td><span class="badge b-${esc(r.verdict)}">${esc(words(r.verdict))}</span>${r.flagged ? ' <span class="badge b-fake">flagged</span>' : ''}</td></tr>`).join('')
        || `<tr><td colspan="${PROJECT ? 6 : 7}" class="muted">No results for these filters.</td></tr>`}</table></div>
      <div class="row-form"><button type="button" class="secondary" id="results-prev" ${resultsOffset ? '' : 'disabled'}>Newer</button>
        <button type="button" class="secondary" id="results-next" ${resultsOffset + PAGE < total ? '' : 'disabled'}>Older</button>
        <span class="muted">${total ? `${resultsOffset + 1}–${Math.min(resultsOffset + PAGE, total)} of ${num(total)}` : ''}</span></div>`
    $('#results-prev').addEventListener('click', () => { resultsOffset -= PAGE; loadResults() })
    $('#results-next').addEventListener('click', () => { resultsOffset += PAGE; loadResults() })
    $$('#results-body tr[data-id]').forEach((tr) => {
      const open = () => { push(`/review/${tr.dataset.id}`); route() }
      tr.addEventListener('click', open)
      tr.addEventListener('keydown', (e) => { if (e.key === 'Enter') open() })
    })
  } catch (err) { $('#results-body').innerHTML = `<p class="err">${esc(err.message)}</p>` }
}
$('#results-filter').addEventListener('change', () => { resultsOffset = 0; loadResults() })
$('#results-filter').addEventListener('submit', (e) => e.preventDefault())
