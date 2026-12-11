import { api, imgUrl, postJson } from '../api.js'
import { mountDecisionBox } from '../decision-box.js'
import { $, $$, esc } from '../dom.js'
import { tag, typeOption } from '../format.js'
import { DOC_TYPES } from '../health.js'
import { showProgress } from '../progress.js'
import { renderCheck } from '../result.js'
import { PROJECT } from '../router.js'
import { PROFILES, isAdminView } from './profiles.js'
import { newSelfie, openCamera } from './selfie.js'

// ── Check tab ───────────────────────────────────────────────────────────
export const docTypeOptions = () => '<option value="">Detect automatically</option>' + DOC_TYPES.map((d) => typeOption(d)).join('')
// The browser's file box forgets the old choice each time, so keep our own list: every pick adds to it.
let picked = []
const IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp']
const fmtSize = (n) => (n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`)
function renderPicked() {
  const list = $('#check-files-list')
  list.innerHTML = picked.map((p, i) =>
    `<div class="file-row"><img class="file-thumb" src="${p.url}" alt="" />
      <span><b>${esc(p.file.name)}</b><small class="muted">${fmtSize(p.file.size)}</small></span>
      <label class="file-type-label">Type <select data-i="${i}" class="file-type">${docTypeOptions()}</select></label>
      <button type="button" class="link-btn" data-remove="${i}" aria-label="Remove ${esc(p.file.name)}" title="Remove">✕</button></div>`).join('')
  $$('.file-type', list).forEach((s, i) => { s.value = picked[i].type })
  $('#dropzone').classList.toggle('has-files', picked.length > 0)
}
// After a run the upload card is one line, so the result is what you see
function collapseUpload(files) {
  $('#check-done-name').textContent = files.length > 1 ? `${files.length} images checked` : `${files[0].name} checked`
  $('#check-form').classList.add('done')
}
$('#check-again').addEventListener('click', () => {
  $('#scan-dialog').close()
  picked.forEach((p) => URL.revokeObjectURL(p.url))
  picked = []
  renderPicked()
  dropFormSelfie()
  $('#check-form').classList.remove('done')
  $('#check-result').innerHTML = ''
})
function addFiles(files) {
  if (!isAdminView() && !PROFILES.length) return
  $('#check-form').classList.remove('done')
  let skipped = 0
  for (const f of files) {
    if (!IMAGE_TYPES.includes(f.type)) { skipped++; continue }
    if (!picked.some((p) => p.file.name === f.name && p.file.size === f.size && p.file.lastModified === f.lastModified)) {
      picked.push({ file: f, type: '', url: URL.createObjectURL(f) })
    }
  }
  renderPicked()
  if (skipped) $('#check-result').innerHTML = `<p class="err">${skipped} file${skipped > 1 ? 's were' : ' was'} skipped: only JPG, PNG and WebP images are accepted.</p>`
}
$('#check-files').addEventListener('change', (e) => { addFiles(e.target.files); e.target.value = '' })
const dz = $('#dropzone')
;
['dragenter', 'dragover'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add('over') }))
;
['dragleave', 'drop'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove('over') }))
dz.addEventListener('drop', (e) => addFiles(e.dataTransfer.files))
document.addEventListener('paste', (e) => {
  if (!$('#tab-check').classList.contains('active') || $('#scan-dialog').open) return
  const files = [...(e.clipboardData?.files || [])]
  if (files.length) addFiles(files)
})
$('#check-files-list').addEventListener('change', (e) => {
  if (e.target.classList.contains('file-type')) picked[Number(e.target.dataset.i)].type = e.target.value
})
$('#check-files-list').addEventListener('click', (e) => {
  const b = e.target.closest('[data-remove]')
  if (!b) return
  const [gone] = picked.splice(Number(b.dataset.remove), 1)
  URL.revokeObjectURL(gone.url)
  renderPicked()
})
// Several images of one person: wait for every check, then show how well the faces match.
async function runBatch(form, files, types, progress) {
  const fd = new FormData()
  files.forEach((f) => fd.append('images', f))
  types.forEach((t) => fd.append('doc_types', t))
  fd.append('external_ref', new FormData(form).get('external_ref') || '')
  fd.append('profile', $('#check-profile').value || '')
  fd.append('source', 'ui')
  const sent = await api('/v1/checks/batch', { method: 'POST', body: fd })
  let checks = sent.checks
  while (checks.some((c) => c.status === 'processing')) {
    progress.update(checks)
    await new Promise((r) => setTimeout(r, 1000))
    checks = await Promise.all(checks.map((c) => api(`/v1/checks/${c.id}`)))
  }
  await progress.finish(checks)
  const note = await matchFormSelfie(checks)
  const who = await api(`/v1/customers/${encodeURIComponent(sent.external_ref)}?profile=${encodeURIComponent(sent.checks[0].profile || '')}`)
  const cards = await Promise.all(checks.map(async (c) => `<div class="card">${await renderCheck(c)}</div>`))
  return `${note}${await renderMatch(who)}${cards.join('')}`
}
const MATCH_WORD = { match: 'Same person', unsure: 'Not sure, look yourself', different: 'Looks like different people' }
async function renderMatch(who) {
  const docs = who.documents
  const label = (id) => esc(docs.find((d) => d.check_id === id)?.doc_type || 'document')
  const faces = await Promise.all(docs.map((d) => (d.face_url ? imgUrl(d.face_url) : '')))
  const rows = who.face_pairs.map((p) => `<tr><td>${label(p.a)} ↔ ${label(p.b)}</td>
    <td><span class="badge b-${p.status === 'match' ? 'real' : p.status === 'unsure' ? 'pending' : 'fake'}">${p.percent}% match</span></td>
    <td>${MATCH_WORD[p.status]}</td></tr>`).join('')
  return `<div class="card"><h2>Same person?</h2>
    <div class="faces">${docs.map((d, i) => `<figure>${faces[i] ? `<img class="face-crop" src="${faces[i]}" alt="" />` : '<span class="muted">no face found</span>'}
      <figcaption>${esc(d.doc_type || 'document')}</figcaption></figure>`).join('')}</div>
    ${rows ? `<table>${rows}</table>` : '<p class="muted">At least two images with a face are needed to compare.</p>'}
    <p class="muted">The percentage is a reading aid, not a probability: 80% or more is the "same person" band
      , under 35% is "clearly different". Photos taken years apart score lower.</p></div>`
}
// The scan and its result are shown in a window over the page: #check-result is moved into it for that.
// Hiding it mid-scan puts the scan on the page, where it carries on. Closing a finished result clears it.
const scanDialog = $('#scan-dialog')
$('.detail-close', scanDialog).addEventListener('click', () => scanDialog.close())
$('#scan-again').addEventListener('click', () => { $('#check-again').click(); $('#check-files').click() })
scanDialog.addEventListener('close', () => {
  const result = $('#check-result')
  $('#check-rules').after(result)
  if (!$('.progress-card', result) && $('#check-form').classList.contains('done')) $('#check-again').click()
})
$('#check-form').addEventListener('submit', async (e) => {
  e.preventDefault()
  if (!isAdminView() && !PROFILES.length) {
    $('#check-result').innerHTML = '<p class="err">You need access to a project before running verification.</p>'
    return
  }
  const files = picked.map((p) => p.file)
  const types = picked.map((p) => p.type)
  if (!files.length) {
    $('#check-result').innerHTML = '<p class="err">Choose at least one image.</p>'
    return
  }
  const fd = new FormData()
  fd.append('image', files[0])
  fd.append('doc_type', types[0] || '')
  fd.append('external_ref', new FormData(e.target).get('external_ref') || '')
  fd.append('profile', $('#check-profile').value || '')
  fd.append('source', 'ui')
  const btn = $('button[type=submit]', e.target)
  btn.disabled = true
  fd.append('mode', 'async')
  scanDialog.append($('#check-result'))
  scanDialog.showModal()
  const progress = showProgress($('#check-result'), picked.map((p) => p.url))
  try {
    if (files.length > 1) {
      $('#check-result').innerHTML = await runBatch(e.target, files, types, progress)
      collapseUpload(files)
      if (PROJECT && fd.get('profile') !== PROJECT) $('#check-again').click()
      return
    }
    let c = await api('/v1/checks', { method: 'POST', body: fd })
    while (c.status === 'processing') {
      progress.update([c])
      await new Promise((r) => setTimeout(r, 1000))
      c = await api(`/v1/checks/${c.id}`)
    }
    await progress.finish([c])
    const note = await matchFormSelfie([c])
    $('#check-result').innerHTML = note + await renderCheck(c, '<div id="check-decision"></div>')
    mountDecisionBox($('#check-decision'), c)
    collapseUpload(files)
    if (PROJECT && fd.get('profile') !== PROJECT) $('#check-again').click()
  } catch (err) {
    $('#check-result').innerHTML = `<p class="err">${esc(err.message)}</p>`
    scanDialog.close()
  } finally {
    progress.stop()
    btn.disabled = false
  }
})
// ── Profiles ────────────────────────────────────────────────────────────

// Above the result: what this project will hold the document to
export async function showApplied() {
  const box = $('#check-rules')
  const slug = $('#check-profile').value
  if (!slug) { box.innerHTML = ''; return }
  try {
    const d = await api(`/v1/profiles/${encodeURIComponent(slug)}`)
    if ($('#check-profile').value !== slug) return
    const on = d.rules.filter((r) => r.enabled)
    const count = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`
    const list = (kind, title) => {
      const rows = on.filter((r) => r.kind === kind)
      return rows.length ? `<h3>${title}</h3><ul>${rows.map((r) => `<li>${esc(r.name)} ${r.doc_type ? tag(r.doc_type) : ''}${r.own_to_api ? ' <span class="badge b-reviewed">Project rule</span>' : ''}</li>`).join('')}</ul>` : ''
    }
    box.innerHTML = `<details class="card applied"><summary><b>${count(on.filter((r) => r.kind === 'field').length, 'field test')}</b> and
      <b>${count(on.filter((r) => r.kind === 'prompt').length, 'instruction')}</b> apply here</summary>
      ${list('field', 'Field tests')}${list('prompt', 'Instructions to the text check')}</details>`
  } catch { box.innerHTML = '' } // the check itself still works
}
$('#check-profile').addEventListener('change', showApplied)
// On the Check form: a selfie taken before the run, matched with the ID once that has been read
const SELFIE_HINT = 'Optional: matched with the photo on the ID when you run the check.'
let formSelfie = null // { session }
let madeRef = '' // a ref made up so that the selfie and the documents count as one person
const refInput = () => $('#check-form input[name="external_ref"]')
const formSelfieSay = (text) => { $('#check-selfie-msg').textContent = text }
function dropFormSelfie() {
  formSelfie = null
  if (madeRef && refInput().value === madeRef) refInput().value = '' // the next person gets a ref of their own
  madeRef = ''
  formSelfieSay(SELFIE_HINT)
  $('#check-selfie-take').textContent = 'Take selfie'
  $('#check-selfie-remove').hidden = true
}
$('#check-selfie-remove').addEventListener('click', dropFormSelfie)
$('#check-profile').addEventListener('change', dropFormSelfie)
$('#check-selfie-take').addEventListener('click', async () => {
  dropFormSelfie()
  if (!refInput().value.trim()) refInput().value = madeRef = `person-${Math.random().toString(16).slice(2, 10)}`
  try {
    const made = await newSelfie({ mode: 'selfie', external_ref: refInput().value, profile: $('#check-profile').value || null })
    openCamera(made, formSelfieSay, (s) => {
      formSelfie = { session: s.session_id }
      const live = !s.liveness ? '' : ` · ${s.liveness.status === 'live' ? 'live person' : s.liveness.status === 'suspect' ? 'may not be live' : 'liveness not checked'}`
      formSelfieSay(`Selfie taken${live}. Run the check to match it with the ID.`)
      $('#check-selfie-take').textContent = 'Retake selfie'
      $('#check-selfie-remove').hidden = false
    })
  } catch (err) { formSelfieSay(err.message) }
})
// Compare the form's selfie with the first checked document that has a photo. Returns a note when it could not.
async function matchFormSelfie(checks) {
  if (!formSelfie) return ''
  const target = checks.find((c) => c.face_url && !['selfie', 'passport_photo'].includes(c.doc_type))
  if (!target) return '<p class="err">The selfie was not compared: no photo was found on the document.</p>'
  const url = `/v1/selfie/sessions/${formSelfie.session}`
  try {
    let s = await postJson(`${url}/compare`, { id_check_id: target.id })
    for (let tries = 0; s.status === 'processing' && tries < 150; tries++) {
      await new Promise((done) => setTimeout(done, 1000))
      s = await api(url)
    }
    return ''
  } catch (err) { return `<p class="err">The selfie was not compared: ${esc(err.message)}</p>` }
}
