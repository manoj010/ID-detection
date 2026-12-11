import { $, $$, esc } from './dom.js'
import { generic, typeOption } from './format.js'

export let DOC_TYPES = []
// ── Health ──────────────────────────────────────────────────────────────
new MutationObserver(() => {
  const labels = (state) => $$(`#health .dot.${state}`).map((d) => d.parentElement.textContent)
  const bad = labels('bad'), warn = labels('warn')
  const problems = [...bad, ...warn]
  const offline = bad.includes('Server offline')
  $('#status-dot').className = `dot ${bad.length ? 'bad' : warn.length ? 'warn' : 'on'}`
  $('#status-text').textContent = !problems.length ? 'All systems ready' : problems.length === 1 ? problems[0] : `${problems.length} things need attention`
  $('#online').classList.toggle('down', offline)
  $('#online').title = offline ? 'Server offline' : 'Online'
}).observe($('#health'), { childList: true })
setInterval(async () => {
  try { renderHealth(await (await fetch('/health')).json()) }
  catch { $('#health').innerHTML = pill('bad', 'Server offline', 'The page cannot reach the server') }
}, 30000)
export async function loadHealth() {
  const h = await (await fetch('/health')).json()
  DOC_TYPES = h.doc_types
  $$('select.doc-types').forEach((sel) => sel.insertAdjacentHTML('beforeend', DOC_TYPES.map((d) => typeOption(d)).join('')))
  renderHealth(h)
}
// A small light per service: green = working, amber = needs attention, red = down, grey = switched off.
const pill = (state, label, tip = '') => `<span class="pill" title="${esc(tip)}"><i class="dot ${state}"></i>${esc(label)}</span>`
function renderHealth(h) {
  const d = h.docshield
  const ds = !d.enabled ? pill('off', 'Text check off', 'Switched off in Settings')
    : !d.configured ? pill('warn', 'Text check not set', 'Set the server URL in Settings')
    : d.working ? pill('on', 'Text check online', d.probe?.latency_ms != null ? `Answered in ${d.probe.latency_ms} ms` : '')
    : pill('bad', d.reachable ? 'Text check not answering' : 'Text check offline',
      generic(`${d.probe?.error || ''}${d.last_error ? ' · last check error: ' + d.last_error : ''}`))
  const o = h.ocr
  const ocr = !o?.enabled ? '' : pill(o.configured ? 'on' : 'warn', o.configured ? 'Text reader on' : 'Text reader not set', o.model || '')
  const g = h.docuguard
  const img = !g.enabled ? pill('off', 'Image check off')
    : g.builtin_models > 0 ? pill('on', h.admin ? `Image check · ${g.builtin_models} models` : 'Image check on', h.admin ? `Running on ${g.device}` : '')
    : pill('bad', 'Image check: no models', 'Copy the model files, see models/README.md')
  const f = h.face
  const face = !f?.enabled ? pill('off', 'Photo check off')
    : f.error ? pill('bad', 'Photo check error', f.error)
    : f.loaded ? pill('on', 'Photo check ready', f.model)
    : pill('on', 'Photo check loads on first use', 'The face model loads when the first photo arrives')
  $('#health').innerHTML = pill('on', 'Server online') + pill(h.database ? 'on' : 'bad', h.database ? 'Database ok' : 'Database down') + ds + ocr + img + face
}
export async function pollHealth() {
  try { renderHealth(await (await fetch('/health')).json()) }
  catch { $('#health').innerHTML = pill('bad', 'Server offline', 'The page cannot reach the server') }
}
setInterval(pollHealth, 30000)
