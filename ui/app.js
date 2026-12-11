import { scanShow } from './scan.js'
// ID Verify admin UI.
const $ = (s, el = document) => el.querySelector(s)
const $$ = (s, el = document) => [...el.querySelectorAll(s)]
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))

// ── Theme (light / dark) ────────────────────────────────────────────────
const THEME_KEY = 'id-verify-theme'
function applyTheme(theme) {
  const dark = theme === 'dark'
  document.documentElement.dataset.theme = dark ? 'dark' : 'light'
  const meta = $('meta[name="color-scheme"]')
  if (meta) meta.content = dark ? 'dark' : 'light'
  $$('[data-theme-toggle]').forEach((el) => { el.checked = dark })
  $$('[data-theme-label]').forEach((el) => { el.textContent = dark ? 'Dark' : 'Light' })
  const menuLabel = $('[data-theme-menu-label]')
  if (menuLabel) menuLabel.textContent = dark ? 'Light mode' : 'Dark mode'
}
function setTheme(theme) {
  localStorage.setItem(THEME_KEY, theme)
  applyTheme(theme)
}
applyTheme(localStorage.getItem(THEME_KEY) === 'light' ? 'light' : 'dark')
$$('[data-theme-toggle]').forEach((el) => el.addEventListener('change', (e) => setTheme(e.target.checked ? 'dark' : 'light')))
$('#menu-theme-toggle')?.addEventListener('click', () => {
  setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark')
})
const pct = (v) => (v == null ? '–' : `${Math.round(v * 100)}%`)
const when = (iso) => (iso ? new Date(iso).toLocaleString() : '')
// Flag reasons use engine names in the API; show them in plain words
const REASONS = {
  docshield_fake: 'text/content check says fake', docuguard_fake: 'image forgery check says fake',
  docshield_unavailable: 'text/content check unavailable', docuguard_unavailable: 'image forgery check unavailable',
  low_confidence_docshield: 'text/content check not sure enough', low_confidence_docuguard: 'image forgery check not sure enough',
  low_confidence_face: 'photo check not sure enough', ocr_mismatch: 'the two text readers disagree', ocr_unavailable: 'text reader unavailable', duplicate_image: 'same image sent before',
  doc_type_uncertain: 'document type unclear', doc_type_mismatch: 'text does not match the chosen type',
}
const reasonLabel = (r) => REASONS[r] || r.replace(/_/g, ' ')
// Notes are short codes, some with a value after a colon (docuguard_not_trained_for:national_id_front)
const noteLabel = (n) => n.replace(/^docshield_/, 'text_check_').replace(/^docuguard_disabled/, 'image_check_disabled').replace(/^docuguard_not_trained_for:(.+)$/, 'no trained image model for $1 yet').replace(/_/g, ' ')
const LABELS = { likely_real: 'Likely real', suspected_fake: 'Suspected fake', inconclusive: 'Inconclusive', processing: 'Processing…' }
let DOC_TYPES = []
let PROFILES = []

// ── API ─────────────────────────────────────────────────────────────────
// Signed in with a session cookie, which the browser sends by itself (images included).
async function api(path, opts = {}) {
  const res = await fetch(path, opts)
  if (res.status === 401) { showLogin(); throw new Error('Please sign in.') }
  const data = res.headers.get('content-type')?.includes('json') ? await res.json() : null
  if (!res.ok) throw new Error(typeof data?.detail === 'string' ? data.detail : JSON.stringify(data?.detail || res.statusText))
  return data
}
const putJson = (path, body) => api(path, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
const postJson = (path, body) => api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

// ── In-app modal dialogs (replaces browser confirm/alert/prompt) ────────
let activeDialog = null
function openUiDialog({ title = '', message = '', okText = 'OK', cancelText = 'Cancel', showCancel = true, danger = false, input = null }) {
  if (activeDialog) activeDialog.abort()
  const dlg = $('#ui-dialog')
  const form = $('#ui-dialog-form')
  const titleEl = $('#ui-dialog-title')
  const msgEl = $('#ui-dialog-msg')
  const fieldEl = $('#ui-dialog-field')
  const labelEl = $('#ui-dialog-label')
  const inputEl = $('#ui-dialog-input')
  const okBtn = $('#ui-dialog-ok')
  const cancelBtn = $('#ui-dialog-cancel')

  form.reset()
  titleEl.textContent = title
  titleEl.hidden = !title
  msgEl.textContent = message
  msgEl.hidden = !message

  if (input) {
    fieldEl.hidden = false
    labelEl.textContent = input.label || ''
    inputEl.type = input.type || 'text'
    inputEl.value = input.value ?? ''
    inputEl.placeholder = input.placeholder || ''
    inputEl.autocomplete = input.autocomplete || 'off'
    inputEl.required = input.required !== false
    if (input.minLength != null) inputEl.minLength = input.minLength
    else inputEl.removeAttribute('minlength')
    inputEl.disabled = false
  } else {
    fieldEl.hidden = true
    inputEl.required = false
    inputEl.removeAttribute('minlength')
    inputEl.disabled = true
  }

  okBtn.textContent = okText
  okBtn.className = danger ? 'danger' : ''
  cancelBtn.textContent = cancelText
  cancelBtn.hidden = !showCancel

  return new Promise((resolve) => {
    let accepted = false
    let settled = false
    const detach = () => {
      form.removeEventListener('submit', onSubmit)
      dlg.removeEventListener('cancel', onCancel)
      cancelBtn.removeEventListener('click', onDismiss)
      dlg.removeEventListener('click', onBackdrop)
      dlg.removeEventListener('close', onClose)
    }
    const finish = (value) => {
      if (settled) return
      settled = true
      detach()
      if (activeDialog?.finish === finish) activeDialog = null
      resolve(value)
    }
    const onSubmit = (e) => { e.preventDefault(); accepted = true; dlg.close() }
    const onCancel = () => { accepted = false }
    const onDismiss = () => { accepted = false; dlg.close() }
    const onBackdrop = (e) => { if (e.target === dlg) onDismiss() }
    const onClose = () => finish(!accepted ? (input ? null : false) : (input ? inputEl.value : true))

    activeDialog = {
      finish,
      abort: () => {
        finish(input ? null : false)
        if (dlg.open) dlg.close()
      },
    }
    form.addEventListener('submit', onSubmit)
    dlg.addEventListener('cancel', onCancel)
    cancelBtn.addEventListener('click', onDismiss)
    dlg.addEventListener('click', onBackdrop)
    dlg.addEventListener('close', onClose)
    dlg.showModal()

    if (input) inputEl.focus()
    else if (danger && showCancel) cancelBtn.focus()
    else okBtn.focus()
  })
}
const uiConfirm = (message, opts = {}) => openUiDialog({ title: 'Confirm', message, okText: 'Confirm', ...opts, showCancel: true })
const uiAlert = (message, opts = {}) => openUiDialog({ title: 'Notice', message, okText: 'OK', ...opts, showCancel: false })
const uiPrompt = ({ label = '', type = 'text', value = '', placeholder = '', autocomplete = 'off', required = true, minLength = null, ...opts } = {}) =>
  openUiDialog({ okText: 'Submit', ...opts, showCancel: true, input: { label, type, value, placeholder, autocomplete, required, minLength } })

const imgUrl = async (path) => path

// ── Tabs ────────────────────────────────────────────────────────────────
const loaders = { check: () => fetchProfiles().then(showApplied), review: loadReview, customers: loadCustomers, profiles: loadProfiles, templates: loadTemplates, training: loadTraining, models: loadModels, settings: loadSettings, account: loadAccount, users: loadUsers, activity: () => loadActivity() }
// The rail picks a section, the panel beside it lists that section's pages
function showSection(key) {
  $$('.rail-btn').forEach((x) => x.classList.toggle('active', x.dataset.section === (key === 'project' ? 'setup' : key)))
  $$('nav [data-group]').forEach((g) => { g.hidden = g.dataset.group !== key })
  $('#panel-title').textContent = $(`nav [data-group="${key}"]`).dataset.title
}
$$('.rail-btn').forEach((b) => b.addEventListener('click', () => $(`nav [data-group="${b.dataset.section}"] button:not([hidden])`).click()))
// Every page has its own address (/review, /review/<check id>, /customers/<ref>)
const inProject = (path) => (PROJECT ? `/projects/${encodeURIComponent(PROJECT)}${path}` : path)
const push = (path) => { const to = inProject(path); if (to !== location.pathname + location.search) history.pushState(null, '', to) }

// ── One project's workspace: the same pages, held to that project ──
let PROJECT = ''
const WS_PAGES = [['dashboard', 'Overview'], ['check', 'Verify'], ['results', 'Checks'], ['review', 'Review'], ['customers', 'Customers'],
  ['reports', 'Reports'], ['rules', 'Rules'], ['api', 'API & keys']]
const wsTab = (page) => (page === 'rules' || page === 'api' ? 'profiles' : page)
const wsPage = () => $('nav [data-ptab].active')?.dataset.ptab || 'dashboard'
function mountWorkspaceNav() {
  const group = document.createElement('div')
  Object.assign(group.dataset, { group: 'project', title: 'Project' })
  group.hidden = true
  const icon = (page) => $(`nav [data-tab="${page === 'api' ? 'profiles' : page}"] svg`).outerHTML
  group.innerHTML = '<button type="button" id="ws-back">← All projects</button><select id="ws-switch" aria-label="Project"></select>' +
    WS_PAGES.map(([page, label]) => `<button type="button" data-ptab="${page}">${icon(page)}${label}</button>`).join('')
  $('nav').append(group)
  $('#ws-back').addEventListener('click', () => $('nav [data-tab="profiles"]').click())
  $('#ws-switch').addEventListener('change', (e) => goProject(e.target.value, wsPage()))
  $$('[data-ptab]', group).forEach((b) => b.addEventListener('click', () => goProject(PROJECT, b.dataset.ptab)))
}
function setProject(slug) {
  if (slug === PROJECT) return
  PROJECT = slug
  $('#profile-detail').innerHTML = ''
  // nothing of the last project stays on screen
  for (const id of ['review-list', 'review-detail', 'customer-list', 'customer-detail', 'dash-body', 'results-body', 'report-body']) $(`#${id}`).innerHTML = ''
  resultsOffset = 0
  $('#review-profile').value = ''
  $('#check-profile-label').hidden = !!slug
  if ($('#check-form').classList.contains('done') && !$('#check-result .progress-card')) $('#check-again').click()
}
function goProject(slug, page = 'dashboard') {
  setProject(slug)
  push(`/${page}`)
  scrollTo(0, 0)
  return openWorkspace(page)
}
async function openWorkspace(page) {
  await fetchProfiles()
  const project = PROFILES.find((p) => p.slug === PROJECT)
  if (!project) { // gone, or not theirs
    setProject('')
    history.replaceState(null, '', '/profiles')
    showPage('profiles')
    await loadProfiles()
    return
  }
  $('[data-ptab="check"]').hidden = false
  $('[data-ptab="api"]').hidden = false
  if ($(`[data-ptab="${page}"]`).hidden) { page = 'dashboard'; history.replaceState(null, '', inProject('/dashboard')) }
  $('nav [data-group="project"]').dataset.title = project.name
  $('#ws-switch').innerHTML = PROFILES.map((p) => `<option value="${esc(p.slug)}">${esc(p.name)}</option>`).join('')
  $('#ws-switch').value = PROJECT
  showPage(wsTab(page), page)
  if (wsTab(page) !== 'profiles') { await loaders[page]?.(); return }
  SELECTED_PROFILE = PROJECT
  await loadProfiles()
  await openProfile(PROJECT)
}
function showPage(tab, page = tab) {
  // An opened document or customer shows ID details too. Its own address (Back, Forward) opens it again.
  for (const page of Object.keys(DETAILS)) if (tab !== page) closeDetail(page)
  // A finished check shows someone's ID: it is cleared once left. One still running carries on.
  if (tab !== 'check' && $('#tab-check').classList.contains('active') && $('#check-form').classList.contains('done') && !$('#check-result .progress-card')) $('#check-again').click()
  const b = PROJECT ? $(`nav [data-ptab="${page}"]`) : $(`nav [data-tab="${tab}"]`)
  showSection(b.closest('[data-group]').dataset.group)
  for (const view of ['rules', 'api']) $('#tab-profiles').classList.toggle(`ws-${view}`, !!PROJECT && page === view)
  $$('nav button').forEach((x) => { x.classList.toggle('active', x === b); x.toggleAttribute('aria-current', x === b) })
  $$('.tab').forEach((t) => t.classList.toggle('active', t.id === `tab-${tab}`))
  if (tab !== 'check') $('#scan-dialog').close()
}
$$('nav button[data-tab]').forEach((b) => b.addEventListener('click', () => {
  setProject('')
  push(`/${b.dataset.tab}`)
  showPage(b.dataset.tab)
  scrollTo(0, 0) // every page shares one window scroll; Back and Forward keep the browser's own
  loaders[b.dataset.tab]?.()
}))
// Show whatever the address says: first load, Back and Forward
async function route() {
  let [, page, ...rest] = location.pathname.split('/')
  let arg = rest.join('/')
  if (page === 'register') page = '' // signed in already
  if (ME?.must_change_password) [page, arg] = ['account', ''] // nothing else works until then
  if (page === 'projects') {
    const [slug = '', inner = 'dashboard', ...more] = rest
    page = WS_PAGES.some(([p]) => p === inner) ? inner : 'dashboard'
    arg = more.join('/')
    setProject(decodeURIComponent(slug))
    await openWorkspace(page)
    if (!PROJECT) return
  } else {
    setProject('')
    // Users work inside a project: send them to the one this address belongs to
    if (!isAdminView() && !['profiles', 'account', 'dashboard', 'results', 'reports'].includes(page)) {
      await fetchProfiles()
      // with several projects, home is the overview of all of them
      if (!page && PROFILES.length > 1) { history.replaceState(null, '', '/dashboard'); return route() }
      let slug = new URLSearchParams(location.search).get('profile') || (PROFILES.length === 1 ? PROFILES[0].slug : '')
      if (page === 'review' && arg) { try { slug = (await api(`/v1/checks/${arg}`)).profile } catch { arg = '' } }
      const inner = WS_PAGES.some(([p]) => p === page) ? page : 'dashboard'
      history.replaceState(null, '', slug ? `/projects/${encodeURIComponent(slug)}/${inner}${arg ? `/${arg}` : ''}${location.search}` : '/profiles')
      return route()
    }
    if (page === 'rules' && isAdminView()) {
      history.replaceState(null, '', '/profiles/default')
      return route()
    }
    const b = $(`nav [data-tab="${CSS.escape(page)}"]`)
    if (!b || b.hidden) { // unknown, or not for this role
      [page, arg] = ['dashboard', '']
      history.replaceState(null, '', '/dashboard')
    }
    showPage(page)
    await loaders[page]?.()
    if (page === 'profiles' && arg && isAdminView()) {
      try { await openProfile(decodeURIComponent(arg), false) }
      catch (err) {
        $('#tab-profiles').classList.add('is-detail')
        $('#profile-detail').innerHTML = `<div class="detail-nav"><button type="button" class="secondary" id="p-err-back">← Back to All projects</button></div><p class="err">${esc(err.message)}</p>`
        $('#p-err-back').addEventListener('click', () => { push('/profiles'); loadProfiles() })
      }
      return
    }
    if (page === 'templates' && arg) {
      try { await openProfile(decodeURIComponent(arg), true) }
      catch (err) {
        $('#tab-templates').classList.add('is-detail')
        $('#template-detail').innerHTML = `<div class="detail-nav"><button type="button" class="secondary" id="t-err-back">← Back to Templates</button></div><p class="err">${esc(err.message)}</p>`
        $('#t-err-back').addEventListener('click', () => { push('/templates'); loadTemplates() })
      }
      return
    }
  }
  if (!arg) {
    if (page in DETAILS) closeDetail(page)
    return
  }
  const detail = page === 'review' ? $('#review-detail') : $('#customer-detail')
  try {
    if (page === 'review') await openReview(arg)
    else await openCustomer(decodeURIComponent(arg), new URLSearchParams(location.search).get('profile') || '')
  } catch (err) {
    detail.innerHTML = `<p class="err">${esc(err.message)}</p>`
    if (page in DETAILS) showDetail(page)
  }
}
addEventListener('popstate', () => { if (!document.body.classList.contains('signed-out')) route() })

// A document type as words and as a coloured tag. Front and back of a document share its colour.
const typeName = (d) => {
  if (!d) return 'All documents'
  const [, base, side] = d.match(/^(.*?)(?:_(front|back))?$/)
  const words = base.replace(/_/g, ' ').replace(/\bid\b/, 'ID')
  return words.charAt(0).toUpperCase() + words.slice(1) + (side ? ` · ${side}` : '')
}
const tag = (d) => `<span class="tag tag-${esc((d || 'all').replace(/_(front|back)$/, ''))}">${d ? esc(typeName(d)) : 'All'}</span>`
const typeOption = (d, selected) => `<option value="${esc(d)}"${selected ? ' selected' : ''}>${esc(typeName(d))}</option>`

// Face similarity (cosine) is shown and typed as a match %. Same fixed scale as match_percent in app/rules/identity.py.
const SIM_POINTS = [[0, 0], [0.12, 35], [0.35, 80], [0.7, 100]]
const scale = (v, from, to) => {
  if (v <= 0) return 0
  for (let i = 1; i < SIM_POINTS.length; i++) {
    const a = SIM_POINTS[i - 1], b = SIM_POINTS[i]
    if (v <= b[from]) return a[to] + (b[to] - a[to]) * (v - a[from]) / (b[from] - a[from])
  }
  return SIM_POINTS[SIM_POINTS.length - 1][to]
}
const simPct = (sim) => Math.round(scale(Number(sim), 0, 1))
const pctSim = (p) => Number(scale(Number(p), 1, 0).toFixed(4))
const matchText = (sim) => `${Math.round(simPct(sim))}% match`
const suffixed = (input) => `<span class="suffix">${input}<i>%</i></span>`
const SIM_SETTINGS = ['face_match_threshold', 'face_match_threshold_aged', 'face_different_threshold']

// Messages (including ones saved with older checks) name the engines: show what they do instead
const generic = (s) => String(s ?? '').replace(/DocShield/gi, 'text check').replace(/DocuGuard/gi, 'image check')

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
function showProgress(box, previews) {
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

async function loadHealth() {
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
async function pollHealth() {
  try { renderHealth(await (await fetch('/health')).json()) }
  catch { $('#health').innerHTML = pill('bad', 'Server offline', 'The page cannot reach the server') }
}
setInterval(pollHealth, 30000)

// pointing at a marker or its line under the image lights up the pair
document.addEventListener('mouseover', (e) => {
  $$('.lit').forEach((x) => x.classList.remove('lit'))
  const mark = e.target.closest('[data-mark]')
  if (mark) $$(`[data-mark="${mark.dataset.mark}"]`, mark.closest('.result')).forEach((x) => x.classList.add('lit'))
})

// Run a finished check again, optionally as another document type (a wrong type means wrong rules)
document.addEventListener('click', async (e) => {
  const button = e.target.closest('.rerun button')
  if (!button) return
  const bar = button.closest('.rerun')
  const id = bar.dataset.id
  const result = button.closest('.result')
  const decided = !!$('#check-decision', result)
  button.disabled = true
  $('.err', bar).textContent = ''
  let c
  try { c = await postJson(`/v1/checks/${id}/rerun`, { doc_type: $('select', bar).value || null }) }
  catch (err) { button.disabled = false; $('.err', bar).textContent = err.message; return }
  const box = document.createElement('div')
  result.replaceWith(box)
  const progress = showProgress(box, [c.image.url])
  try {
    while (c.status === 'processing') {
      progress.update([c])
      await new Promise((r) => setTimeout(r, 1000))
      c = await api(`/v1/checks/${id}`)
    }
    if (!box.isConnected) return // the person has moved on to another check
    if (box.closest('#review-detail')) { await loadReview(); await openReview(id); return }
    await progress.finish([c])
    box.outerHTML = await renderCheck(c, decided ? '<div id="check-decision"></div>' : '')
    if (decided) mountDecisionBox($('#check-decision'), c)
  } catch (err) {
    box.innerHTML = `<p class="err">${esc(err.message)}. The check keeps running: reload to see the result.</p>`
  } finally { progress.stop() }
})

// ── Result rendering (shared by Check and Review) ──────────────────────
document.addEventListener('click', (e) => {
  const more = e.target.closest('[data-more]')
  if (more) {
    const open = !more.previousElementSibling.classList.toggle('clamped')
    more.textContent = open ? 'Show less' : 'Show more'
    more.setAttribute('aria-expanded', open)
  }
  const jump = e.target.closest('[data-jump]')
  if (jump) $(`[data-part="${jump.dataset.jump}"]`, jump.closest('.result'))?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  const img = e.target.closest('.imgbox')
  if (img) { img.classList.toggle('zoomed'); aim(img, e) }
})
// while zoomed, the part under the pointer is the part shown
function aim(img, e) {
  const r = img.getBoundingClientRect()
  $('.zoomer', img).style.transformOrigin = `${100 * (e.clientX - r.left) / r.width}% ${100 * (e.clientY - r.top) / r.height}%`
}
document.addEventListener('pointermove', (e) => {
  const img = e.target.closest?.('.imgbox.zoomed')
  if (img) aim(img, e)
})
// What type this was judged as, and how it was decided
function typeLabel(c) {
  const d = c.rules?.doc_type
  if (c.doc_type_hint) return `<b>${esc(typeName(c.doc_type_hint))}</b>`
  if (d?.source === 'detected' && d.type) return `<b>${esc(typeName(d.type))}</b> <span title="${esc(d.evidence || '')}">(detected, ${d.confidence}% sure)</span>`
  if (d?.guess) return `type unclear (best guess ${esc(typeName(d.guess))}, ${d.confidence}% sure)`
  return 'type unknown'
}

function fmtTimings(c) {
  const t = c.timings
  const sec = (ms) => `${(ms / 1000).toFixed(1)} s`
  if (!t) return c.duration_ms != null ? sec(c.duration_ms) : ''
  const names = { type: 'Type', docshield: 'Text check', ocr: 'Text reader', docuguard: 'Image check', face: 'Photo check' }
  const parts = Object.keys(names).filter((k) => t[k] != null).map((k) => `${names[k]} ${sec(t[k])}`)
  return `<details class="timings"><summary>${sec(t.total ?? c.duration_ms)} total</summary>${parts.join(' · ')}</details>`
}

// The four things looked at, one word each; a click jumps to the details
function summaryRow(c) {
  const rules = c.rules || {}, face = rules.face
  const engine = (res, error) => (error ? 'warn' : !res ? 'off' : res.verdict === 'real' ? 'pass' : res.verdict === 'fake' ? 'fail' : 'warn')
  const worst = (issues, ok) => (issues.some((i) => i.severity === 'fail') ? 'fail' : issues.some((i) => i.severity === 'warn') ? 'warn' : ok)
  const ruleIssues = [...(rules.fields?.issues || []), ...(rules.confidence?.issues || []), ...(rules.doc_type?.issues || []), ...(rules.identity?.issues || [])]
  if (rules.duplicates?.matches?.some((m) => m.other_customer)) ruleIssues.push({ severity: 'warn' })
  const items = [['text', 'Text', engine(c.docshield, c.docshield_error)], ['image', 'Image', engine(c.docuguard, c.docuguard_error)],
    ['photo', 'Photo', !face ? 'off' : worst(face.issues || [], face.status === 'found' ? 'pass' : face.status === 'unavailable' ? 'warn' : 'off')],
    ['rules', 'Rules', worst(ruleIssues, 'pass')]]
  const word = { pass: 'Pass', fail: 'Fail', warn: 'Check', off: 'Not run' }
  return `<div class="sumrow">${items.map(([key, name, s]) =>
    `<button type="button" class="ghost sum s-${s}" data-jump="${key}"><span>${name}</span><b>${word[s]}</b></button>`).join('')}</div>`
}

async function renderCheck(c, slot = '') {
  const src = await imgUrl(c.image.url)
  const faceSrc = c.face_url ? await imgUrl(c.face_url) : ''
  const ds = c.docshield, dg = c.docuguard
  const marks = ds?.regions || []
  const regions = marks.map((r, i) =>
    `<div class="region" data-mark="${i}" style="left:${r.left}%;top:${r.top}%;width:${r.width}%;height:${r.height}%" title="${esc(`${r.label}: ${r.reason}`)}"><span>${i + 1}</span></div>`).join('')
  const legend = marks.length ? `<ol class="legend">${marks.map((r, i) => `<li data-mark="${i}"><span>${i + 1}</span><div><b>${esc(r.label)}</b>${r.reason ? `<small>${esc(r.reason)}</small>` : ''}</div></li>`).join('')}</ol>` : ''
  const list = (items) => (items?.length ? `<ul>${items.map((i) => `<li>${esc(i)}</li>`).join('')}</ul>` : '<p class="muted">none</p>')
  const stage = (name, s) => (s ? `<tr><td>${name}</td><td>${esc(String(s.predicted).replace(/_/g, ' '))}</td><td>${pct(s.confidence)}</td>${isAdminView() ? `<td class="muted">${esc(s.model)}</td>` : ''}</tr>` : '')

  return `
  <div class="result card">
    <div class="result-top">
      <div class="verdict v-${c.verdict}">
        <div class="verdict-main"><span class="verdict-title">${LABELS[c.verdict] || c.verdict}</span>${c.flagged ? '<span class="verdict-flag">Flagged for review</span>' : ''}</div>
        ${c.flag_reasons.length || c.notes.length ? `<div class="chips">${c.flag_reasons.map((r) => `<span class="chip">${esc(reasonLabel(r))}</span>`).join('')}${c.notes.map((n) => `<span class="chip chip-note">${esc(noteLabel(n))}</span>`).join('')}</div>` : ''}
        <div class="verdict-meta">${typeLabel(c)}${c.external_ref ? ' · ref ' + esc(c.external_ref) : ''} · ${when(c.created_at)}<br>${fmtTimings(c)}</div>
        ${c.status === 'processing' ? '' : `<div class="rerun" data-id="${c.id}">
          <label>Check as <select><option value="">Detect the type again</option>${[...new Set([...DOC_TYPES, c.doc_type].filter(Boolean))].map((d) => typeOption(d, d === c.doc_type)).join('')}</select></label>
          <button type="button" class="secondary">↻ Run check again</button><span class="err" role="alert"></span></div>`}
        ${summaryRow(c)}
      </div>
      ${slot}
    </div>
    <div><div class="imgbox" title="Click to zoom"><div class="zoomer"><img src="${src}" alt="document" />${regions}</div></div>${legend}</div>
    <div class="engines">
      <div class="engine" data-part="text">
        <h3>Text and content check ${ds ? `<span class="badge b-${ds.verdict}">${ds.verdict} ${ds.confidence ?? ''}%</span>` : ''}</h3>
        ${c.docshield_error ? `<p class="err">${esc(generic(c.docshield_error))}</p>` : ''}
        ${ds?.reasons_swapped ? '<p class="muted small">The model listed its reasons under the opposite heading to its verdict, so they were moved to match it.</p>' : ''}
        ${ds ? `<div class="clamped"><p>${esc(ds.summary)}</p><div class="reasons">${ds.fake_indicators?.length ? `<strong>Looks fake because</strong>${list(ds.fake_indicators)}` : ''}${ds.real_indicators?.length ? `<strong>Looks real because</strong>${list(ds.real_indicators)}` : ''}</div></div>
        <button type="button" class="link-btn" data-more aria-expanded="false">Show more</button>` : ''}
      </div>
      <div class="engine" data-part="image">
        <h3>Image forgery check ${dg ? `<span class="badge b-${dg.verdict}">${dg.verdict}${dg.binary?.confidence != null ? ' ' + Math.round(dg.binary.confidence * 100) + '%' : ''}</span>` : ''}</h3>
        ${c.docuguard_error ? `<p class="err">${esc(generic(c.docuguard_error))}</p>` : ''}
        ${dg ? `<p class="muted">Judged as <b>${esc(dg.judged_as && typeName(dg.judged_as))}</b>${dg.fallback && isAdminView() ? ' using a generic built-in model (no trained model for this type yet)' : ''}</p>
        <table><tr><th>Stage</th><th>Result</th><th>Conf.</th>${isAdminView() ? '<th>Model</th>' : ''}</tr>
        ${stage('Doc type', dg.doc_type)}${stage('Real / fake', dg.binary)}${stage('Fraud type', dg.fraud_type)}</table>` : ''}
      </div>
      ${renderRules(c.rules, ds?.fields)}
      ${renderFace(c.rules?.face, faceSrc)}
      ${renderIdentity(c.rules?.identity, c.external_ref)}
    </div>
  </div>`
}

function renderFace(face, src) {
  if (!face) return ''
  const issues = face.issues || []
  const g = face.ghost
  const body = face.status === 'unavailable' ? `<p class="err">${esc(face.error || 'The face engine did not run.')}</p>`
    : face.status === 'not_found' ? `<p class="muted">No face found${face.expects_photo ? ', but this document type carries a photo' : ''}.</p>`
    : `<div class="face-row">
         ${src ? `<img class="face-crop" src="${src}" alt="photo on the document" />` : ''}
         <div>
           <p>Photo found (${face.photo.width} px wide) · ${pct(face.photo.score)} sure it is a face
             ${face.faces_found > 1 ? ` · ${face.faces_found} faces on the document` : ''}. This is not a match with anyone.</p>
           ${g ? `<p>Ghost photo: <span class="badge b-${!g.checked ? 'reviewed' : g.match ? 'real' : 'fake'}">${!g.checked ? 'not checked' : g.match ? 'matches' : 'does not match'}</span>
             ${matchText(g.similarity)}</p>` : ''}
           <p class="muted">Stored for comparing this customer's other documents.</p>
         </div>
       </div>`
  return `
    <div class="engine" data-part="photo">
      <h3>Face</h3>
      ${issues.length ? `<ul>${issues.map((i) => `<li><span class="badge b-${SEV[i.severity]}">${i.severity}</span> ${esc(generic(i.detail))}</li>`).join('')}</ul>` : ''}
      ${body}
    </div>`
}

const SEV = { fail: 'fake', warn: 'pending', note: 'reviewed' }
const FIELD_LABELS = {
  document_kind: 'Document', full_name_en: 'Name (English)', full_name_np: 'Name (Nepali)',
  date_of_birth_ad: 'Birth date A.D.', date_of_birth_bs: 'Birth date B.S.', document_number: 'Number',
  issue_date_ad: 'Issued A.D.', issue_date_bs: 'Issued B.S.', expiry_date_ad: 'Expires A.D.',
  issuing_authority: 'Issued by', gender: 'Gender', nationality: 'Nationality',
  father_name: "Father's name", mother_name: "Mother's name", citizenship_number: 'Citizenship no.',
  grandfather_name: "Grandfather's name", birth_place: 'Birth place', foreign_passport_number: 'Foreign passport no.',
}
const STATUS_BADGE = { match: 'real', variant: 'pending', weak: 'pending', differs: 'fake', different: 'fake' }
const issueList = (issues) => (issues?.length
  ? `<ul>${issues.map((i) => `<li><span class="badge b-${SEV[i.severity]}">${i.severity}</span> ${esc(generic(i.detail))}</li>`).join('')}</ul>` : '')

function renderCardPair(p) {
  const badge = { linked: ['real', 'same card'], numbers_differ: ['fake', 'different cards?'], no_shared_number: ['reviewed', 'not comparable'] }[p.status]
  const cn = p.citizenship_number
  return `<div class="idn-doc"><strong>Other side of this card</strong> <span class="badge b-${badge[0]}">${badge[1]}</span>
    <span class="muted">${esc(p.side)} · ${when(p.created_at)}</span>
    ${cn ? `<p>Citizenship no. ${esc(cn.this)} here, ${esc(cn.other)} there</p>` : ''}
    ${p.nin_in_qr != null ? `<p>Front's NIN ${p.nin_in_qr ? 'is' : 'is not'} in the back's QR code</p>` : ''}
    ${p.status === 'no_shared_number' ? '<p class="muted">The two sides share no readable number (a National ID front has no citizenship number; its QR on the back was not read).</p>' : ''}</div>`
}

function renderIdentity(idn, ref) {
  if (!idn) return ''
  const others = idn.other_customers || {}
  const docs = idn.documents || []
  const docHtml = docs.map((d) => {
    const rows = Object.entries(d.fields || {}).map(([k, f]) =>
      `<tr><td class="muted">${FIELD_LABELS[k] || (k === 'full_name' ? 'Name' : k)}</td><td>${esc(f.this)}</td><td>${esc(f.other)}</td><td><span class="badge b-${STATUS_BADGE[f.status]}">${f.status}</span>${f.cross_script ? ' <span class="muted" title="Nepali compared with English after transliteration">(transliterated)</span>' : ''}</td></tr>`).join('')
    const face = d.face ? `<p>Face: <span class="badge b-${STATUS_BADGE[d.face.status]}">${d.face.status}</span> ${matchText(d.face.similarity)}
      · photos ${d.face.age_gap != null ? d.face.age_gap + ' years apart' : 'an unknown time apart'}</p>` : ''
    return `<div class="idn-doc"><strong>vs ${esc(d.doc_type || 'document')}</strong> <span class="muted">${when(d.created_at)}${d.review ? ' · reviewed ' + esc(d.review) : ''}</span>
      ${rows ? `<table><tr><th></th><th>This</th><th>Earlier</th><th></th></tr>${rows}</table>` : '<p class="muted">No data to compare.</p>'}${face}</div>`
  }).join('')
  return `
    <div class="engine">
      <h3>Same person?</h3>
      ${issueList(idn.issues)}
      <p class="muted">${ref ? `Compared with ${docs.length} earlier document${docs.length === 1 ? '' : 's'} of ${esc(ref)}` : 'No external ref, so no earlier documents to compare with'}
        ${idn.age_at_photo != null ? ` · holder about ${idn.age_at_photo} years old in this photo` : ''}${idn.citizenship_number ? ` · citizenship no. ${esc(idn.citizenship_number)}` : ''}</p>
      ${idn.card_pair ? renderCardPair(idn.card_pair) : ''}
      ${docHtml}
      ${others.citizenship_number ? `<p class="err">Citizenship number also sent for: ${others.citizenship_number.map((h) => esc(h.external_ref || 'no ref')).join(', ')}</p>` : ''}
      ${others.face ? `<p class="err">Same face on: ${others.face.map((h) => `${esc(h.external_ref || 'no ref')} (${matchText(h.similarity)})`).join(', ')}</p>` : ''}
    </div>`
}

const OCR_BADGE = { match: 'real', differ: 'fake', docshield_only: 'pending', ocr_only: 'pending', unconfirmed: 'pending' }
function renderOcr(o) {
  if (!o) return ''
  if (o.status === 'error') return `<strong>Two readers compared</strong><p class="err">The text reader did not answer: ${esc(o.error)}</p>`
  const label = { match: 'same', differ: 'differ', docshield_only: 'content check only', ocr_only: 'text reader only', unconfirmed: 'not used (readers disagree)' }
  const rows = o.rows.map((r) => `<tr><td class="muted">${esc(FIELD_LABELS[r.field] || r.field)}</td><td>${esc(r.docshield || '-')}</td><td>${esc(r.ocr || '-')}</td>
    <td><span class="badge b-${OCR_BADGE[r.status]}">${label[r.status]}</span>${r.status === 'differ' ? ` <span class="muted">used: ${r.used === 'docshield' ? 'content check' : 'text reader'}</span>` : ''}</td></tr>`).join('')
  return `<strong>Two readers compared</strong>${rows
    ? `<table><tr><th></th><th>Content check</th><th>Text reader</th><th></th></tr>${rows}</table>`
    : '<p class="muted">Neither reader found these fields.</p>'}`
}

function renderRules(rules, fields) {
  if (!rules) return ''
  const dup = rules.duplicates || { matches: [] }
  const mrz = rules.fields?.mrz
  const issues = [...(rules.fields?.issues || []), ...(rules.confidence?.issues || []), ...(rules.doc_type?.issues || [])]
  const dupHtml = dup.matches.length
    ? `<ul>${dup.matches.map((m) => `<li>${m.exact ? 'Same file' : `Near-identical (distance ${m.distance})`} as check
        <code>${esc(m.check_id.slice(0, 8))}</code> ${m.external_ref ? 'ref ' + esc(m.external_ref) : 'no ref'}
        ${m.other_customer ? '<b>· another customer</b>' : '· same customer'} · ${when(m.created_at)}</li>`).join('')}</ul>`
    : '<p class="muted">No earlier upload of this image.</p>'
  const mrzHtml = !mrz ? '<p class="muted">Needs the text and content check to read the document.</p>'
    : mrz.status === 'not_found' ? '<p class="muted">No machine-readable lines.</p>'
    : `<p><span class="badge b-${mrz.status === 'pass' ? 'real' : mrz.status === 'fail' ? 'fake' : 'pending'}">${mrz.status}</span>
       ${mrz.format || ''} ${mrz.checks ? Object.entries(mrz.checks).map(([k, ok]) => `${ok ? '✓' : '✗'} ${k.replace('_', ' ')}`).join(' · ') : esc(mrz.detail || '')}</p>
       ${mrz.lines ? `<pre>${mrz.lines.map(esc).join('\n')}</pre>` : ''}`
  const shown = fields ? Object.entries(FIELD_LABELS) : []
  return `
    <div class="engine" data-part="rules">
      <h3>Rule checks</h3>
      ${issues.length ? `<ul>${issues.map((i) => `<li><span class="badge b-${SEV[i.severity]}">${i.severity}</span> ${esc(generic(i.detail))}</li>`).join('')}</ul>` : ''}
      ${rules.fields?.applied?.length ? `<strong>Field tests applied</strong><ul class="rule-list">${rules.fields.applied.map((r) => `<li><span class="badge b-${r.ok ? 'real' : SEV[r.severity]}">${r.ok ? 'no problem' : 'failed'}</span> ${esc(r.name)}${r.own ? ' <span class="muted small">project rule</span>' : ''}</li>`).join('')}</ul>` : ''}
      ${rules.instructions?.length ? `<strong>Instructions given to the text check</strong><ul class="rule-list">${rules.instructions.map((n) => `<li>${esc(n)}</li>`).join('')}</ul>` : ''}
      ${rules.fields?.dates?.length ? `<strong>B.S. and A.D. dates (checked by code)</strong>${rules.fields.dates.map((d) => `<p>
        <span class="badge b-${d.match ? 'real' : d.match === false ? 'fake' : 'pending'}">${d.match ? 'same day' : d.match === false ? 'differ' : 'unreadable'}</span>
        ${d.field === 'issue_date' ? 'Issue date' : 'Birth date'}: ${esc(d.bs)} B.S.${d.bs_as_ad ? ` = ${d.bs_as_ad} A.D.` : ' could not be converted'} · printed ${d.ad} A.D.${!d.match && d.ad_as_bs ? ` <span class="muted">(expected B.S. for ${d.ad}: ${d.ad_as_bs})</span>` : ''}</p>`).join('')}` : ''}
      <strong>Duplicates</strong>${dupHtml}
      <strong>Machine-readable zone</strong>${mrzHtml}
      ${rules.qr ? `<strong>QR code</strong>${rules.qr.status === 'decoded'
        ? `<p><span class="badge b-real">read</span> ${esc(rules.qr.format)} · ${rules.qr.length} bytes
           ${Object.entries(rules.qr.numbers_in_qr || {}).map(([k, ok]) => `· ${ok ? '✓' : '✗'} ${k.replace('_', ' ')} in QR`).join(' ')}</p>
           <pre class="qr-text">${esc(rules.qr.text)}</pre>`
        : `<p class="muted">${rules.qr.status === 'unavailable' ? 'QR reader not installed.' : 'Could not be read from this photo; a closer, sharper photo of the back is needed.'}</p>`}` : ''}
      ${renderOcr(rules.ocr)}
      ${shown.length ? `<strong>Read from the document</strong><table>${shown.map(([k, l]) => `<tr><td class="muted">${l}</td><td>${esc(fields[k] || '-')}</td></tr>`).join('')}</table>` : ''}
    </div>`
}

// ── Shared Decision Box (used by Check and Review) ───────────────────────
function mountDecisionBox(container, c, { onSaved, onDeleted, savedMsg = '' } = {}) {
  const r = c.review || {}
  const reviewed = r.status === 'reviewed'
  const docType = r.doc_type || c.doc_type || c.rules?.doc_type?.guess || c.docuguard?.judged_as || ''
  const opts = [...new Set([...DOC_TYPES, docType].filter(Boolean))]
    .map((d) => typeOption(d, d === docType)).join('')
  const fraudDefault = reviewed ? (r.fraud_type || '') : (c.docuguard?.fraud_type?.predicted || '')

  const admin = !ME || ME.role === 'superadmin'
  const waiting = r.training_status === 'pending'
  const what = !admin ? 'Your decision is saved on this check. The super admin approves it before it is used for training.'
    : waiting ? 'A user made this decision. Save it (as it is, or corrected) to add the image to the training set.'
      : `Saving adds this image to the training set with your label${r.training_sample_id ? ' (already in the set; saving updates its label)' : ''}.`
  container.innerHTML = `
    <form class="card row-form decision-form">
      <div class="decision-head">
        ${reviewed
          ? `<span class="badge b-${esc(r.label)}">Saved: ${esc(r.label)}</span>
             <span>${esc(r.doc_type || '')}${r.fraud_type ? ' · ' + esc(r.fraud_type) : ''}${r.by ? ' · by ' + esc(r.by) : ''}${r.at ? ' · ' + when(r.at) : ''}</span>`
          : '<span class="badge b-pending">Not reviewed yet</span>'}
        ${savedMsg ? `<span class="ok">${esc(savedMsg)}</span>` : '<span class="decision-feedback"></span>'}
      </div>
      <label>Document type <select name="doc_type">${opts}</select></label>
      <label>Fraud type (fake only) <input name="fraud_type" value="${esc(fraudDefault)}" placeholder="e.g. face_morphing" /></label>
      <label style="flex:1">Note <input name="note" value="${esc(r.note || '')}" placeholder="optional note" /></label>
      <div class="decision-actions">
        <button type="button" class="btn-real" data-label="real">Save as Real</button>
        <button type="button" class="btn-fake" data-label="fake">Save as Fake</button>
        ${admin && waiting ? '<button type="button" class="secondary" data-reject>Do not train on it</button>' : ''}
        ${onDeleted ? '<button type="button" class="ghost-danger" data-delete>Delete</button>' : ''}
      </div>
      <p class="muted" style="width:100%;margin:0">${what}</p>
    </form>`

  const form = $('.decision-form', container)
  const feedback = $('.decision-feedback', form)
  const buttons = $$('button[data-label], button[data-delete]', form)
  const labelButtons = $$('button[data-label]', form)
  const delBtn = $('button[data-delete]', form)
  form.addEventListener('submit', (e) => e.preventDefault())

  labelButtons.forEach((btn) => btn.addEventListener('click', async () => {
    const label = btn.dataset.label
    const fd = new FormData(form)
    const body = {
      label,
      doc_type: fd.get('doc_type'),
      fraud_type: label === 'fake' ? (fd.get('fraud_type') || '').trim() || null : null,
      note: fd.get('note') || null,
      reviewer: $('#reviewer-name')?.value || localStorage.getItem('id-verify-reviewer') || null,
    }
    buttons.forEach((b) => { b.disabled = true })
    if (feedback) { feedback.className = 'decision-feedback muted'; feedback.textContent = 'Saving…' }
    try {
      const updated = await postJson(`/v1/checks/${c.id}/review`, body)
      const msg = `✓ Saved as ${label} (${admin ? 'in training set' : 'waiting for approval'})`
      mountDecisionBox(container, updated, { onSaved, onDeleted, savedMsg: msg })
      await onSaved?.(updated)
    } catch (err) {
      buttons.forEach((b) => { b.disabled = false })
      if (feedback) { feedback.className = 'decision-feedback err'; feedback.textContent = `Save failed: ${err.message}` }
    }
  }))

  $('button[data-reject]', form)?.addEventListener('click', async () => {
    try {
      const updated = await postJson(`/v1/checks/${c.id}/training/reject`, {})
      mountDecisionBox(container, updated, { onSaved, onDeleted, savedMsg: 'Kept out of the training set' })
      await onSaved?.(updated)
    } catch (err) { if (feedback) { feedback.className = 'decision-feedback err'; feedback.textContent = err.message } }
  })

  delBtn?.addEventListener('click', async () => {
    if (!await uiConfirm('Delete this check? Any training sample already saved from it will be kept.', { title: 'Delete check', okText: 'Delete check', danger: true })) return
    buttons.forEach((b) => { b.disabled = true })
    if (feedback) { feedback.className = 'decision-feedback muted'; feedback.textContent = 'Deleting…' }
    try {
      await api(`/v1/checks/${c.id}`, { method: 'DELETE' })
      await onDeleted?.(c)
    } catch (err) {
      buttons.forEach((b) => { b.disabled = false })
      if (feedback) { feedback.className = 'decision-feedback err'; feedback.textContent = `Delete failed: ${err.message}` }
    }
  })
}

// ── Check tab ───────────────────────────────────────────────────────────
const docTypeOptions = () => '<option value="">Detect automatically</option>' + DOC_TYPES.map((d) => typeOption(d)).join('')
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
;['dragenter', 'dragover'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add('over') }))
;['dragleave', 'drop'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove('over') }))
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
  const who = await api(`/v1/customers/${encodeURIComponent(sent.external_ref)}?profile=${encodeURIComponent(sent.checks[0].profile || '')}`)
  const cards = await Promise.all(checks.map(async (c) => `<div class="card">${await renderCheck(c)}</div>`))
  return `${await renderMatch(who)}${cards.join('')}`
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
    $('#check-result').innerHTML = await renderCheck(c, '<div id="check-decision"></div>')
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

// ── Review tab ──────────────────────────────────────────────────────────
$('#reviewer-name').value = localStorage.getItem('id-verify-reviewer') || ''
$('#reviewer-name').addEventListener('change', (e) => localStorage.setItem('id-verify-reviewer', e.target.value))
$('#review-filter').addEventListener('change', loadReview)
$('#review-profile').addEventListener('change', loadReview)
$('#review-refresh').addEventListener('click', loadReview)

// ── Customers ───────────────────────────────────────────────────────────
async function loadCustomers() {
  const q = $('#customer-q').value.trim()
  try {
    const { items } = await api(`/v1/customers?${new URLSearchParams({ ...(q && { q }), ...(PROJECT && { profile: PROJECT }) })}`)
    $('#customer-list').innerHTML = items.length ? items.map((c) => `
      <li data-ref="${esc(c.external_ref)}" data-profile="${esc(c.profile || '')}" tabindex="0">
        <div><b>${esc(c.external_ref)}</b>${PROFILES.length > 1 && c.profile ? ` <span class="badge b-pending">${esc(c.profile)}</span>` : ''}</div>
        <div class="muted">${c.documents} document${c.documents === 1 ? '' : 's'}${c.flagged ? ` · <span class="err">${c.flagged} flagged</span>` : ''} · ${when(c.last_at)}</div>
      </li>`).join('') : '<li class="muted">No customers yet. Send checks with an external ref.</li>'
    $$('#customer-list li[data-ref]').forEach((li) => {
      const open = () => {
        push(`/customers/${encodeURIComponent(li.dataset.ref)}${li.dataset.profile ? `?profile=${encodeURIComponent(li.dataset.profile)}` : ''}`)
        openCustomer(li.dataset.ref, li.dataset.profile)
      }
      li.addEventListener('click', open)
      li.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open() } })
    })
  } catch (err) { $('#customer-list').innerHTML = `<li class="err">${esc(err.message)}</li>` }
}

async function openCustomer(ref, profile = '') {
  $$('#customer-list li').forEach((li) => li.classList.toggle('sel', li.dataset.ref === ref && li.dataset.profile === profile))
  const v = await api(`/v1/customers/${encodeURIComponent(ref)}?profile=${encodeURIComponent(profile)}`)
  const docs = v.documents
  const faces = await Promise.all(docs.map((d) => (d.face_url ? imgUrl(d.face_url) : '')))
  const keys = Object.keys(FIELD_LABELS).filter((k) => docs.some((d) => d.fields[k]))
  const cell = (s) => (s == null ? '<td class="muted">–</td>'
    : `<td><span class="badge b-${s >= 0.35 ? 'real' : s >= 0.12 ? 'pending' : 'fake'}">${Math.round(simPct(s))}%</span></td>`)
  $('#customer-detail').innerHTML = `
    <div class="card">
      <h2>${esc(ref)}</h2>
      <table class="cust-table">
        <tr><th></th>${docs.map((d, i) => `<th>${faces[i] ? `<img class="face-crop" src="${faces[i]}" alt="" />` : '<span class="muted">no face</span>'}
          <div>${esc(d.doc_type || 'document')}</div><span class="badge b-${d.verdict}">${LABELS[d.verdict]}</span>
          <div class="muted">${when(d.created_at)}${d.age_at_photo != null ? ` · age ~${Math.round(d.age_at_photo)}` : ''}</div></th>`).join('')}</tr>
        ${keys.map((k) => `<tr><td class="muted">${FIELD_LABELS[k]}</td>${docs.map((d) => `<td>${esc(d.fields[k] || '')}</td>`).join('')}</tr>`).join('')}
      </table>
      <h3>Face match</h3>
      <table><tr><th></th>${docs.map((d) => `<th>${esc(d.doc_type || '')}</th>`).join('')}</tr>
        ${v.face_similarity.map((row, i) => `<tr><td class="muted">${esc(docs[i].doc_type || '')}</td>${row.map(cell).join('')}</tr>`).join('')}</table>
      <p class="muted">80% or more: same person. 60% is enough for photos 10+ years apart. Under 35%: clearly different.</p>
      ${docs.map((d) => (d.identity_issues.length ? `<p><b>${esc(d.doc_type || '')}</b></p>${issueList(d.identity_issues)}` : '')).join('')}
    </div>`
  showDetail('customers')
}
$('#customer-refresh').addEventListener('click', loadCustomers)

async function loadReview() {
  const f = $('#review-filter').value
  let q = f === 'pending' ? '?review_status=pending' : f === 'flagged' ? '?flagged=true' : f === 'reviewed' ? '?review_status=reviewed' : f === 'approval' ? '?training_status=pending' : ''
  const prof = $('#review-profile').value
  if (prof) q += `${q ? '&' : '?'}profile=${encodeURIComponent(prof)}`
  try {
    const { items, total } = await api(`/v1/checks${q}${q ? '&' : '?'}limit=100`)
    $('#review-list').innerHTML = items.length ? items.map((c) => `
      <li data-id="${c.id}" data-verdict="${c.verdict}" tabindex="0">
        <div><span class="badge b-${c.verdict}">${LABELS[c.verdict]}</span> <span class="badge b-${c.review.status}">${c.review.status}${c.review.label ? ': ' + c.review.label : ''}</span></div>
        <div>${c.doc_type ? tag(c.doc_type) : '<span class="tag">Type unknown</span>'}${c.doc_type_hint ? '' : ' <span class="muted small">auto</span>'} ${c.external_ref ? '· ' + esc(c.external_ref) : ''}${PROFILES.length > 1 && c.profile ? ` · <span class="badge b-pending">${esc(c.profile)}</span>` : ''}</div>
        <div class="muted">${when(c.created_at)}</div>
      </li>`).join('') + `<li class="muted">${total} total</li>` : '<li class="muted">Nothing here.</li>'
    $$('#review-list li[data-id]').forEach((li) => {
      const open = () => { push(`/review/${li.dataset.id}`); openReview(li.dataset.id) }
      li.addEventListener('click', open)
      li.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open() } })
    })
  } catch (err) { $('#review-list').innerHTML = `<li class="err">${esc(err.message)}</li>` }
}

// Review and Customers: the details open in a window over the list. Closing it takes the ID off the
// screen and the item out of the address.
const DETAILS = { review: 'review', customers: 'customer' } // page -> id prefix
function closeDetail(page) {
  const name = DETAILS[page]
  if ($(`#${name}-dialog`).open) $(`#${name}-dialog`).close()
  $(`#${name}-detail`).innerHTML = ''
  $$(`#${name}-list li`).forEach((li) => li.classList.remove('sel'))
}
function showDetail(page) {
  const dialog = $(`#${DETAILS[page]}-dialog`)
  if (!dialog.open) { dialog.showModal(); dialog.scrollTop = 0 }
}
for (const [page, name] of Object.entries(DETAILS)) {
  const dialog = $(`#${name}-dialog`)
  $('.detail-close', dialog).addEventListener('click', () => dialog.close())
  dialog.addEventListener('click', (e) => { if (e.target === dialog) dialog.close() }) // the dark area around it
  dialog.addEventListener('close', () => {
    closeDetail(page)
    if (new RegExp(`/${page}/[^/]+$`).test(location.pathname)) history.replaceState(null, '', inProject(`/${page}`))
  })
}

async function openReview(id) {
  $$('#review-list li').forEach((li) => li.classList.toggle('sel', li.dataset.id === id))
  const c = await api(`/v1/checks/${id}`)
  $('#review-detail').innerHTML = await renderCheck(c, '<div id="review-decision"></div>')
  showDetail('review')
  mountDecisionBox($('#review-decision'), c, {
    onSaved: async () => {
      await loadReview()
      $(`#review-list li[data-id="${id}"]`)?.classList.add('sel')
    },
    onDeleted: async () => {
      history.replaceState(null, '', inProject('/review'))
      closeDetail('review')
      await loadReview()
    },
  })
}

// ── Training tab ────────────────────────────────────────────────────────
let pollTimer = null

async function loadTraining() {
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

// ── Models tab ──────────────────────────────────────────────────────────
const STAGES = { doc_type: 'Document type', binary: 'Real or fake', fraud_type: 'Fraud type' }
// "vit_drivers_license_binary_15k.pth" in words: what the file does, for which document, and its network
function builtinModel(file) {
  const net = file.startsWith('resnet18') ? 'ResNet-18' : 'ViT'
  const [, doc, kind] = file.match(/^(?:vit|resnet18)_(.+?)_(document_classifier|binary|fraud_type)_/) || []
  const task = file.includes('document_classifier') ? STAGES.doc_type : STAGES[kind] || 'Other'
  return `<tr><td>${task}</td><td>${file.includes('document_classifier') || !doc ? '<span class="muted">Every document</span>' : tag(doc)}</td><td>${net}</td><td class="muted"><code>${esc(file)}</code></td></tr>`
}

async function loadModels() {
  try {
    const { builtin, trained } = await api('/v1/models')
    $('#models').innerHTML = `
      <div class="card"><h2>Trained versions</h2><p class="muted">An active version is used instead of the built-in model for that document. Accuracy is measured on images kept out of training; 50% is no better than guessing.</p>
      ${trained.length ? `<table class="data-table"><tr><th>Document</th><th>Checks</th><th>Accuracy</th><th>Samples</th><th>Created</th><th>Note</th><th>Status</th><th class="end">Action</th></tr>
      ${trained.map((m) => `<tr><td>${m.doc_type ? tag(m.doc_type) : '<span class="muted">Every document</span>'}</td><td>${STAGES[m.stage] || esc(m.stage)}</td>
        <td><b>${pct(m.val_acc)}</b>${m.val_acc < 0.8 ? ' <span class="badge b-inconclusive">low</span>' : ''}</td><td>${Number(m.num_samples).toLocaleString()}</td><td class="muted">${when(m.created_at)}</td><td class="muted">${esc(m.activation_note || '')}</td>
        <td>${m.active ? '<span class="badge b-real">Active</span>' : '<span class="muted">Off</span>'}</td>
        <td class="end">${m.active ? `<button type="button" class="secondary" data-off="${m.id}">Use built-in</button>` : `<button type="button" class="secondary" data-on="${m.id}">Activate</button>`}</td></tr>`).join('')}</table>`
        : '<p class="muted">No trained models yet. Every training run adds a version here.</p>'}
      </div>
      <div class="card"><h2>Built-in models</h2><p class="muted">Used where no trained version is active. Running on ${builtin.device === 'cpu' ? 'the processor (CPU)' : 'the graphics card'}, from <code>${esc(builtin.builtin_dir)}</code>.</p>
      ${builtin.builtin_found.length ? `<table class="data-table"><tr><th>Checks</th><th>Document</th><th>Network</th><th>File</th></tr>${builtin.builtin_found.map(builtinModel).join('')}</table>`
        : '<p class="err">None found. Set BUILTIN_MODELS_DIR.</p>'}</div>`
    $$('#models [data-on]').forEach((b) => b.addEventListener('click', async () => { await api(`/v1/models/${b.dataset.on}/activate`, { method: 'POST' }); loadModels() }))
    $$('#models [data-off]').forEach((b) => b.addEventListener('click', async () => { await api(`/v1/models/${b.dataset.off}/deactivate`, { method: 'POST' }); loadModels() }))
  } catch (err) { $('#models').innerHTML = `<p class="err">${esc(err.message)}</p>` }
}

// ── Rules tab ───────────────────────────────────────────────────────────
let RULE_OPTS = null
let EDITING = null
const form = () => $('#rule-form')

function syncRuleForm() {
  const field = form().kind.value === 'field'
  $$('.field-only').forEach((el) => { el.hidden = !field })
  $('#rule-text-label').textContent = field ? 'Message shown when the test fails' : 'Instruction'
  const op = RULE_OPTS?.ops[form().op.value]
  $('#rule-op-help').textContent = field && op ? op.help : ''
  form().pattern.disabled = !op?.needs_value
}

let FOR_PROFILE = null // set while the popup adds a rule from a template
let FOR_PROFILE_SUBMIT = null // set while adding a rule directly to a project
function resetRuleForm() {
  EDITING = null
  FOR_PROFILE = null
  FOR_PROFILE_SUBMIT = null
  form().reset()
  form().kind.disabled = false
  $('#rule-form-title').textContent = 'Add a rule'
  $('#rule-save').textContent = 'Add rule'
  $('#rule-msg').textContent = ''
  syncRuleForm()
}

// The form is a popup: open it to add or edit, close it when done
const dialog = () => $('#rule-dialog')
function newRule() { resetRuleForm(); dialog().showModal() }

function editRule(r) {
  EDITING = r
  const f = form()
  f.kind.value = r.kind; f.kind.disabled = true
  f.name.value = r.name; f.doc_type.value = r.doc_type || ''; f.text.value = r.text
  f.field.value = r.field || ''; f.op.value = r.op || 'required'; f.pattern.value = r.pattern || ''; f.severity.value = r.severity
  $('#rule-form-title').textContent = `Edit: ${r.name}`
  $('#rule-save').textContent = 'Save changes'
  $('#rule-msg').textContent = ''
  syncRuleForm()
  dialog().showModal()
}

async function loadConfidence() {
  try {
    const { items } = await api('/v1/rules/confidence')
    $('#confidence-list').innerHTML = `<table><tr><th>On</th><th>Module</th><th>Minimum %</th><th></th></tr>${items.map((i) => `<tr>
      <td><input type="checkbox" data-c-on="${i.module}" ${i.enabled ? 'checked' : ''} /></td><td>${esc(i.label)}</td>
      <td><input type="number" min="0" max="100" step="1" value="${i.min_confidence}" data-c-min="${i.module}" style="width:80px" /></td>
      <td><button class="secondary" data-c-save="${i.module}">Save</button> <span class="muted" data-c-msg="${i.module}"></span></td></tr>`).join('')}</table>`
    $$('#confidence-list [data-c-save]').forEach((b) => b.addEventListener('click', async () => {
      const m = b.dataset.cSave
      const msg = $(`[data-c-msg="${m}"]`)
      try {
        await api(`/v1/rules/confidence/${m}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ min_confidence: +$(`[data-c-min="${m}"]`).value, enabled: $(`[data-c-on="${m}"]`).checked, updated_by: $('#reviewer-name').value || null }) })
        msg.textContent = 'Saved.'
      } catch (err) { msg.textContent = err.message }
    }))
  } catch (err) { $('#confidence-list').innerHTML = `<p class="err">${esc(err.message)}</p>` }
}

function fillRuleOptions(options) {
  RULE_OPTS = options
  const known = ['citizenship', 'national_id', 'drivers_license']
  $('#rule-doc-type').innerHTML = '<option value="">All documents</option>' +
    [...known.map((d) => [d, `${typeName(d)} (front and back)`]), ...options.doc_types.map((d) => [d, typeName(d)])]
      .map(([v, l]) => `<option value="${v}">${l}</option>`).join('')
  $('#rule-op').innerHTML = Object.keys(options.ops).map((o) => `<option value="${o}">${o}</option>`).join('')
  $('#rule-fields').innerHTML = ['*', ...options.fields].map((f) => `<option value="${f}">`).join('')
}

async function loadRules() {
  loadConfidence()
  try {
    const { items, options } = await api('/v1/rules')
    RULE_OPTS = options
    fillRuleOptions(options)
    const sevBadge = (s) => `<span class="badge b-${SEV[s]}">${s}</span>`
    const row = (r) => `<tr class="${r.enabled ? '' : 'muted'}">
      <td><input type="checkbox" data-toggle="${r.id}" ${r.enabled ? 'checked' : ''} title="On / off" /></td>
      <td><b>${esc(r.name)}</b>${r.builtin ? ' <span class="badge b-reviewed">default</span>' : ''}</td>
      <td>${tag(r.doc_type)}</td>
      <td>${r.kind === 'prompt' ? esc(r.text)
        : `<code>${esc(r.field)}</code> · ${esc(r.op)}${r.pattern ? ` <code>${esc(r.pattern)}</code>` : ''}<br><span class="muted">${esc(r.text)}</span>`}</td>
      <td>${r.kind === 'field' ? sevBadge(r.severity)
        : '<span class="badge b-fake" title="The AI reader is told to answer fake and name the rule">marks as fake</span>'}</td>
      <td><button class="secondary" data-edit="${r.id}">Edit</button>${r.builtin ? '' : ` <button class="danger" data-del="${r.id}">Delete</button>`}</td></tr>`
    const tablePrompt = () => `<p class="muted warn-note">Instructions are <b>off by default</b>: with the small AI reader, a block of
      instructions can make it misread the card (it may invent values). Turn them on one at a time and compare the results. The field tests below
      are done in code and are reliable.</p>` + table('Text-based instructions', 'prompt')
    const table = (title, kind) => {
      const rows = items.filter((r) => r.kind === kind)
      return `<div class="card"><h2>${title}</h2>${rows.length
        ? `<table><tr><th>On</th><th>Name</th><th>Applies to</th><th>${kind === 'prompt' ? 'Instruction' : 'Test'}</th><th>If it fails</th><th></th></tr>${rows.map(row).join('')}</table>`
        : '<p class="muted">None yet.</p>'}</div>`
    }
    $('#rules-list').innerHTML = tablePrompt() + table('Field tests', 'field')
    $$('#rules-list [data-toggle]').forEach((c) => c.addEventListener('change', async () => {
      try { await api(`/v1/rules/${c.dataset.toggle}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled: c.checked }) }) } catch (err) { await uiAlert(err.message, { title: 'Could not update rule' }) }
      loadRules()
    }))
    $$('#rules-list [data-edit]').forEach((b) => b.addEventListener('click', () => editRule(items.find((r) => r.id === b.dataset.edit))))
    $$('#rules-list [data-del]').forEach((b) => b.addEventListener('click', async () => {
      if (!await uiConfirm('Delete this rule?', { title: 'Delete rule', okText: 'Delete rule', danger: true })) return
      try { await api(`/v1/rules/${b.dataset.del}`, { method: 'DELETE' }); loadRules() } catch (err) { await uiAlert(err.message, { title: 'Could not delete rule' }) }
    }))
    syncRuleForm()
  } catch (err) { $('#rules-list').innerHTML = `<p class="err">${esc(err.message)}</p>` }
}

form().kind.addEventListener('change', syncRuleForm)
form().op.addEventListener('change', syncRuleForm)
$('#rule-cancel').addEventListener('click', () => dialog().close())
dialog().addEventListener('close', resetRuleForm)
// a click on the dimmed backdrop closes it too
dialog().addEventListener('click', (e) => { if (e.target === dialog()) dialog().close() })
form().addEventListener('submit', async (e) => {
  e.preventDefault()
  const f = form()
  const body = { name: f.name.value, doc_type: f.doc_type.value || null, text: f.text.value }
  if (f.kind.value === 'field') Object.assign(body, { field: f.field.value, op: f.op.value, pattern: f.pattern.value || null, severity: f.severity.value })
  const msg = $('#rule-msg')
  const fromProfile = Boolean(FOR_PROFILE || FOR_PROFILE_SUBMIT)
  try {
    if (EDITING) await api(`/v1/rules/${EDITING.id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    else if (FOR_PROFILE_SUBMIT) {
      await FOR_PROFILE_SUBMIT({ ...body, kind: f.kind.value, created_by: $('#reviewer-name').value || null })
    } else {
      const made = await postJson('/v1/rules', { ...body, kind: f.kind.value, enabled: !FOR_PROFILE, created_by: $('#reviewer-name').value || null })
      if (FOR_PROFILE) await FOR_PROFILE(made)
    }
    dialog().close()
    if (!fromProfile && isAdminView() && $('#rules-list')) loadRules()
  } catch (err) { msg.textContent = err.message }
})

function mountDefaultRules(container) {
  if (!container) return
  const docOpts = '<option value="">Any</option>' + DOC_TYPES.map((d) => typeOption(d)).join('')
  container.innerHTML = `
    <p class="muted">These are the platform defaults. Every project follows them unless it overrides. Engine connections and system limits live in <b>Settings</b>.</p>
    <div class="card">
      <h2>Confidence needed to trust a "real" answer</h2>
      <p class="muted">If an engine says real but is less sure than this percentage, the check is not called likely real: it goes to staff review.</p>
      <div id="confidence-list"></div>
    </div>
    <div class="row-form" style="margin-bottom:16px"><button type="button" id="rule-new">+ Add a rule</button> <button type="button" class="secondary" id="rules-reset">Restore default rules</button><span id="rules-reset-msg" class="muted"></span></div>
    <div id="rules-list"></div>
    <div class="grid2">
      <div class="card">
        <h2>Try the field tests</h2>
        <p class="muted">Type values as they would be read from the document (JSON). Nothing is saved.</p>
        <textarea id="try-fields" rows="5">{"full_name_en": "Prabin Bhattarai", "other_numbers": ["01-000000000 (0000000000)"]}</textarea>
        <div class="row-form" style="margin-top:10px"><label>Document <select id="try-doc-type" class="doc-types">${docOpts}</select></label><button type="button" id="try-run">Run</button></div>
        <div id="try-out"></div>
      </div>
      <div class="card">
        <h2>What the AI reader is asked</h2>
        <div class="row-form"><label>Document <select id="preview-doc-type" class="doc-types">${docOpts}</select></label><button type="button" id="preview-run" class="secondary">Show</button></div>
        <pre id="preview-out" class="qr-text"></pre>
      </div>
    </div>`
  $('#rule-new', container).addEventListener('click', newRule)
  $('#rules-reset', container).addEventListener('click', async () => {
    if (!await uiConfirm('Put every default rule back as shipped? Your own rules are not changed.', { title: 'Restore default rules', okText: 'Restore defaults' })) return
    try { const r = await api('/v1/rules/reset-defaults', { method: 'POST' }); $('#rules-reset-msg', container).textContent = ` ${r.reset} defaults restored.`; loadRules() } catch (err) { $('#rules-reset-msg', container).textContent = err.message }
  })
  $('#try-run', container).addEventListener('click', async () => {
    const out = $('#try-out', container)
    try {
      const { issues } = await postJson('/v1/rules/try', { doc_type: $('#try-doc-type', container).value || null, fields: JSON.parse($('#try-fields', container).value) })
      out.innerHTML = issues.length
        ? `<ul>${issues.map((i) => `<li><span class="badge b-${SEV[i.severity]}">${i.severity}</span> ${esc(generic(i.detail))}</li>`).join('')}</ul>`
        : '<p><span class="badge b-real">pass</span> No field test failed.</p>'
    } catch (err) { out.innerHTML = `<p class="err">${esc(err.message)}</p>` }
  })
  $('#preview-run', container).addEventListener('click', async () => {
    try {
      const q = $('#preview-doc-type', container).value
      $('#preview-out', container).textContent = (await api(`/v1/rules/prompt-preview${q ? `?doc_type=${q}` : ''}`)).prompt
    } catch (err) { $('#preview-out', container).textContent = err.message }
  })
  loadRules()
}

// ── Settings tab ────────────────────────────────────────────────────────
// Rarely changed options go under "Advanced" in their card
const ADVANCED = new Set(['docshield_auth_header', 'docshield_auth_scheme', 'docshield_temperature', 'docshield_structured', 'docshield_probe_seconds',
  'ocr_timeout', 'ocr_structured', 'face_match_threshold', 'face_match_threshold_aged', 'face_different_threshold'])
const GROUPS = {
  'Text and content check': { blurb: 'Reads the document and judges it. Runs on an OpenAI-compatible server such as LM Studio.', test: '/v1/settings/test-docshield', toggle: 'docshield_enabled' },
  'Text reader (second reader / OCR)': { blurb: 'A second vision model (for example a Qwen VL) that only reads the text. Compared with the text check field by field.', test: '/v1/settings/test-ocr', toggle: 'ocr_enabled' },
  'Image forgery check': { blurb: 'Image models that look for editing and tampering. Runs on this server.', toggle: 'docuguard_enabled' },
  'Photo check (faces)': { blurb: 'Finds the holder\'s photo and compares photos across a customer\'s documents.', toggle: 'face_enabled' },
  'Limits and old data': { blurb: 'How fast one account may send checks, and how long they are kept.' },
  Email: { blurb: 'Confirms new addresses and resets forgotten passwords. Save, then send yourself a test.', test: '/v1/settings/test-email' },
  Other: { blurb: 'Uploads, duplicate detection and when a trained model goes live.' },
}

function settingField(i) {
  const id = `set-${i.key}`
  const b = { 'data-orig': i.type === 'secret' ? '' : String(i.value) }
  const attrs = (o) => Object.entries(o).map(([k, v]) => `${k}="${esc(v)}"`).join(' ')
  let input
  if (i.type === 'choice') {
    input = `<select id="${id}" name="${i.key}" ${attrs(b)}>${i.options.map((o) => `<option value="${o}" ${i.value === o ? 'selected' : ''}>${o === 'docshield' ? 'text check' : o}</option>`).join('')}</select>`
  } else if (i.type === 'bool') {
    input = `<label class="switch"><input type="checkbox" id="${id}" name="${i.key}" ${i.value ? 'checked' : ''} data-orig="${i.value}" /><span class="slider"></span></label>`
  } else if (i.type === 'secret') {
    input = `<span class="secret"><input id="${id}" name="${i.key}" type="password" autocomplete="new-password" data-orig="" placeholder="${i.is_set ? '•••••••• saved. Type to replace' : 'not set'}" />
      <button type="button" class="ghost" data-peek="${id}" title="Show what you typed">Show</button></span>`
  } else {
    if (SIM_SETTINGS.includes(i.key)) {
      const shown = simPct(i.value)
      input = suffixed(`<input id="${id}" name="${i.key}" type="number" min="0" max="100" step="any" value="${shown}" data-orig="${shown}" data-stored="${i.value}" data-sim />`)
    } else {
    const num = ['int', 'float'].includes(i.type)
    input = `<input id="${id}" name="${i.key}" ${num ? 'type="number" step="any"' : ''} value="${esc(i.value)}" ${attrs(b)} />`
    }
  }
  const src = i.from_web
    ? `<span class="badge b-reviewed">saved</span> <a href="#" data-reset="${i.key}" title="Restore the default value">Reset</a>`
    : ''
  return `<div class="set-row">
    <div class="set-label"><label for="${id}">${esc(i.label)}</label>${i.help ? `<div class="muted small">${esc(i.help)}</div>` : ''}</div>
    <div class="set-input">${input}</div>
    <div class="set-src">${src}</div></div>`
}

function settingsGroup(name, items) {
  const g = GROUPS[name] || { blurb: '' }
  const main = items.filter((i) => !ADVANCED.has(i.key) && i.key !== g.toggle)
  const adv = items.filter((i) => ADVANCED.has(i.key))
  const toggle = items.find((i) => i.key === g.toggle)
  return `<section class="card set-card" data-group="${esc(name)}">
    <div class="set-head">
      <div><h2>${esc(name)}</h2><p class="muted">${esc(g.blurb)}</p></div>
      ${toggle ? `<div class="set-switch"><span class="muted">${toggle.value ? 'In use' : 'Off'}</span>${settingField({ ...toggle, label: '', help: '' }).match(/<label class="switch">[\s\S]*?<\/label>/)[0]}</div>` : ''}
    </div>
    ${main.map(settingField).join('')}
    ${adv.length ? `<details class="set-adv"><summary>Advanced (${adv.length})</summary>${adv.map(settingField).join('')}</details>` : ''}
    ${g.test ? `<div class="set-test"><button type="button" class="secondary" data-test="${g.test}">Test the connection</button><span class="muted" data-test-out></span>
      <span class="muted small">Save first to test new values.</span></div>` : ''}
  </section>`
}

function markDirty() {
  const form = $('#settings-form')
  const changed = $$('#settings-form [name]').filter((el) => (el.type === 'checkbox' ? String(el.checked) !== el.dataset.orig : el.value !== (el.dataset.orig ?? el.value)))
  $('#set-save').disabled = changed.length === 0
  $$('#settings-form .set-switch').forEach((w) => { w.querySelector('.muted').textContent = w.querySelector('input').checked ? 'In use' : 'Off' })
  $('#set-state').textContent = changed.length ? `${changed.length} unsaved change${changed.length > 1 ? 's' : ''}` : 'All changes saved'
  form.classList.toggle('dirty', changed.length > 0)
}

const fmtBytes = (n) => (n > 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n > 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.round(n / 1e3)} KB`)
async function loadDanger() {
  try {
    const s = await api('/v1/data/summary')
    $('#danger-summary').innerHTML = `Right now: <b>${s.checks}</b> checks for <b>${s.customers}</b> customers, <b>${s.training_samples}</b> training samples, <b>${s.trained_models}</b> trained models, <b>${s.files}</b> files (${fmtBytes(s.bytes)}).`
  } catch (err) { $('#danger-summary').textContent = err.message }
}
$('#danger-confirm').addEventListener('input', () => { $('#danger-go').disabled = $('#danger-confirm').value !== 'DELETE ALL DATA' })
$('#danger-go').addEventListener('click', async () => {
  const msg = $('#danger-msg')
  if (!await uiConfirm('Delete ALL data? This cannot be undone.', { title: 'Delete all data', okText: 'Delete all data', danger: true })) return
  try {
    const r = await postJson('/v1/data/reset', { confirm: $('#danger-confirm').value, include_config: $('#danger-config').checked })
    msg.textContent = `Done: ${r.deleted.checks} checks, ${r.deleted.training_samples} samples, ${r.deleted.trained_models} trained models and ${r.files_removed} files deleted${r.config_reset ? '; rules and settings reset' : ''}.`
    $('#danger-confirm').value = ''; $('#danger-go').disabled = true
    loadDanger(); pollHealth(); if (r.config_reset) loadSettings()
  } catch (err) { msg.textContent = err.message }
})

async function loadSettings(note = '') {
  loadDanger()
  const form = $('#settings-form')
  try {
    const { items } = await api('/v1/settings')
    const groups = [...new Set(items.map((i) => i.group))]
    form.innerHTML = groups.map((g) => settingsGroup(g, items.filter((i) => i.group === g))).join('') +
      `<div class="set-bar"><span id="set-state" class="muted"></span><span id="set-msg" class="muted">${esc(note)}</span>
       <button type="button" class="secondary" id="set-discard">Discard</button><button type="submit" id="set-save" disabled>Save settings</button></div>`
    form.addEventListener('input', markDirty)
    form.addEventListener('change', markDirty)
    $('#set-discard').addEventListener('click', () => loadSettings())
    $$('#settings-form [data-peek]').forEach((b) => b.addEventListener('click', () => {
      const el = document.getElementById(b.dataset.peek)
      el.type = el.type === 'password' ? 'text' : 'password'
    }))
    $$('#settings-form [data-reset]').forEach((a) => a.addEventListener('click', async (e) => {
      e.preventDefault()
      try { await api(`/v1/settings/${a.dataset.reset}`, { method: 'DELETE' }); await loadSettings('Reset to default.'); pollHealth() } catch (err) { $('#set-msg').textContent = err.message }
    }))
    $$('#settings-form [data-test]').forEach((btn) => btn.addEventListener('click', async () => {
      const out = btn.parentElement.querySelector('[data-test-out]')
      out.textContent = 'Testing…'
      try {
        const r = await api(btn.dataset.test, { method: 'POST' })
        out.innerHTML = r.ok ? `<span class="badge b-real">working</span> answered in ${r.latency_ms} ms` : `<span class="badge b-fake">failed</span> ${esc(r.error || '')}`
      } catch (err) { out.textContent = err.message }
    }))
    markDirty()
  } catch (err) { form.innerHTML = `<p class="err">${esc(err.message)}</p>` }
}

$('#settings-form').addEventListener('submit', async (e) => {
  e.preventDefault()
  const values = {}
  $$('#settings-form [name]').forEach((el) => { values[el.name] = el.type === 'checkbox' ? String(el.checked)
    : !('sim' in el.dataset) || el.value === '' ? el.value
    : el.value === el.dataset.orig ? el.dataset.stored : String(pctSim(el.value)) })
  try {
    const r = await api('/v1/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ values, updated_by: $('#reviewer-name')?.value || null }) })
    await loadSettings(r.changed.length ? `Saved (${r.changed.length} changed).` : 'Nothing changed.')
    pollHealth()
  } catch (err) { $('#set-msg').textContent = err.message }
})


// ── Profiles ────────────────────────────────────────────────────────────

// Above the result: what this project will hold the document to
async function showApplied() {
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

async function fetchProfiles() {
  try { PROFILES = (await api('/v1/profiles')).items } catch { PROFILES = [] }
  const multi = PROFILES.length > 1
  const opts = PROFILES.map((p) => `<option value="${esc(p.slug)}">${esc(p.name)}</option>`).join('')
  const prevCheck = $('#check-profile').value
  const blocked = !isAdminView() && !PROFILES.length
  $('#check-profile').innerHTML = PROFILES.length ? opts : '<option value="">No project assigned</option>'
  if (PROFILES.some((p) => p.slug === prevCheck)) $('#check-profile').value = prevCheck
  $('#check-no-api').hidden = !blocked
  $('#dropzone').classList.toggle('disabled', blocked)
  $('#check-files').disabled = blocked
  $('#check-profile').disabled = blocked
  $('#check-form input[name="external_ref"]').disabled = blocked
  $('#check-form button[type="submit"]').disabled = blocked
  $('#review-profile').innerHTML = `<option value="">All projects</option>${opts}`
  $('#review-profile-label').hidden = !!PROJECT || !multi
  $('#check-profile-label').hidden = !!PROJECT
  if (PROJECT) { $('#check-profile').value = PROJECT; $('#review-profile').value = PROJECT }
  return PROFILES
}

let SELECTED_PROFILE = null
let ASSIGNABLE_USERS = []
const isAdminView = () => !ME || ME.role === 'superadmin'
const profileEmptyText = () => (isAdminView()
  ? 'Click a project above to inspect settings, assign access, or manage keys.'
  : (PROFILES.length ? 'Pick a project on the left.' : 'No projects assigned to you yet. Ask the superadmin for access.'))

function syncProfilesMode() {
  const admin = isAdminView()
  $('#nav-profiles-label').textContent = admin ? 'All projects' : 'My projects'
  $('#profiles-title').textContent = admin ? 'All projects' : 'My projects'
  $('#profiles-subtitle').textContent = admin
    ? 'Every project across the platform. Only superadmin can create, edit, or assign access to projects.'
    : 'Projects assigned to you by the superadmin. You can use them, manage keys, and add custom rules.'
  $('#profile-new').hidden = true
  $('#profiles-admin').hidden = !admin
  $('#profile-list').hidden = admin
  $('#profiles-split').classList.remove('split') // the editor takes the full width, under the list
}

async function fetchAssignableUsers() {
  if (!isAdminView()) return []
  try {
    const { items } = await api('/v1/users')
    ASSIGNABLE_USERS = items.filter((u) => u.role !== 'superadmin')
  } catch { ASSIGNABLE_USERS = [] }
  return ASSIGNABLE_USERS
}

const userInitials = (u) => (u.full_name || u.username || '?').trim().split(/\s+/).map((w) => w[0]).join('').slice(0, 2).toUpperCase()

function userAccessChecks(container, selected = [], { modal = false } = {}) {
  const chosen = new Set(selected)
  if (!ASSIGNABLE_USERS.length) {
    container.innerHTML = '<div class="access-empty muted small">No regular users yet. Add one under <b>System → Users</b>.</div>'
    return
  }
  const ordered = [...ASSIGNABLE_USERS].sort((a, b) => Number(chosen.has(b.username)) - Number(chosen.has(a.username)) || a.username.localeCompare(b.username))
  container.innerHTML = `<div class="access-box ${modal ? 'is-modal' : ''}">
    <div class="access-bar">
      <span class="access-summary"></span>
      <div class="access-tools">
        ${modal ? '<button type="button" class="secondary access-filter" aria-pressed="false">Assigned only</button>' : ''}
        ${modal || ordered.length > 4 ? '<input type="search" class="access-search" placeholder="Filter users…" aria-label="Filter users" />' : ''}
      </div>
    </div>
    <div class="access-list">${ordered.map((u) => {
      const on = chosen.has(u.username)
      const sub = u.full_name ? `@${esc(u.username)} · ` : ''
      return `<div class="access-row ${on ? 'is-on' : ''}" data-search="${esc(`${u.username} ${u.full_name || ''}`.toLowerCase())}">
        <label class="access-user">
          <input type="checkbox" class="access-check" value="${esc(u.username)}" ${on ? 'checked' : ''} />
          <span class="access-avatar" aria-hidden="true">${esc(userInitials(u))}</span>
          <span class="access-meta"><b>${esc(u.full_name || u.username)}</b><small class="muted">${sub}<span class="access-hint">${on ? 'Full project access' : 'No access'}</span></small></span>
        </label>
        <span class="access-badge">${on ? 'Access' : 'Off'}</span>
      </div>`
    }).join('')}</div>
  </div>`

  let onlyAssigned = false
  const applyFilter = () => {
    const q = $('.access-search', container)?.value.trim().toLowerCase() || ''
    for (const row of $$('.access-row', container)) {
      const checked = $('.access-check', row).checked
      row.hidden = (onlyAssigned && !checked) || (!!q && !row.dataset.search.includes(q))
    }
  }
  const refresh = () => {
    const rows = $$('.access-row', container)
    let count = 0
    for (const row of rows) {
      const on = $('.access-check', row).checked
      if (on) count++
      row.classList.toggle('is-on', on)
      $('.access-hint', row).textContent = on ? 'Full project access' : 'No access'
      $('.access-badge', row).textContent = on ? 'Access' : 'Off'
    }
    $('.access-summary', container).textContent = count
      ? `${count} of ${rows.length} user${rows.length === 1 ? '' : 's'} with access`
      : 'No users assigned (superadmin only)'
    applyFilter()
  }
  refresh()
  container.onchange = (e) => {
    if (e.target.matches('.access-check')) refresh()
  }
  $('.access-search', container)?.addEventListener('input', applyFilter)
  $('.access-filter', container)?.addEventListener('click', (e) => {
    onlyAssigned = !onlyAssigned
    e.currentTarget.setAttribute('aria-pressed', String(onlyAssigned))
    e.currentTarget.classList.toggle('active', onlyAssigned)
    applyFilter()
  })
}

function renderAccessSummary(users = []) {
  if (!users.length) return '<span class="badge b-platform">No users assigned (superadmin only)</span>'
  const shown = users.slice(0, 6)
  const extra = users.length - shown.length
  return `<div class="access-chips">${shown.map((u) => `<span class="access-chip"><b>${esc(u)}</b></span>`).join('')}${extra > 0 ? `<span class="badge b-platform">+${extra} more</span>` : ''}</div>`
}

let ACCESS_SAVE_HANDLER = null
$('#access-cancel').addEventListener('click', () => $('#access-dialog').close())
$('#access-modal-form').addEventListener('submit', async (e) => {
  e.preventDefault()
  if (!ACCESS_SAVE_HANDLER) return
  const btn = $('#access-save')
  const msg = $('#access-modal-msg')
  btn.disabled = true
  msg.textContent = ''
  try { await ACCESS_SAVE_HANDLER(); $('#access-dialog').close() }
  catch (err) { msg.textContent = err.message }
  finally { btn.disabled = false }
})

let KEY_DONE_HANDLER = null
$('#key-modal-copy').addEventListener('click', async (e) => {
  await navigator.clipboard?.writeText($('#key-modal-secret').textContent)
  e.target.textContent = 'Copied'
  setTimeout(() => { if (e.target.isConnected) e.target.textContent = 'Copy' }, 1500)
})
$('#key-modal-label').addEventListener('input', (e) => {
  $('#key-modal-done').textContent = e.target.value.trim() ? 'Save label & close' : 'Done'
})
$('#key-modal-form').addEventListener('submit', async (e) => {
  e.preventDefault()
  const btn = $('#key-modal-done')
  const msg = $('#key-modal-msg')
  btn.disabled = true
  msg.textContent = ''
  try {
    if (KEY_DONE_HANDLER) await KEY_DONE_HANDLER($('#key-modal-label').value.trim())
    $('#key-dialog').close()
  } catch (err) { msg.textContent = err.message }
  finally { btn.disabled = false }
})

let TEMPLATES = []
let SELECTED_TEMPLATE = null
function showTemplateList() {
  SELECTED_TEMPLATE = null
  $('#tab-templates').classList.remove('is-detail')
  $('#template-detail').innerHTML = ''
}
function showProfileList() {
  SELECTED_PROFILE = null
  $('#tab-profiles').classList.remove('is-detail')
  $('#profile-detail').innerHTML = ''
}
function goProfilePage(slug) {
  push(`/profiles/${encodeURIComponent(slug)}`)
  scrollTo(0, 0)
  return openProfile(slug, false)
}
function goTemplatePage(slug) {
  push(`/templates/${encodeURIComponent(slug)}`)
  scrollTo(0, 0)
  return openProfile(slug, true)
}

function renderTemplatesTable() {
  const q = $('#template-q').value.trim().toLowerCase()
  const items = TEMPLATES.filter((t) => !q || `${t.name} ${t.slug} ${t.changed.join(' ') || 'defaults'}`.toLowerCase().includes(q))
  $('#templates-table').innerHTML = `<table class="data-table"><thead><tr><th>Template</th><th>Overrides</th><th>Last updated</th></tr></thead><tbody>${items.map((t) => `
    <tr data-slug="${esc(t.slug)}">
      <td><b>${esc(t.name)}</b> <code class="slug">${esc(t.slug)}</code></td>
      <td class="muted">${t.changed.length ? esc(t.changed.join(', ')) : 'defaults'}</td>
      <td class="muted">${t.updated_at ? when(t.updated_at) : '–'}</td>
    </tr>`).join('') || '<tr><td colspan="3" class="muted">No template matches.</td></tr>'}</tbody></table>`
  $$('#templates-table tbody tr[data-slug]').forEach((tr) => tr.addEventListener('click', () => goTemplatePage(tr.dataset.slug)))
}

async function loadTemplates() {
  showTemplateList()
  showProfileList() // one editor at a time: it uses ids
  const { items } = await api('/v1/templates')
  TEMPLATES = items
  $('#template-preset').innerHTML = '<option value="">Nothing (the defaults)</option>' +
    items.map((t) => `<option value="${esc(t.slug)}">${esc(t.name)}</option>`).join('')
  renderTemplatesTable()
}

$('#template-q').addEventListener('input', renderTemplatesTable)
$('#template-add').addEventListener('click', () => {
  $('#template-modal-new').reset()
  $('#template-modal-msg').textContent = ''
  $('#template-dialog').showModal()
})
$('#template-cancel').addEventListener('click', () => $('#template-dialog').close())
$('#template-modal-new').addEventListener('submit', async (e) => {
  e.preventDefault()
  const f = new FormData(e.target)
  const msg = $('#template-modal-msg')
  try {
    const made = await postJson('/v1/templates', { name: f.get('name'), slug: f.get('slug') || null, preset: f.get('preset') || null })
    e.target.reset()
    msg.textContent = ''
    $('#template-dialog').close()
    await loadTemplates()
    goTemplatePage(made.slug)
  } catch (err) { msg.className = 'err'; msg.textContent = err.message }
})

function renderProfilesTable() {
  const q = $('#profile-q').value.trim().toLowerCase()
  const owner = $('#profile-owner').value
  const accessOf = (p) => (p.access_users?.length ? p.access_users : (p.owner ? [p.owner] : []))
  const items = PROFILES.filter((p) => {
    const users = accessOf(p)
    if (owner === '__platform__' && users.length) return false
    if (owner && owner !== '__platform__' && !users.includes(owner)) return false
    if (!q) return true
    return `${p.name} ${p.slug} ${users.join(' ') || 'platform'}`.toLowerCase().includes(q)
  })
  $('#profiles-table').innerHTML = `<table class="data-table"><thead><tr><th>Project</th><th>Access</th><th>Keys</th><th>Checks this month</th><th>Last used</th><th>Overrides</th></tr></thead><tbody>${items.map((p) => {
    const users = accessOf(p)
    const accessHtml = users.length
      ? `<div class="access-chips">${users.map((u) => `<span class="access-chip"><b>${esc(u)}</b></span>`).join('')}</div>`
      : '<span class="badge b-platform">Platform</span>'
    return `<tr data-slug="${esc(p.slug)}">
      <td><b>${esc(p.name)}</b> <code class="slug">${esc(p.slug)}</code>${p.is_default ? ' <span class="badge b-real">defaults</span>' : ''}</td>
      <td>${accessHtml}</td>
      <td>${num(p.keys)}</td>
      <td>${num(p.checks_this_month)}${p.checks > p.checks_this_month ? ` <span class="muted small">(${num(p.checks)} total)</span>` : ''}</td>
      <td class="muted">${p.last_used_at ? when(p.last_used_at) : 'never'}</td>
      <td class="muted">${p.changed.length ? esc(p.changed.join(', ')) : 'defaults'}</td>
    </tr>`
  }).join('') || '<tr><td colspan="6" class="muted">No project matches.</td></tr>'}</tbody></table>`
  $$('#profiles-table tbody tr[data-slug]').forEach((tr) => tr.addEventListener('click', () => goProfilePage(tr.dataset.slug)))
}

async function loadProfiles() {
  syncProfilesMode()
  if (!PROJECT) showProfileList()
  showTemplateList()
  $('#profile-detail').hidden = !isAdminView() && !PROJECT
  await fetchProfiles()
  try {
    const presets = await api('/v1/profiles/presets')
    const opts = '<option value="">Nothing (the defaults)</option>' +
      Object.entries(presets).map(([k, v]) => `<option value="${k}">${esc(v.name)}</option>`).join('')
    $('#profile-preset').innerHTML = opts
    $('#profile-modal-preset').innerHTML = opts
  } catch { /* the list still works */ }
  if (isAdminView()) {
    await fetchAssignableUsers()
    const sel = $('#profile-owner')
    const prev = sel.value
    const owners = [...new Set(PROFILES.flatMap((p) => p.access_users?.length ? p.access_users : (p.owner ? [p.owner] : [])))].sort((a, b) => a.localeCompare(b))
    sel.innerHTML = '<option value="">All users</option><option value="__platform__">Platform (no user)</option>' +
      owners.map((o) => `<option value="${esc(o)}">${esc(o)}</option>`).join('')
    if ([...sel.options].some((o) => o.value === prev)) sel.value = prev
    renderProfilesTable()
  } else {
    $('#profile-list').innerHTML = PROFILES.map((p) => `
      <li data-slug="${esc(p.slug)}"><b>${esc(p.name)}</b><button type="button">Open workspace</button></li>`).join('') || '<li class="muted">No projects assigned yet.</li>'
    $$('#profile-list li[data-slug]').forEach((li) => li.addEventListener('click', () => goProject(li.dataset.slug)))
  }
}

async function createProfileFromForm(formEl, msgEl, onDone, usersContainer = null) {
  const f = new FormData(formEl)
  const accessUsers = usersContainer ? $$('input:checked', usersContainer).map((i) => i.value) : null
  try {
    const made = await postJson('/v1/profiles', { name: f.get('name'), slug: f.get('slug') || null, preset: f.get('preset') || null, ...(accessUsers ? { access_users: accessUsers } : {}) })
    formEl.reset()
    msgEl.textContent = ''
    onDone?.()
    await loadProfiles()
    goProfilePage(made.slug)
  } catch (err) { msgEl.className = 'err'; msgEl.textContent = err.message }
}
$('#profile-new').addEventListener('submit', (e) => {
  e.preventDefault()
  createProfileFromForm(e.target, $('#profile-new-msg'))
})
$('#profile-modal-new').addEventListener('submit', (e) => {
  e.preventDefault()
  createProfileFromForm(e.target, $('#profile-modal-msg'), () => $('#profile-dialog').close(), $('#profile-modal-users'))
})
$('#profile-add').addEventListener('click', async () => {
  $('#profile-modal-new').reset()
  $('#profile-modal-msg').textContent = ''
  await fetchAssignableUsers()
  userAccessChecks($('#profile-modal-users'), [])
  $('#profile-dialog').showModal()
})
$('#profile-cancel').addEventListener('click', () => $('#profile-dialog').close())
$('#profile-q').addEventListener('input', renderProfilesTable)
$('#profile-owner').addEventListener('change', renderProfilesTable)

const barPct = (v) => (v == null ? 'no bar' : `${v}%`)
function confRow(module, c, editable = true) {
  const mode = c.off ? 'off' : c.overridden ? 'own' : 'default'
  const sel = (v, t) => `<option value="${v}" ${mode === v ? 'selected' : ''}>${t}</option>`
  return `<div class="set-row" data-conf="${module}">
    <div class="set-label"><label>${esc(c.label)}</label><div class="muted small">Default: ${barPct(c.default)}</div></div>
    <div class="set-input"><select class="p-mode" ${editable ? '' : 'disabled'}>${sel('default', 'Use the default')}${sel('own', 'Own bar')}${sel('off', 'No bar')}</select></div>
    <div class="set-input">${suffixed(`<input type="number" class="p-val" min="1" max="100" step="1" value="${c.overridden && !c.off ? c.value : (c.default ?? 80)}" ${editable && mode === 'own' ? '' : 'disabled'} />`)}</div></div>`
}
function faceRow(name, f, editable = true) {
  const label = { match_threshold: 'Same person at or above', match_threshold_aged: 'Same person (photos years apart)', different_threshold: 'Clearly different below',
    large_age_gap_years: 'Years apart that count as a large gap', ghost_min_similarity: 'Ghost photo must match at least', other_customer_threshold: 'Report the same face on another customer at' }[name]
  const years = name === 'large_age_gap_years'
  const shown = years ? f.value : simPct(f.value)
  const input = `<input type="number" class="p-val" min="${years ? f.min : 0}" max="${years ? f.max : 100}" step="any" value="${shown}" data-shown="${shown}" data-stored="${f.value}" ${editable && f.overridden ? '' : 'disabled'} />`
  return `<div class="set-row" data-face="${name}">
    <div class="set-label"><label>${label}</label><div class="muted small">Default: ${years ? f.default + ' years' : Math.round(simPct(f.default)) + '%'}</div></div>
    <div class="set-input"><select class="p-mode" ${editable ? '' : 'disabled'}><option value="default">Use the default</option><option value="own" ${f.overridden ? 'selected' : ''}>Own value</option></select></div>
    <div class="set-input">${years ? input : suffixed(input)}</div></div>`
}
// What a field test does, in words; its fields and document type follow
const OP_WORDS = { required: 'Must be filled in', no_digits: 'No digits allowed', no_placeholder: 'No placeholder values', matches: 'Must match a pattern',
  not_matches: 'Must not match a pattern', min_length: 'Minimum length', bs_ad_match: 'B.S. and A.D. dates agree', min_age_at_issue: 'Minimum age at issue' }
const SEVERITY_WORDS = { fail: 'Fails the check', warn: 'Needs a person', note: 'Note only' }
function ruleRow(r, editable = true, canDeleteOwn = false) {
  const state = r.overridden && r.enabled !== r.default_enabled ? (r.enabled ? 'on' : 'off') : 'default'
  const prompt = r.kind === 'prompt'
  const ownBadge = r.own_to_api ? ' <span class="badge b-reviewed">Project rule</span>' : ''
  const delBtn = r.own_to_api && canDeleteOwn ? `<button type="button" class="ghost-danger" data-p-rule-del="${esc(r.id)}">Remove</button>` : ''
  const about = prompt ? esc(r.text) : `${esc(OP_WORDS[r.op] || r.op || '')}${!editable && r.pattern ? ` <code>${esc(r.pattern)}</code>` : ''}`
  const hasValue = !prompt && (r.default_pattern != null || r.op === 'min_age_at_issue')
  const severity = prompt ? '' : editable
    ? `<select class="p-severity" aria-label="If it fails"><option value="">${SEVERITY_WORDS[r.default_severity] || r.default_severity} (default)</option>${Object.entries(SEVERITY_WORDS).filter(([v]) => v !== r.default_severity)
      .map(([v, words]) => `<option value="${v}" ${r.overridden && r.severity === v ? 'selected' : ''}>${words}</option>`).join('')}</select>`
    : `<span class="muted small">${SEVERITY_WORDS[r.severity] || esc(r.severity)}</span>`
  const onOff = editable
    ? `<select class="p-enabled" aria-label="Rule"><option value="default" ${state === 'default' ? 'selected' : ''}>Default (${r.default_enabled ? 'on' : 'off'})</option>
        <option value="on" ${state === 'on' ? 'selected' : ''}>On</option><option value="off" ${state === 'off' ? 'selected' : ''}>Off</option></select>`
    : `<span class="badge ${r.enabled ? 'b-real' : 'b-pending'}">${r.enabled ? 'On' : 'Off'}</span>`
  const value = hasValue && editable
    ? `<input class="p-pattern" aria-label="${r.op === 'min_age_at_issue' ? 'Minimum age' : 'Value'}" title="${r.op === 'min_age_at_issue' ? 'Minimum age' : 'Value'}" value="${esc(r.pattern ?? '')}" />` : ''
  return `<div class="rule-row" ${editable ? `data-rule="${esc(r.key)}" data-default-pattern="${esc(r.default_pattern ?? '')}" data-default-severity="${esc(r.default_severity)}"` : ''}>
    <div class="rule-about"><b>${esc(r.name)}</b>${r.doc_type ? ' ' + tag(r.doc_type) : ''}${ownBadge}<div class="muted small">${about}</div></div>
    <div class="rule-controls">${value}${severity}${onOff}${delBtn}</div></div>`
}
// Field tests first (code runs them, so they are reliable), then what the text check is told
const ruleGroups = (rules, editable, canDelete) => [['field', 'Field tests'], ['prompt', 'Instructions to the text check']].map(([kind, title]) => {
  const rows = rules.filter((r) => r.kind === kind)
  return rows.length ? `<h3 class="rule-group">${title}</h3>${rows.map((r) => ruleRow(r, editable, canDelete)).join('')}` : ''
}).join('')

// The same editor shows an API and a template: a template has the settings, but no keys or secret
async function openProfile(slug, tpl = false) {
  const admin = isAdminView()
  const base = tpl ? '/v1/templates' : '/v1/profiles'
  const thing = tpl ? 'template' : 'project'
  const detail = $(tpl ? '#template-detail' : '#profile-detail')
  const reload = tpl ? loadTemplates : loadProfiles
  $(tpl ? '#profile-detail' : '#template-detail').innerHTML = ''
  if (tpl) {
    SELECTED_TEMPLATE = slug
    SELECTED_PROFILE = null
    $('#tab-templates').classList.add('is-detail')
  } else {
    SELECTED_PROFILE = slug
    SELECTED_TEMPLATE = null
    if (!PROJECT) $('#tab-profiles').classList.add('is-detail')
  }
  const d = await api(`${base}/${encodeURIComponent(slug)}`)
  if (!tpl && admin && !d.is_default && !ASSIGNABLE_USERS.length) await fetchAssignableUsers()
  const keys = tpl ? [] : (await api(`${base}/${encodeURIComponent(slug)}/keys`)).items
  const renderKeyRows = (items) => (items.length ? items.map((k) => `<tr>
      <td><code>${esc(k.prefix)}…</code></td>
      <td>${k.label ? esc(k.label) : '<span class="muted">No label</span>'}</td>
      ${admin ? `<td class="muted">${k.created_by ? esc(k.created_by) : '–'}</td>` : ''}
      <td class="muted">${when(k.created_at)}</td>
      <td class="muted">${k.last_used_at ? when(k.last_used_at) : 'never'}</td>
      <td class="end key-actions">
        <button type="button" class="secondary p-key-edit" data-id="${k.id}" data-label="${esc(k.label || '')}">${k.label ? 'Edit label' : 'Add label'}</button>
        <button type="button" class="ghost-danger p-revoke" data-id="${k.id}">Revoke</button>
      </td></tr>`).join('')
    : `<tr><td colspan="${admin ? 6 : 5}" class="muted">No keys yet. Create one to call this project.</td></tr>`)
  const keyRows = renderKeyRows(keys)
  const canEdit = admin && (tpl || !d.is_default)
  const mayEdit = canEdit || (!admin && !d.is_default && PROFILES.some((p) => p.slug === slug))
  const readOnly = ''
  const own = d.is_default ? '<div id="default-rules-mount"></div>' : `
    <div class="card set-card"><div class="set-head"><div><h2>Confidence bars</h2><p class="muted">An engine that is less sure than the bar sends the check to review.${readOnly}</p></div></div>
      ${Object.entries(d.confidence).map(([m, c]) => confRow(m, c, mayEdit)).join('')}</div>
    <div class="card set-card"><div class="set-head"><div><h2>Face matching</h2><p class="muted">How alike two photos must be, as a match %. 80% is the usual same-person line.${readOnly}</p></div></div>
      ${Object.entries(d.face).map(([n, f]) => faceRow(n, f, mayEdit)).join('')}</div>
    <div class="card set-card"><div class="set-head"><div><h2>Rules</h2><p class="muted">Switch a rule on or off for this ${thing}, or change its value (for example the minimum age).${readOnly}</p></div>
      <button type="button" id="p-rule-new">+ Add a rule</button></div>
      ${ruleGroups(d.rules, mayEdit, !tpl)}
      <p class="muted small">A rule added here applies to this ${thing} only.</p></div>
    <div class="card set-card"><div class="set-head"><div><h2>Documents and extras</h2>${mayEdit ? '' : '<p class="muted">Only an owner can change these.</p>'}</div></div>
      <div class="set-row set-row-top"><div class="set-label"><label>Accepted document types</label><div class="muted small">None ticked = every type.</div></div>
        <div class="set-input doc-type-grid" id="p-doctypes">${d.doc_types.all.map((t) => `<label class="doc-pill"><input type="checkbox" value="${t}" ${d.doc_types.allowed.includes(t) ? 'checked' : ''} ${mayEdit ? '' : 'disabled'} /> ${tag(t)}</label>`).join('')}</div></div>
      <div class="set-row"><div class="set-label"><label for="p-ocr">Text reader (second reader)</label><div class="muted small">Default: ${d.ocr_enabled.default ? 'on' : 'off'}</div></div>
        <div class="set-input"><select id="p-ocr" ${mayEdit ? '' : 'disabled'}><option value="default">Use the default</option><option value="on" ${d.ocr_enabled.overridden && d.ocr_enabled.value ? 'selected' : ''}>On</option><option value="off" ${d.ocr_enabled.overridden && !d.ocr_enabled.value ? 'selected' : ''}>Off</option></select></div></div>
      ${tpl || !mayEdit ? '' : `<div class="set-row"><div class="set-label"><label for="p-secret">Callback secret</label><div class="muted small">Signs this project's callbacks. ${d.callback_secret_set ? 'One is set.' : 'None: the main secret is used.'} It is never shown.</div></div>
        <div class="set-input secret-wrap"><input type="password" id="p-secret" autocomplete="new-password" placeholder="${d.callback_secret_set ? 'unchanged' : 'optional'}" />
        ${d.callback_secret_set ? '<label class="check secret-clear"><input type="checkbox" id="p-secret-clear" /> Remove it</label>' : ''}</div></div>`}</div>
    ${mayEdit ? `<div class="card profile-actions-bar"><span id="p-msg" class="muted"></span><div class="row-form">
      ${canEdit ? `<button type="button" class="ghost-danger" id="p-delete">Delete ${thing}</button>` : ''}
      <button type="button" id="p-save">Save changes</button></div></div>` : ''}`
  const accessRow = !tpl && admin && !d.is_default
    ? `<div class="set-row set-row-top"><div class="set-label"><label>Users with access</label><div class="muted small">Users with access can run checks, review documents, manage their API keys, and edit project rules.</div></div>
         <div class="set-input access-summary-wrap" id="p-access-users">${renderAccessSummary(d.access_users || [])}<button type="button" class="secondary" id="p-access-edit">Manage access (${(d.access_users || []).length})</button></div></div>` : ''
  const quickSave = !d.is_default && admin
    ? `<div class="set-card-foot"><span class="p-save-msg muted small"></span><button type="button" class="p-save-trigger">Save ${thing}</button></div>` : ''
  const keysCard = tpl ? '' : `<div class="card set-card" id="p-keys-card">
      <div class="set-head">
        <div><h2>API keys</h2><p class="muted small">Send a key as the <code>X-API-Key</code> header: the key decides the project, and it can only see that project's checks and customers.</p></div>
        <button type="button" id="p-key-new">+ Create key</button>
      </div>
      <div class="table-shell"><table id="p-keys-table"><thead><tr><th>Key</th><th>Label</th>${admin ? '<th>Created by</th>' : ''}<th>Created</th><th>Last used</th><th class="end"></th></tr></thead><tbody>${keyRows}</tbody></table></div>
    </div>`
  const backBar = PROJECT ? '' : `<div class="detail-nav"><button type="button" class="secondary" id="p-back">← Back to ${tpl ? 'Templates' : 'All projects'}</button></div>`
  detail.innerHTML = `
    ${backBar}
    <div class="card set-card"><div class="set-head"><div><h2>${esc(d.name)} <code class="slug">${esc(d.slug)}</code></h2></div>${tpl || PROJECT ? '' : '<button type="button" class="secondary" id="p-open">Open workspace</button>'}</div>
      ${d.is_default ? '' : `<div class="set-row"><div class="set-label"><label for="p-name">Name</label></div><div class="set-input">${admin ? `<input id="p-name" value="${esc(d.name)}" />` : `<span>${esc(d.name)}</span>`}</div></div>`}
      ${accessRow}
      ${quickSave}
    </div>
    ${keysCard}
    <div class="p-own">${PROJECT ? '<div class="page-head"><div><h1>Rules</h1><p>Verify applies these in this project.</p></div></div>' : ''}${own}</div>`
  $('#p-back')?.addEventListener('click', () => {
    push(tpl ? '/templates' : '/profiles')
    scrollTo(0, 0)
    reload()
  })
  $('#p-open')?.addEventListener('click', () => goProject(slug))
  $('#p-access-edit')?.addEventListener('click', async () => {
    await fetchAssignableUsers()
    $('#access-modal-sub').textContent = `${d.name} · Assigned users get full access to use this project, manage their keys, and edit its rules.`
    $('#access-modal-msg').textContent = ''
    userAccessChecks($('#access-modal-users'), d.access_users || [], { modal: true })
    ACCESS_SAVE_HANDLER = async () => {
      const box = $('#access-modal-users')
      await putJson(`${base}/${encodeURIComponent(slug)}`, {
        access_users: $$('input:checked', box).map((i) => i.value),
      })
      await reload()
      await openProfile(slug, tpl)
      const freshDetail = $(tpl ? '#template-detail' : '#profile-detail')
      for (const m of [$('#p-msg', freshDetail), $('.p-save-msg', freshDetail)].filter(Boolean)) {
        m.className = 'ok p-save-msg'
        m.textContent = 'Saved'
        setTimeout(() => { if (m.isConnected) { m.textContent = ''; m.className = 'muted small p-save-msg' } }, 2500)
      }
    }
    $('#access-dialog').showModal()
  })

  const bindKeyButtons = () => {
    $$('.p-key-edit').forEach((b) => b.addEventListener('click', async () => {
      const next = await uiPrompt({ title: 'API key label', label: 'Label', value: b.dataset.label, placeholder: 'e.g. production', okText: 'Save', required: false })
      if (next === null) return
      await api(`/v1/profiles/${encodeURIComponent(slug)}/keys/${b.dataset.id}`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ label: next }),
      })
      await refreshKeys()
    }))
    $$('.p-revoke').forEach((b) => b.addEventListener('click', async () => {
      if (!await uiConfirm('Revoke this key? Anything using it stops working.', { title: 'Revoke API key', okText: 'Revoke key', danger: true })) return
      await api(`/v1/profiles/${encodeURIComponent(slug)}/keys/${b.dataset.id}`, { method: 'DELETE' })
      await loadProfiles()
      await refreshKeys()
    }))
  }
  const refreshKeys = async () => {
    const tbody = $('#p-keys-table tbody')
    if (!tbody) return
    const items = (await api(`${base}/${encodeURIComponent(slug)}/keys`)).items
    tbody.innerHTML = renderKeyRows(items)
    bindKeyButtons()
  }
  bindKeyButtons()
  $('#p-key-new')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget
    btn.disabled = true
    try {
      const k = await postJson(`/v1/profiles/${encodeURIComponent(slug)}/keys`, { label: null })
      await loadProfiles()
      await refreshKeys()
      $('#key-modal-secret').textContent = k.key
      $('#key-modal-copy').textContent = 'Copy'
      $('#key-modal-label').value = ''
      $('#key-modal-msg').textContent = ''
      $('#key-modal-done').textContent = 'Done'
      KEY_DONE_HANDLER = async (label) => {
        if (!label) return
        await api(`/v1/profiles/${encodeURIComponent(slug)}/keys/${k.id}`, {
          method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ label }),
        })
        await refreshKeys()
      }
      $('#key-dialog').showModal()
      $('#key-modal-label').focus()
    } finally { btn.disabled = false }
  })
  if (!tpl) mountApiTools(detail, slug)
  if (d.is_default) { mountDefaultRules($('#default-rules-mount', detail)); return }
  $$('[data-p-rule-del]').forEach((b) => b.addEventListener('click', async () => {
    if (!await uiConfirm('Remove this project rule?', { title: 'Remove rule', okText: 'Remove', danger: true })) return
    await api(`/v1/profiles/${encodeURIComponent(slug)}/rules/${b.dataset.pRuleDel}`, { method: 'DELETE' })
    await reload()
    openProfile(slug, tpl)
  }))
  $('#p-rule-new')?.addEventListener('click', async () => {
    const options = tpl ? (await api('/v1/rules')).options : await api('/v1/profiles/rule-options')
    fillRuleOptions(options)
    resetRuleForm()
    if (tpl) {
      FOR_PROFILE = async (rule) => {
        const ov = collect()
        ov.rules = { ...ov.rules, [rule.id]: { enabled: true } }
        try { await save(ov) } catch (err) { await api(`/v1/rules/${rule.id}`, { method: 'DELETE' }); throw err }
      }
    } else {
      FOR_PROFILE_SUBMIT = async (ruleBody) => {
        await postJson(`/v1/profiles/${encodeURIComponent(slug)}/rules`, ruleBody)
        await reload()
        openProfile(slug, false)
      }
    }
    form().kind.value = 'field'
    form().kind.disabled = tpl
    $('#rule-form-title').textContent = `Add a rule for ${d.name}`
    syncRuleForm()
    dialog().showModal()
  })
  if (!mayEdit) return
  $$('[data-conf] .p-mode, [data-face] .p-mode').forEach((s) => s.addEventListener('change', () => {
    $('.p-val', s.closest('.set-row')).disabled = s.value !== 'own'
  }))
  const collect = () => {
    const ov = {}
    const conf = {}
    $$('[data-conf]').forEach((row) => {
      const mode = $('.p-mode', row).value
      if (mode === 'own') conf[row.dataset.conf] = Number($('.p-val', row).value)
      if (mode === 'off') conf[row.dataset.conf] = false
    })
    if (Object.keys(conf).length) ov.confidence = conf
    const face = {}
    $$('[data-face]').forEach((row) => {
      if ($('.p-mode', row).value !== 'own') return
      const el = $('.p-val', row), name = row.dataset.face
      // an untouched box keeps the exact stored number, so rounding never moves it
      face[name] = el.value === el.dataset.shown ? Number(el.dataset.stored) : name === 'large_age_gap_years' ? Number(el.value) : pctSim(el.value)
    })
    if (Object.keys(face).length) ov.face = face
    const rules = {}
    $$('[data-rule]').forEach((row) => {
      const c = {}
      const en = $('.p-enabled', row).value
      if (en !== 'default') c.enabled = en === 'on'
      const pat = $('.p-pattern', row)
      if (pat && pat.value.trim() !== row.dataset.defaultPattern) c.pattern = pat.value.trim()
      const sev = $('.p-severity', row)?.value
      if (sev && sev !== row.dataset.defaultSeverity) c.severity = sev
      if (Object.keys(c).length) rules[row.dataset.rule] = c
    })
    if (Object.keys(rules).length) ov.rules = rules
    const types = $$('#p-doctypes input:checked').map((i) => i.value)
    if (types.length) ov.doc_types = types
    const ocr = $('#p-ocr').value
    if (ocr !== 'default') ov.ocr_enabled = ocr === 'on'
    if ($('#p-secret')?.value) ov.callback_secret = $('#p-secret').value
    if ($('#p-secret-clear')?.checked) ov.callback_secret = ''
    return ov
  }
  const save = async (ov) => {
    const payload = { overrides: ov, ...(admin && { name: $('#p-name').value }) }
    await putJson(`${base}/${slug}`, payload)
    await reload()
    openProfile(slug, tpl)
  }
  const runSave = async () => {
    try {
      await save(collect())
      const freshDetail = $(tpl ? '#template-detail' : '#profile-detail')
      for (const m of [$('#p-msg', freshDetail), $('.p-save-msg', freshDetail)].filter(Boolean)) {
        m.className = 'ok p-save-msg'
        m.textContent = 'Saved'
        setTimeout(() => { if (m.isConnected) { m.textContent = ''; m.className = 'muted small p-save-msg' } }, 2500)
      }
    } catch (err) {
      for (const m of [$('#p-msg', detail), $('.p-save-msg', detail)].filter(Boolean)) {
        m.className = 'err p-save-msg'
        m.textContent = err.message
      }
    }
  }
  $('#p-save')?.addEventListener('click', runSave)
  $('.p-save-trigger', detail)?.addEventListener('click', runSave)
  $('#p-delete')?.addEventListener('click', async () => {
    if (!await uiConfirm(`Delete the ${thing} "${d.name}"${tpl ? '? Projects made from it stay as they are.' : ' and its keys?'}`, { title: `Delete ${thing}`, okText: `Delete ${thing}`, danger: true })) return
    // checks and their images go too, so the name has to be typed
    const checks = tpl ? 0 : PROFILES.find((p) => p.slug === slug)?.checks || 0
    if (checks && await uiPrompt({ title: 'Delete the checks too?', label: `${checks} check(s) of this project and their images will be deleted for good. Type ${d.name} to confirm.`, okText: 'Delete everything' }) !== d.name) return
    try {
      await api(`${base}/${slug}${checks ? '?with_checks=true' : ''}`, { method: 'DELETE' })
      push(tpl ? '/templates' : '/profiles')
      scrollTo(0, 0)
      await reload()
    }
    catch (err) { $('#p-msg').className = 'err'; $('#p-msg').textContent = err.message }
  })
}

// ── Sign in and My account ──────────────────────────────────────────────
let ME = null // the signed-in user; stays null when the server has login switched off

const TIPS = [
  ['Check a document in one go', 'Text, image and photo checks run side by side, then your rules decide.'],
  ['One person, every document', 'Documents with the same reference are compared: names, birth dates and faces.'],
  ['You have the last word', 'Anything uncertain waits for review, and each decision is saved under your name.'],
]
let loginShown = false
function showLogin() {
  $('#scan-dialog').close() // it would cover the sign-in form
  document.body.classList.add('signed-out')
  $('#login').hidden = false
  if (loginShown) return
  loginShown = true
  const hour = new Date().getHours()
  $('#greet').textContent = hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening'
  let tip = 0
  let step = 0
  const showTip = (n) => {
    tip = n
    ;[$('#tip-title').textContent, $('#tip-text').textContent] = TIPS[n]
    $$('#tip-dots button').forEach((d, i) => d.classList.toggle('on', i === n))
  }
  $('#tip-dots').innerHTML = TIPS.map((_, i) => `<button type="button" aria-label="Show tip ${i + 1}"></button>`).join('')
  $$('#tip-dots button').forEach((d, i) => d.addEventListener('click', () => showTip(i)))
  showTip(0)
  const showStep = () => {
    $$('#demo-steps li').forEach((li, i) => { li.className = i < step ? 'done' : i === step ? 'busy' : '' })
    $('#demo-result').classList.toggle('on', step >= 4)
  }
  showStep()
  setInterval(() => showTip((tip + 1) % TIPS.length), 5200)
  setInterval(() => { step = (step + 1) % 7; showStep() }, 1200)
  $('#login-user').focus()
  fetch('/v1/auth/config').then((r) => r.json()).then((c) => {
    $('#forgot-switch').hidden = !c.reset_enabled || !!resetToken
    $('#signup-switch').hidden = !c.signup_enabled || !!resetToken
    if (!c.signup_enabled) return
    $('#signup-industry').insertAdjacentHTML('beforeend', c.industries.map((i) => `<option>${esc(i)}</option>`).join(''))
    $('#signin-note').textContent = 'New here? Create an account to start a 7-day free trial'
    if (location.pathname === '/register' && !resetToken) $('#signup-switch').click()
  }).catch(() => {})
}
let loginMode = 'signin' // signin | signup | forgot | reset
let resetToken = ''
const LOGIN_TEXT = {
  signin: ['Sign in to ID Verify', 'Pick up the checks waiting for you.', 'Sign in '],
  signup: ['Create your account', '7 days free, with your first project set up for you.', 'Create account '],
  forgot: ['Reset your password', 'We email you a link to choose a new one.', 'Send the link '],
  reset: ['Choose a new password', 'At least 8 characters.', 'Save the password '],
}
function setLoginMode(mode) {
  loginMode = mode
  const [title, blurb, button] = LOGIN_TEXT[mode]
  $('#login-title').textContent = title
  $('#login-title').nextElementSibling.textContent = blurb
  $('.signin-btn').firstChild.textContent = button
  // disabled as well as hidden: a hidden field must not be required
  $$('.signup-only').forEach((f) => { f.hidden = f.disabled = mode !== 'signup' })
  $$('.email-part').forEach((f) => { f.hidden = f.disabled = mode === 'reset' })
  $$('.password-part').forEach((f) => { f.hidden = f.disabled = mode === 'forgot' })
  $('#login-form').classList.toggle('registering', mode !== 'signin')
  $('#signup-switch').textContent = mode === 'signup' ? 'I already have an account' : 'Create an account'
  $('#forgot-switch').textContent = mode === 'forgot' ? 'Back to sign in' : 'Forgot your password?'
  $('#login-pass').autocomplete = mode === 'signin' ? 'current-password' : 'new-password'
  $('#login-msg').hidden = true
}
const loginNote = (text, ok = false) => {
  $('#login-msg').hidden = false
  $('#login-msg').classList.toggle('good', ok)
  $('#login-msg').textContent = text
}
$('#signup-switch').addEventListener('click', () => setLoginMode(loginMode === 'signup' ? 'signin' : 'signup'))
$('#forgot-switch').addEventListener('click', () => setLoginMode(loginMode === 'forgot' ? 'signin' : 'forgot'))

const postAuth = (path, body) => fetch(`/v1/auth/${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
const failure = async (res, otherwise) => { const { detail } = await res.json().catch(() => ({})); return typeof detail === 'string' ? detail : otherwise }
// A link from an email: /#verify=<token> or /#reset=<token>
async function openEmailLink() {
  const [, kind, token] = location.hash.match(/^#(verify|reset)=([\w-]+)$/) || []
  if (!kind) return false
  history.replaceState(null, '', '/') // the token does not stay in the address bar
  if (kind === 'reset') resetToken = token
  showLogin()
  if (kind === 'reset') setLoginMode('reset')
  else {
    const res = await postAuth('verify', { token })
    if (res.ok) loginNote('Your email is confirmed. Sign in.', true)
    else loginNote(await failure(res, 'That link did not work.'))
  }
  return true
}
$('#peek').addEventListener('click', () => {
  const p = $('#login-pass')
  p.type = p.type === 'password' ? 'text' : 'password'
  $('#peek').setAttribute('aria-label', p.type === 'password' ? 'Show password' : 'Hide password')
})
$('#login-pass').addEventListener('keyup', (e) => { $('#caps').hidden = !e.getModifierState?.('CapsLock') })

// pasted into a tab that is already open, only the part after '#' changes and nothing would load
addEventListener('hashchange', () => { if (/^#(verify|reset)=/.test(location.hash)) location.reload() })

async function start() {
  loadHealth()
  if (await openEmailLink()) return
  let me
  try { me = await api('/v1/auth/me') } catch { return } // not signed in: the form is showing
  ME = me.user
  const admin = !ME || ME.role === 'superadmin'
  $$('[data-admin]').forEach((b) => { b.hidden = !admin })
  if (!admin) {
    $$('nav [data-group="verify"] button').forEach((b) => { b.hidden = true }) // that section leaves the rail: checks are run inside a project
    $('.rail-btn[data-section="setup"]').lastChild.textContent = 'Projects'
    $('nav [data-group="setup"]').dataset.title = 'Projects'
  }
  $('#default-password').hidden = !me.default_password
  $('#must-change').hidden = !ME?.must_change_password
  if (ME) {
    $('#who').hidden = false
    const name = ME.full_name || ME.username
    const words = (ME.full_name || (ME.username.startsWith('superadmin') ? 'Super Admin' : ME.username)).trim().split(/\s+/)
    $('#who-name').textContent = (words.length > 1 ? words[0][0] + words[1][0] : words[0].slice(0, 2)).toUpperCase()
    $('#menu-name').textContent = name
    $('#menu-role').textContent = `${ME.username} · ${ME.role === 'superadmin' ? 'Superadmin' : 'User'}`
    // decisions are saved under the signed-in name
    $('#reviewer-name').value = ME.full_name || ME.username
    $('#reviewer-name').readOnly = true
  }
  // a section with nothing this person may open is not offered
  $$('.rail-btn').forEach((b) => { b.hidden = !$(`nav [data-group="${b.dataset.section}"] button:not([hidden])`) })
  syncProfilesMode()
  if (admin) fetchProfiles()
}
$$('#user-menu [data-go]').forEach((b) => b.addEventListener('click', () => {
  $('#user-menu').hidePopover()
  $(`nav [data-tab="${b.dataset.go}"]`).click()
  if (b.dataset.focus) $(`[name="${b.dataset.focus}"]`).focus()
}))

$('#login-form').addEventListener('submit', async (e) => {
  e.preventDefault()
  const f = e.target.elements
  const button = $('.signin-btn')
  button.disabled = true
  const username = f.username.value
  const password = f.password.value
  let res
  if (loginMode === 'forgot') res = await postAuth('forgot', { username })
  else if (loginMode === 'reset') res = await postAuth('reset', { token: resetToken, password })
  else if (loginMode === 'signup') res = await postAuth('signup', { username, password, ...Object.fromEntries(['full_name', 'company', 'phone', 'industry', 'password_confirmation'].map((n) => [n, f[n].value])) })
  else res = await postAuth('login', { username, password, remember: f.remember.checked })
  button.disabled = false
  if (!res.ok) return loginNote(await failure(res, loginMode === 'signin' ? 'Could not sign in.' : 'Please fill in every field.'))
  if (loginMode === 'forgot') { setLoginMode('signin'); return loginNote('If there is an account with that address, a link is on its way.', true) }
  if (loginMode === 'reset') { resetToken = ''; f.password.value = ''; setLoginMode('signin'); return loginNote('Password saved. Sign in with it.', true) }
  if (loginMode === 'signup' && (await res.json()).verify) { f.password.value = ''; setLoginMode('signin'); return loginNote('Check your email and open the link to finish signing up.', true) }
  return location.pathname === '/register' ? location.assign('/') : location.reload()
})
$('#sign-out').addEventListener('click', async () => {
  await fetch('/v1/auth/logout', { method: 'POST' })
  location.reload()
})

const say = (el, text, ok = true) => { el.className = ok ? 'ok' : 'err'; el.textContent = text }

let activityShown = 0
async function loadActivity(more = false) {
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

let USERS = []
function renderUsers() {
  const q = $('#user-q').value.trim().toLowerCase()
  const role = $('#user-role').value
  const items = USERS.filter((u) => (!role || u.role === role) && `${u.username} ${u.full_name || ''}`.toLowerCase().includes(q))
  $('#users-list').innerHTML = `<table class="data-table"><tr><th>User</th><th>Email</th><th>Role</th><th>Plan</th><th>This month</th><th>Added</th><th class="end">Actions</th></tr>${items.map((u) => `<tr>
    <td><b>${esc(u.full_name || u.username)}</b>${u.id === ME?.id ? ' <span class="muted">(you)</span>' : ''}${u.company ? `<div class="muted small">${esc(u.company)} · ${esc(u.phone || '')}</div>` : ''}</td><td>${esc(u.username)}</td>
    <td><span class="badge b-reviewed">${u.role === 'superadmin' ? 'Superadmin' : 'User'}</span></td>
    <td>${u.role === 'superadmin' ? '<span class="muted">–</span>' : `<select data-plan-user="${u.id}" aria-label="Plan for ${esc(u.username)}"><option value="">No limits</option>${PLANS.map((p) => `<option value="${p.id}" ${p.id === u.plan_id ? 'selected' : ''}>${esc(p.name)}</option>`).join('')}${u.plan_id && !PLANS.some((p) => p.id === u.plan_id) ? `<option value="${u.plan_id}" selected>${esc(u.plan)} (deleted)</option>` : ''}</select>`}</td>
    <td>${num(u.used_this_month)}${u.monthly_checks == null ? '' : ` of ${num(u.monthly_checks)}`}${u.expires_at && new Date(u.expires_at) < new Date() ? ' <span class="badge b-fake">ended</span>' : ''}</td><td class="muted">${when(u.created_at)}</td>
    <td class="end">${u.id === ME?.id ? ''
      : `<button type="button" class="secondary" data-reset-user="${u.id}">Reset password</button> <button type="button" class="ghost-danger" data-delete-user="${u.id}">Delete</button>`}</td></tr>`).join('')
    || '<tr><td colspan="7" class="muted">No user matches.</td></tr>'}</table>`
  const name = (id) => USERS.find((u) => u.id === id).username
  $$('[data-reset-user]').forEach((b) => b.addEventListener('click', () => {
    $('#reset-form').reset()
    $('#reset-form').dataset.id = b.dataset.resetUser
    $('#reset-who').textContent = `For ${name(b.dataset.resetUser)}. They are signed out everywhere.`
    $('#reset-msg').textContent = ''
    $('#reset-dialog').showModal()
  }))
  $$('[data-plan-user]').forEach((s) => s.addEventListener('change', async () => {
    try { await putJson(`/v1/users/${s.dataset.planUser}/plan`, { plan_id: s.value || null }); say($('#user-msg'), 'Plan changed.') }
    catch (err) { say($('#user-msg'), err.message, false) }
    loadUsers()
  }))
  $$('[data-delete-user]').forEach((b) => b.addEventListener('click', async () => {
    const who = name(b.dataset.deleteUser)
    const typed = await uiPrompt({ title: 'Delete user', label: `This deletes ${who}, and every project only they are in with its checks and images. It cannot be undone. Type ${who} to confirm.`, okText: 'Delete user' })
    if (typed !== who) return
    try { await api(`/v1/users/${b.dataset.deleteUser}?with_data=true`, { method: 'DELETE' }); loadUsers() }
    catch (err) { say($('#user-msg'), err.message, false) }
  }))
}
async function loadUsers() {
  try {
    ;[USERS, PLANS] = (await Promise.all([api('/v1/users'), api('/v1/plans')])).map((r) => r.items)
    $('#user-plan').innerHTML = '<option value="">No limits</option>' + PLANS.map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join('')
    renderUsers()
  } catch (err) { say($('#user-msg'), err.message, false) }
}
$('#reset-cancel').addEventListener('click', () => $('#reset-dialog').close())
$('#reset-form').addEventListener('submit', async (e) => {
  e.preventDefault()
  try {
    await postJson(`/v1/users/${e.target.dataset.id}/password`, { password: e.target.elements.password.value })
    $('#reset-dialog').close()
    say($('#user-msg'), 'Password changed.')
  } catch (err) { $('#reset-msg').textContent = err.message }
})
$('#user-q').addEventListener('input', renderUsers)
$('#user-role').addEventListener('change', renderUsers)
$('#user-add').addEventListener('click', () => { $('#user-new').reset(); $('#user-new-msg').textContent = ''; $('#user-dialog').showModal() })
$('#user-cancel').addEventListener('click', () => $('#user-dialog').close())

function loadAccount() {
  $('#account-username').value = ME?.username || ''
  $('#account-form').elements.full_name.value = ME?.full_name || ''
}

$('#account-form').addEventListener('submit', async (e) => {
  e.preventDefault()
  try { await putJson('/v1/auth/me', { full_name: e.target.elements.full_name.value }); await start(); say($('#account-msg'), 'Saved.') }
  catch (err) { say($('#account-msg'), err.message, false) }
})
$('#password-form').addEventListener('submit', async (e) => {
  e.preventDefault()
  const f = Object.fromEntries(new FormData(e.target))
  const msg = $('#password-msg')
  if (f.new_password !== f.again) return say(msg, 'The two new passwords differ.', false)
  try {
    await postJson('/v1/auth/password', { current_password: f.current_password, new_password: f.new_password })
    e.target.reset()
    $('#default-password').hidden = true
    say(msg, 'Password changed. Other devices were signed out.')
    if (ME?.must_change_password) { location.assign('/dashboard') }
  } catch (err) { say(msg, err.message, false) }
})
$('#user-new').addEventListener('submit', async (e) => {
  e.preventDefault()
  try {
    const f = Object.fromEntries(new FormData(e.target))
    const made = await postJson('/v1/users', { ...f, password: f.password || null, plan_id: f.plan_id || null, must_change_password: !!f.must_change_password })
    $('#user-dialog').close()
    say($('#user-msg'), 'User added.')
    if (made.temporary_password) await uiAlert(`Password for ${made.username}: ${made.temporary_password}\n\nCopy it now. It is not shown again.`, { title: 'User added' })
    loadUsers()
  } catch (err) { $('#user-new-msg').textContent = err.message }
})

// ── Dashboard, Results, Reports ─────────────────────────────────────────
const nepalDay = (ago = 0) => new Date(Date.now() - ago * 86400000).toLocaleDateString('en-CA', { timeZone: 'Asia/Kathmandu' })
const seconds = (ms) => (ms == null ? '–' : `${(ms / 1000).toFixed(1)} s`)
const num = (n) => Number(n || 0).toLocaleString()
const VERDICT_COLOR = { likely_real: 'var(--ok)', suspected_fake: 'var(--bad)', inconclusive: 'var(--warn)' }
const words = (v) => LABELS[v] || String(v).replace(/_/g, ' ')

async function apiOptions(select) {
  const chosen = select.value
  await fetchProfiles()
  select.innerHTML = '<option value="">All projects</option>' + PROFILES.map((p) => `<option value="${esc(p.slug)}">${esc(p.name)}</option>`).join('')
  select.value = PROJECT || (select.dataset.ws ? '' : chosen)
  select.dataset.ws = PROJECT ? '1' : ''
  select.closest('label').hidden = !!PROJECT
}
const projectName = (slug) => PROFILES.find((p) => p.slug === slug)?.name || slug
// The filter row of a page as a query string; empty boxes are left out
const query = (form) => new URLSearchParams([...new FormData(form)].filter(([, v]) => v)).toString()

const tile = (label, value, note = '') => `<div class="card tile"><span class="muted">${label}</span><b>${value}</b><span class="muted small">${note}</span></div>`
// One measure per list, so one colour; verdicts pass their status colour and always carry a name
function bars(entries, color) {
  const max = Math.max(1, ...entries.map(([, n]) => n))
  return entries.length ? entries.map(([k, n, label]) => `<div class="hbar"><span>${esc(label || k)}</span>
    <i><em style="width:${(n / max) * 100}%;background:${color?.(k) || 'var(--accent)'}"></em></i><b>${num(n)}</b></div>`).join('')
    : '<p class="muted">Nothing in this period.</p>'
}
function columns(days) {
  const max = Math.max(1, ...days.map((d) => d.documents))
  return `<div class="columns">${days.map((d) => `<i title="${d.date}: ${d.documents} documents, ${d.flagged} flagged" tabindex="0"><em style="height:${(d.documents / max) * 100}%"></em></i>`).join('')}</div>
    <div class="columns-axis muted small"><span>${days[0]?.date || ''}</span><span>busiest day: ${num(max === 1 && !days.some((d) => d.documents) ? 0 : max)}</span><span>${days[days.length - 1]?.date || ''}</span></div>`
}

async function loadDashboard() {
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

const PAGE = 50
let resultsOffset = 0
async function loadResults() {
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

async function loadReports() {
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

// ── Plans (super admin) ─────────────────────────────────────────────────
let PLANS = []
const limit = (v) => (v == null ? 'No limit' : num(v))
async function loadPlans() {
  try {
    PLANS = (await api('/v1/plans')).items
    $('#plans-list').innerHTML = `<table class="data-table"><tr><th>Plan</th><th>Checks a month</th><th>Projects</th><th>Ends after</th><th class="end">Actions</th></tr>${PLANS.map((p) => `<tr>
      <td><b>${esc(p.name)}</b></td><td>${limit(p.monthly_checks)}</td><td>${limit(p.max_apis)}</td><td>${p.trial_days ? `${p.trial_days} days` : 'Never'}</td>
      <td class="end"><button type="button" class="secondary" data-edit-plan="${p.id}">Edit</button> <button type="button" class="ghost-danger" data-delete-plan="${p.id}">Delete</button></td></tr>`).join('')
      || '<tr><td colspan="5" class="muted">No plans yet. Users without a plan have no limits.</td></tr>'}</table>`
    $$('[data-edit-plan]').forEach((b) => b.addEventListener('click', () => openPlan(PLANS.find((p) => p.id === b.dataset.editPlan))))
    $$('[data-delete-plan]').forEach((b) => b.addEventListener('click', async () => {
      if (!await uiConfirm('Delete this plan? Users who have it keep their limits.', { title: 'Delete plan', okText: 'Delete plan', danger: true })) return
      await api(`/v1/plans/${b.dataset.deletePlan}`, { method: 'DELETE' })
      loadPlans()
    }))
  } catch (err) { say($('#plans-msg'), err.message, false) }
}
function openPlan(plan) {
  const f = $('#plan-form')
  f.reset()
  f.dataset.id = plan?.id || ''
  $('#plan-title').textContent = plan ? 'Edit plan' : 'Add plan'
  for (const k of ['name', 'monthly_checks', 'max_apis', 'trial_days']) f.elements[k].value = plan?.[k] ?? ''
  $('#plan-msg').textContent = ''
  $('#plan-dialog').showModal()
}
$('#plan-add').addEventListener('click', () => openPlan())
$('#plan-cancel').addEventListener('click', () => $('#plan-dialog').close())
$('#plan-form').addEventListener('submit', async (e) => {
  e.preventDefault()
  const f = e.target.elements
  const optional = (el) => (el.value === '' ? null : Number(el.value))
  const body = { name: f.name.value, monthly_checks: optional(f.monthly_checks), max_apis: optional(f.max_apis), trial_days: optional(f.trial_days) }
  try {
    await (e.target.dataset.id ? putJson(`/v1/plans/${e.target.dataset.id}`, body) : postJson('/v1/plans', body))
    $('#plan-dialog').close()
    loadPlans()
  } catch (err) { $('#plan-msg').textContent = err.message }
})

// ── Using an API: sample code and a test request ────────────────────────
function samples(slug) {
  const url = `${location.origin}/v1/checks`
  return {
    curl: `curl -X POST ${url} \\\n  -H "X-API-Key: YOUR_API_KEY" \\\n  -F "image=@citizenship.jpg" \\\n  -F "external_ref=customer-1001"`,
    Python: `import requests\n\nwith open("citizenship.jpg", "rb") as f:\n    r = requests.post("${url}",\n                      headers={"X-API-Key": "YOUR_API_KEY"},\n                      files={"image": f},\n                      data={"external_ref": "customer-1001"},\n                      timeout=300)\nr.raise_for_status()\nprint(r.json()["verdict"], r.json()["flag_reasons"])`,
    PHP: `$ch = curl_init('${url}');\ncurl_setopt_array($ch, [\n    CURLOPT_RETURNTRANSFER => true,\n    CURLOPT_TIMEOUT => 300,\n    CURLOPT_HTTPHEADER => ['X-API-Key: YOUR_API_KEY'],\n    CURLOPT_POSTFIELDS => [\n        'image' => new CURLFile('citizenship.jpg'),\n        'external_ref' => 'customer-1001',\n    ],\n]);\n$result = json_decode(curl_exec($ch), true);`,
  }
}
function mountApiTools(detail, slug) {
  const code = samples(slug)
  const card = document.createElement('div')
  card.className = 'card set-card'
  card.innerHTML = `<div class="set-head"><div><h2>Use this project</h2><p class="muted">Send a document with one of the keys above. Add <code>mode=async</code> and a <code>callback_url</code> to be told when it is done.</p></div></div>
    <div class="chips">${Object.keys(code).map((k, i) => `<button type="button" class="${i ? 'secondary' : ''}" data-lang="${k}">${k}</button>`).join('')}
      <button type="button" class="ghost" data-copy>Copy</button></div>
    <pre class="code"></pre>
    <h3>Try it</h3>
    <form class="row-form" data-try><label>Image <input type="file" name="image" accept="image/*" required /></label>
      <label>Document type <select name="doc_type">${docTypeOptions()}</select></label><button type="submit">Send test</button></form>
    <p class="muted small">A test is a real check: it is kept with this project's checks and counts towards the monthly limit.</p>
    <div data-result></div>`
  detail.append(card)
  const pre = $('.code', card)
  const pick = (lang) => {
    pre.textContent = code[lang]
    $$('[data-lang]', card).forEach((b) => b.classList.toggle('secondary', b.dataset.lang !== lang))
  }
  pick('curl')
  $$('[data-lang]', card).forEach((b) => b.addEventListener('click', () => pick(b.dataset.lang)))
  $('[data-copy]', card).addEventListener('click', () => navigator.clipboard?.writeText(pre.textContent))
  $('[data-try]', card).addEventListener('submit', async (e) => {
    e.preventDefault()
    const out = $('[data-result]', card)
    const button = $('button[type=submit]', e.target)
    const body = new FormData(e.target)
    body.append('profile', slug)
    body.append('source', 'ui')
    button.disabled = true
    out.innerHTML = '<p class="muted">Checking… this can take a minute.</p>'
    try { out.innerHTML = await renderCheck(await api('/v1/checks', { method: 'POST', body })) }
    catch (err) { out.innerHTML = `<p class="err">${esc(err.message)}</p>` }
    button.disabled = false
  })
}

Object.assign(loaders, { dashboard: loadDashboard, results: loadResults, reports: loadReports, plans: loadPlans })

mountWorkspaceNav()
start().then(() => { if (!document.body.classList.contains('signed-out')) route() })
