import { $, $$, esc } from './dom.js'
import { LABELS } from './format.js'
import { FIELD_LABELS } from './result.js'
import { scanShow } from '../scan.js'

// ── Progress while a check runs ──
function found(r) {
  if (r.step === 'face') return r.status === 'found' ? ['pass', 'Photo found'] : ['warn', r.status === 'not_found' ? 'No face found' : 'Did not run']
  if (!r.verdict) return ['', '']
  return r.verdict === 'real' ? ['pass', 'Looks real'] : r.verdict === 'fake' ? ['fail', 'Looks fake'] : ['warn', 'Not sure']
}
const STEPS = { type: 'Identifying the document', docshield: 'Reading and checking the text', ocr: 'Reading the text a second time',
  docuguard: 'Checking the image for editing', face: 'Checking the photo', rules: 'Applying the rules' }
function pctBox(bbox, w, h) {
  if (!bbox || !w || !h) return null
  const [x1, y1, x2, y2] = bbox
  const left = Math.max(0, x1), top = Math.max(0, y1)
  return [+(100 * left / w).toFixed(2), +(100 * top / h).toFixed(2),
    +(100 * (Math.min(w, x2) - left) / w).toFixed(2), +(100 * (Math.min(h, y2) - top) / h).toFixed(2)]
}
function faceStepFromCheck(c) {
  const f = c?.rules?.face
  if (!f) return null
  const w = c.image?.width, h = c.image?.height
  return {
    status: f.status,
    faces_found: f.faces_found || 0,
    score: f.photo?.score,
    box: pctBox(f.photo?.bbox, w, h),
    ghost_box: pctBox(f.ghost?.bbox, w, h),
    ghost_match: f.ghost?.match,
  }
}
export function showProgress(box, previews) {
  box.innerHTML = `<div class="card progress-card">
    <div class="scan-stage"><span class="hud-tag">Live analysis</span><div class="scan"><div class="scan-view"><img alt="" /><span class="grid"></span><span class="beam"></span><span class="lines" aria-hidden="true"></span><span class="cross" hidden></span><span class="face-box" hidden><span class="face-tag"></span></span><span class="face-box ghost" hidden><span class="face-tag"></span></span><span class="stamp" aria-hidden="true"></span></div><i></i><i></i><i></i><i></i></div><span class="hud-readout" aria-hidden="true">INITIALISING</span></div>
    <div>
      <div class="progress-head"><h2 class="progress-title" role="status">Uploading…</h2><b class="progress-pct">0%</b></div>
      <div class="progress" aria-hidden="true"><div style="width:0"></div></div>
      <ol class="steps"></ol>
      <div class="extract" aria-hidden="true"><div class="extract-head"><span class="extract-title">Text &amp; face extraction</span><span class="extract-count"></span></div><div class="extract-face" hidden></div><ul class="extract-feed"></ul></div>
      <p class="muted small progress-time"></p></div></div>`
  const fx = scanShow($('.progress-card', box), FIELD_LABELS)
  const started = Date.now()
  const time = () => { $('.progress-time', box).textContent = `${Math.round((Date.now() - started) / 1000)} s · a check usually takes under a minute or two` }
  time()
  const since = {} // when each step was first seen running
  const tick = () => $$('.steps li.busy', box).forEach((li) => { $('.step-time', li).textContent = `${Math.round((Date.now() - since[li.dataset.step]) / 1000)} s` })
  const timer = setInterval(() => { time(); tick() }, 1000)
  const list = $('.steps', box)
  let shown = -1
  const update = (checks) => {
    const i = Math.max(0, checks.findIndex((c) => c.status === 'processing'))
    if (i !== shown) { shown = i; fx.load(previews[i]); list.innerHTML = ''; for (const k in since) delete since[k] }
    const p = checks[i]?.progress
    $('.progress-title', box).textContent = checks.length > 1 ? `Checking image ${i + 1} of ${checks.length}` : p ? 'Checking your document' : 'Waiting to start…'
    const steps = p?.steps.length ? p.steps : ['docshield', 'docuguard', 'face', 'rules']
    const hasFace = steps.includes('face'), hasText = steps.includes('docshield') || steps.includes('ocr')
    $('.extract-title', box).textContent = hasFace && hasText ? 'Text & face extraction' : hasFace ? 'Face detection' : 'Text extraction'
    // the engines run side by side, so several can be busy at once; the rules wait for all of them
    const state = (s) => (!p ? 'wait' : p.done.includes(s) ? 'done'
      : (s !== 'rules' || steps.every((x) => x === 'rules' || p.done.includes(x))) ? 'busy' : 'wait')
    steps.forEach((s, n) => {
      let li = list.children[n]
      if (!li || li.dataset.step !== s) {
        li = document.createElement('li')
        li.dataset.step = s
        li.innerHTML = `<span class="step-name">${esc(STEPS[s] || s)}</span><span class="step-found"></span><small class="step-time"></small>`
        list.children[n] ? list.children[n].replaceWith(li) : list.append(li)
      }
      li.className = state(s)
      if (li.className === 'busy') since[s] ||= Date.now()
      const r = p?.results?.find((x) => x.step === s)
      if (!r) return
      $('.step-time', li).textContent = `${(r.ms / 1000).toFixed(1)} s`
      const [tone, words] = found(r)
      $('.step-found', li).className = `step-found ${words ? `s-${tone}` : ''}`
      $('.step-found', li).textContent = words
    })
    tick()
    fx.fields(p?.results?.find((r) => r.step === 'docshield')?.fields)
    fx.face(p?.results?.find((r) => r.step === 'face'))
    while (list.children.length > steps.length) list.lastChild.remove()
    const share = Math.round(100 * steps.filter((s) => state(s) === 'done').length / steps.length)
    $('.progress-pct', box).textContent = `${share}%`
    $('.progress > div', box).style.width = `${share}%`
  }
  update([{}])
  // Show every step ticked and the verdict's colour for a moment before the result replaces the panel
  const finish = async (checks) => {
    const verdict = ['suspected_fake', 'inconclusive', 'likely_real'].find((v) => checks.some((c) => c.verdict === v))
    if (!verdict || !box.isConnected) return
    $$('.steps li', box).forEach((li) => { li.className = 'done' })
    const last = checks.at(-1)
    fx.face(faceStepFromCheck(last))
    const fresh = fx.fields(last?.docshield?.fields)
    $('.stamp', box).textContent = LABELS[verdict]
    $('.progress > div', box).style.width = '100%'
    $('.progress-pct', box).textContent = '100%'
    $('.progress-title', box).textContent = LABELS[verdict]
    $('.progress-card', box).classList.add('finished', `v-${verdict}`)
    await new Promise((r) => setTimeout(r, fresh ? 2600 : 1200))
  }
  return { update, finish, stop: () => { clearInterval(timer); fx.stop() } }
}
