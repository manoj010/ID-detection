import { api, imgUrl, postJson } from '../api.js'
import { uiAlert, uiConfirm } from '../dialogs.js'
import { $, $$, esc } from '../dom.js'
import { pct, tag, when } from '../format.js'

// ── Training tab ────────────────────────────────────────────────────────
let pollTimer = null
export async function loadTraining() {
  try {
    const [{ summary, items }, { items: runs }] = await Promise.all([api('/v1/training/samples?limit=120'), api('/v1/training/runs')])
    $('#dataset-summary').innerHTML = summary.doc_types.length ? `
      <table><tr><th>Type</th><th>Real</th><th>Fake</th><th>From review</th><th>From admin</th><th>Real/fake</th><th>Fraud type</th></tr>
      ${summary.doc_types.map((d) => `<tr><td>${tag(d.doc_type)}</td><td>${d.real}</td><td>${d.fake}</td><td>${d.from_review}</td><td>${d.from_admin}</td>
        <td>${d.binary_ready ? 'ready' : 'needs 2+2'}</td><td>${d.fraud_type_ready ? 'ready' : '–'}</td></tr>`).join('')}</table>
      <p class="muted">${summary.total_samples} samples · document type stage ${summary.doc_type_ready ? 'ready' : 'needs 2 types'}</p>`
      : '<p class="muted">No samples yet. Review checks or upload labelled images.</p>'
    renderRuns(runs)
    const thumbs = await Promise.all(items.map(async (s) => `
      <div class="thumb"><img src="${await imgUrl(s.image_url)}" alt="" />
        <span class="badge b-${s.label}">${s.label}</span> ${tag(s.doc_type)} ${s.fraud_type ? '· ' + esc(s.fraud_type) : ''}
        <div class="muted">${s.source}</div>
        <button class="link" data-del="${s.id}">remove</button></div>`))
    $('#samples').innerHTML = thumbs.join('')
    $$('#samples [data-del]').forEach((b) => b.addEventListener('click', async () => {
      if (!await uiConfirm('Remove this sample from the training set?', { title: 'Remove sample', okText: 'Remove', danger: true })) return
      try { await api(`/v1/training/samples/${b.dataset.del}`, { method: 'DELETE' }); loadTraining() }
      catch (err) { await uiAlert(err.message, { title: 'Could not remove sample' }) }
    }))
  } catch (err) { $('#dataset-summary').innerHTML = `<p class="err">${esc(err.message)}</p>` }
}
function renderRuns(runs) {
  $('#runs').innerHTML = runs.length ? `<div class="card"><h2>Training runs</h2>${runs.slice(0, 5).map((r) => {
    const epochs = r.history.filter((h) => h.epoch)
    const last = epochs[epochs.length - 1]
    const decisions = r.history.filter((h) => h.model_id)
    return `<div><b>${esc(r.stage)}</b> ${r.doc_type ? esc(r.doc_type) : ''} · <span class="badge b-${r.status === 'completed' ? 'real' : r.status === 'failed' ? 'fake' : 'pending'}">${r.status}</span>
      · ${r.tasks_completed}/${r.tasks_total} models · ${esc(r.current_task || '')} ${last ? `· epoch ${last.epoch}/${last.epochs}, val acc ${pct(last.val_acc)}` : ''}
      <span class="muted">${when(r.started_at)}</span>
      ${decisions.map((d) => `<div class="${d.activated ? '' : 'muted'}">${esc(d.task)}: ${esc(d.note)}</div>`).join('')}
      ${r.status === 'running' ? `<div class="progress"><div style="width:${r.progress}%"></div></div>` : ''}
      ${r.error ? `<div class="err">${esc(r.error)}</div>` : ''}</div>`
  }).join('<hr>')}</div>` : ''
  clearTimeout(pollTimer)
  if (runs.some((r) => r.status === 'running')) pollTimer = setTimeout(async () => renderRuns((await api('/v1/training/runs')).items), 3000)
}
$('#upload-form').addEventListener('submit', async (e) => {
  e.preventDefault()
  const fd = new FormData(e.target)
  fd.append('uploaded_by', $('#reviewer-name').value || 'admin')
  try {
    const res = await api('/v1/training/samples', { method: 'POST', body: fd })
    $('#upload-msg').textContent = `Added ${res.added.length}.` + (res.errors.length ? ` Skipped: ${res.errors.map((x) => `${x.filename} (${x.error})`).join(', ')}` : '')
    e.target.reset(); loadTraining()
  } catch (err) { $('#upload-msg').textContent = err.message }
})
$('#run-form').addEventListener('submit', async (e) => {
  e.preventDefault()
  const b = Object.fromEntries(new FormData(e.target))
  const body = { stage: b.stage, doc_type: b.doc_type || null, epochs: +b.epochs, batch_size: +b.batch_size, learning_rate: +b.learning_rate, started_by: $('#reviewer-name').value || null }
  try { await postJson('/v1/training/runs', body); loadTraining() } catch (err) { await uiAlert(err.message, { title: 'Could not start training' }) }
})
