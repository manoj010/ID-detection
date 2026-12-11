import { api } from '../api.js'
import { $, esc, say } from '../dom.js'
import { when } from '../format.js'

let activityShown = 0
export async function loadActivity(more = false) {
  if (!more) activityShown = 0
  try {
    const q = encodeURIComponent($('#activity-q').value.trim())
    const { items, total } = await api(`/v1/audit?q=${q}&offset=${activityShown}`)
    const rows = items.map((e) => `<tr><td class="muted">${when(e.at)}</td><td>${esc(e.who)}</td><td>${esc(e.action)}</td><td>${esc(e.target)}</td>
      <td>${e.detail ? `<details><summary>Show</summary><pre class="activity-detail">${esc(JSON.stringify(e.detail, null, 2))}</pre></details>` : ''}</td>
      <td class="muted">${esc(e.address || '')}</td></tr>`).join('')
    if (more) $('#activity-list tbody').insertAdjacentHTML('beforeend', rows)
    else $('#activity-list').innerHTML = `<table class="data-table"><thead><tr><th>Date &amp; Time</th><th>Who</th><th>What</th><th>On</th><th>Details</th><th>Address</th></tr></thead>
      <tbody>${rows || '<tr><td colspan="6" class="muted">Nothing here yet.</td></tr>'}</tbody></table>`
    activityShown += items.length
    $('#activity-more').hidden = activityShown >= total
    $('#activity-msg').textContent = ''
  } catch (err) { say($('#activity-msg'), err.message, false) }
}
$('#activity-more').addEventListener('click', () => loadActivity(true))
let activityTimer
$('#activity-q').addEventListener('input', () => { clearTimeout(activityTimer); activityTimer = setTimeout(loadActivity, 300) })
