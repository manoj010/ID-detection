import { api, postJson } from '../api.js'
import { $, esc } from '../dom.js'
import { when } from '../format.js'
import { fetchProfiles } from './profiles.js'

// ── Selfie links ─────────────────────────────────────────────────────────
// Selfie sessions are made in two places: the Selfie check page (liveness only), and a checked ID's result (matched to it)
export async function newSelfie(body) {
  const made = await postJson('/v1/selfie/sessions', body)
  // this address, not the public one in the link: the camera page must come from where the app is open
  return { ...made, path: new URL(made.capture_url).pathname }
}
let selfieHere = null // the session whose camera is open: { id, say, done }
export function openCamera(made, say, done) {
  selfieHere = { id: made.session_id, say, done }
  $('#selfie-frame').style.height = ''
  $('#selfie-frame').src = made.path
  $('#selfie-dialog').showModal()
}
// the dialog is as tall as what the camera page shows (same origin, so its size can be read)
$('#selfie-frame').addEventListener('load', (e) => {
  const frame = e.target
  const page = frame.contentDocument?.querySelector('main')
  if (page) new frame.contentWindow.ResizeObserver(() => { frame.style.height = `${page.offsetHeight}px` }).observe(page)
})
$('#selfie-dialog .detail-close').addEventListener('click', () => $('#selfie-dialog').close())
$('#selfie-dialog').addEventListener('close', async () => {
  $('#selfie-frame').src = 'about:blank' // turns the camera off
  const here = selfieHere
  for (let tries = 0; here && here === selfieHere && tries < 150; tries++) {
    let s
    try { s = await api(`/v1/selfie/sessions/${here.id}`) } catch (err) { return here.say(err.message) }
    if (s.status !== 'processing') return s.selfie_check_id ? here.done(s) : here.say('No selfie was taken.')
    here.say('Checking the selfie…')
    await new Promise((r) => setTimeout(r, 2000))
  }
})
const livenessSay = (text) => { $('#liveness-msg').textContent = text }
const livenessSession = () => {
  $('#liveness-out').hidden = true
  livenessSay('')
  return newSelfie({ mode: 'selfie', external_ref: $('#liveness-ref').value, profile: $('#liveness-profile').value || null })
}
$('#liveness-make').addEventListener('click', async () => {
  try {
    const made = await livenessSession()
    $('#liveness-url').value = made.capture_url
    $('#liveness-out').hidden = false
    livenessSay(`Ref ${made.external_ref}. The result appears in the list below.`)
  } catch (err) { livenessSay(err.message) }
})
$('#liveness-here').addEventListener('click', async () => {
  try {
    openCamera(await livenessSession(), livenessSay, async (s) => {
      await loadSelfies()
      livenessSay(`Result: ${s.outcome === 'passed' ? 'passed' : 'needs review'}`)
    })
  } catch (err) { livenessSay(err.message) }
})
$('#liveness-copy').addEventListener('click', async () => {
  $('#liveness-url').select()
  await navigator.clipboard?.writeText($('#liveness-url').value)
  livenessSay('Copied.')
})
// A checked ID: take a selfie and compare it with the photo on that document
function selfieRows(items) {
  if (!items.length) return '<p class="muted small">Not compared with a selfie yet.</p>'
  return items.map((s) => {
    const m = s.match, live = s.liveness?.status
    const match = s.status === 'processing' ? ['pending', 'checking…']
      : m?.status === 'match' ? ['real', `matches the ID ${m.percent}%`]
      : m?.similarity != null ? [m.status === 'different' ? 'fake' : 'pending', `${m.status === 'different' ? 'different person' : 'weak match'} ${m.percent}%`]
      : ['pending', 'not compared']
    return `<p><span class="badge b-${match[0]}">${esc(match[1])}</span>
      <span class="badge b-${live === 'live' ? 'real' : live === 'suspect' ? 'fake' : 'pending'}">${live === 'live' ? 'live person' : live === 'suspect' ? 'may not be live' : 'liveness not checked'}</span>
      ${s.selfie_check_id ? `<a href="/review/${esc(s.selfie_check_id)}">open selfie</a>` : ''}</p>`
  }).join('')
}
const selfieSessions = async (checkId) => (await api(`/v1/selfie/sessions?id_check_id=${encodeURIComponent(checkId)}`)).items
export async function selfieVerify(c) {
  if (c.status !== 'done' || !c.face_url || ['selfie', 'passport_photo'].includes(c.doc_type)) return ''
  const items = await selfieSessions(c.id).catch(() => [])
  return `<div class="selfie-verify" data-check="${esc(c.id)}" data-profile="${esc(c.profile || '')}">
    <b>Match with a selfie</b>
    <div class="selfie-rows">${selfieRows(items)}</div>
    <div class="row-form"><button type="button" data-selfie="here">Take selfie</button><button type="button" class="secondary" data-selfie="link">Send a link</button></div>
    <input class="selfie-link" readonly hidden aria-label="Selfie link" />
    <p class="muted small selfie-msg" role="status"></p>
  </div>`
}
document.addEventListener('click', async (e) => {
  const button = e.target.closest('.selfie-verify button[data-selfie]')
  if (!button) return
  const box = button.closest('.selfie-verify'), id = box.dataset.check
  const say = (text) => { $('.selfie-msg', box).textContent = text }
  say('')
  try {
    const made = await newSelfie({ mode: 'verify', id_check_id: id, profile: box.dataset.profile || null })
    if (button.dataset.selfie === 'here') {
      openCamera(made, say, async () => { $('.selfie-rows', box).innerHTML = selfieRows(await selfieSessions(id)); say('') })
      return
    }
    const link = $('.selfie-link', box)
    link.value = made.capture_url
    link.hidden = false
    link.select()
    await navigator.clipboard?.writeText(link.value)
    say('Link copied. It works once, for 10 minutes.')
  } catch (err) { say(err.message) }
})
const LIVENESS = { live: ['real', 'live'], suspect: ['fake', 'suspect'], not_checked: ['pending', 'not checked'] }
export const livenessBadge = (c) => { const [badge, word] = LIVENESS[c.rules?.liveness?.status || 'not_checked']; return `<span class="badge b-${badge}">${word}</span>` }
export const SELFIE_VERDICT = { real: 'Real person', fake: 'Spoof' }
export async function loadSelfies() {
  await fetchProfiles()
  const slug = $('#liveness-profile').value
  let items
  try { items = (await api(`/v1/checks?kind=selfie&limit=100${slug ? `&profile=${encodeURIComponent(slug)}` : ''}`)).items }
  catch (err) { $('#liveness-list').innerHTML = `<p class="err">${esc(err.message)}</p>`; return }
  items.sort((a, b) => b.created_at.localeCompare(a.created_at))
  $('#liveness-list').innerHTML = items.length ? `<table><thead><tr><th>When</th><th>Ref</th><th>Liveness</th><th>Result</th><th></th></tr></thead><tbody>${items.map((c) => `
    <tr><td>${when(c.created_at)}</td><td>${esc(c.external_ref || '–')}</td><td>${livenessBadge(c)}</td>
      <td>${c.status === 'processing' ? 'Checking…' : c.review.label ? `${SELFIE_VERDICT[c.review.label]} (reviewed)` : c.flagged ? 'Needs review' : 'Passed'}</td>
      <td><a href="/selfie-review/${esc(c.id)}">Open</a></td></tr>`).join('')}</tbody></table>` : '<p class="muted">No selfies yet.</p>'
}
$('#liveness-profile').addEventListener('change', loadSelfies)
