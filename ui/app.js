// ID Verify admin UI.
const $ = (s, el = document) => el.querySelector(s)
const $$ = (s, el = document) => [...el.querySelectorAll(s)]
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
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
// The key is asked for only when the server has API_KEY set (see /health auth_required).
const KEY = 'id-verify-api-key'
let AUTH_REQUIRED = false
const authHeaders = () => (AUTH_REQUIRED ? { 'X-API-Key': localStorage.getItem(KEY) || '' } : {})
function askKey() {
  const k = prompt('This server needs its API key (API_KEY in the server .env):')
  if (k) { localStorage.setItem(KEY, k.trim()); location.reload() }
}

async function api(path, opts = {}) {
  const res = await fetch(path, { ...opts, headers: { ...authHeaders(), ...(opts.headers || {}) } })
  if (res.status === 401) { askKey(); throw new Error('API key missing or wrong.') }
  const data = res.headers.get('content-type')?.includes('json') ? await res.json() : null
  if (!res.ok) throw new Error(typeof data?.detail === 'string' ? data.detail : JSON.stringify(data?.detail || res.statusText))
  return data
}
const putJson = (path, body) => api(path, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
const postJson = (path, body) => api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

// <img> cannot send headers, so with a key the image is fetched and shown as a blob
async function imgUrl(path) {
  if (!AUTH_REQUIRED) return path
  const res = await fetch(path, { headers: authHeaders() })
  return res.ok ? URL.createObjectURL(await res.blob()) : ''
}

// ── Tabs ────────────────────────────────────────────────────────────────
const loaders = { review: loadReview, customers: loadCustomers, rules: loadRules, profiles: loadProfiles, training: loadTraining, models: loadModels, settings: loadSettings }
$$('nav button').forEach((b) => b.addEventListener('click', () => {
  $$('nav button').forEach((x) => { x.classList.toggle('active', x === b); x.toggleAttribute('aria-current', x === b) })
  $$('.tab').forEach((t) => t.classList.toggle('active', t.id === `tab-${b.dataset.tab}`))
  loaders[b.dataset.tab]?.()
}))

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
const STEPS = { type: 'Identifying the document', docshield: 'Reading and checking the text', ocr: 'Reading the text a second time',
  docuguard: 'Checking the image for editing', face: 'Checking the photo', rules: 'Applying the rules' }
function showProgress(box, previews) {
  box.innerHTML = `<div class="card progress-card">
    <div class="scan"><img alt="" /></div>
    <div><h2 class="progress-title" role="status">Uploading…</h2><ol class="steps"></ol><p class="muted small progress-time"></p></div></div>`
  const started = Date.now()
  const time = () => { $('.progress-time', box).textContent = `${Math.round((Date.now() - started) / 1000)} s · a check usually takes under a minute or two` }
  time()
  const timer = setInterval(time, 1000)
  const list = $('.steps', box)
  let shown = -1
  const update = (checks) => {
    const i = Math.max(0, checks.findIndex((c) => c.status === 'processing'))
    if (i !== shown) { shown = i; $('.scan img', box).src = previews[i] }
    const p = checks[i]?.progress
    $('.progress-title', box).textContent = checks.length > 1 ? `Checking image ${i + 1} of ${checks.length}` : p ? 'Checking your document' : 'Waiting to start…'
    const steps = p?.steps.length ? p.steps : ['docshield', 'docuguard', 'face', 'rules']
    // the engines run side by side, so several can be busy at once; the rules wait for all of them
    const state = (s) => (!p ? 'wait' : p.done.includes(s) ? 'done'
      : (s !== 'rules' || steps.every((x) => x === 'rules' || p.done.includes(x))) ? 'busy' : 'wait')
    steps.forEach((s, n) => {
      let li = list.children[n]
      if (!li || li.dataset.step !== s) {
        li = document.createElement('li')
        li.dataset.step = s
        li.textContent = STEPS[s] || s
        list.children[n] ? list.children[n].replaceWith(li) : list.append(li)
      }
      li.className = state(s)
    })
    while (list.children.length > steps.length) list.lastChild.remove()
  }
  update([{}])
  return { update, stop: () => clearInterval(timer) }
}

// ── Health ──────────────────────────────────────────────────────────────
async function loadHealth() {
  const h = await (await fetch('/health')).json()
  AUTH_REQUIRED = !!h.auth_required
  if (AUTH_REQUIRED && !localStorage.getItem(KEY)) askKey()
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
    : g.builtin_models > 0 ? pill('on', `Image check · ${g.builtin_models} models`, `Running on ${g.device}`)
    : pill('bad', 'Image check: no models', 'Copy the model files, see models/README.md')
  const f = h.face
  const face = !f?.enabled ? pill('off', 'Photo check off')
    : f.error ? pill('bad', 'Photo check error', f.error)
    : f.loaded ? pill('on', 'Photo check ready', f.model)
    : pill('warn', 'Photo check loads on first use', 'The face model loads when the first photo arrives')
  $('#health').innerHTML = pill('on', 'Server online') + pill(h.database ? 'on' : 'bad', h.database ? 'Database ok' : 'Database down') + ds + ocr + img + face
}
async function pollHealth() {
  try { renderHealth(await (await fetch('/health')).json()) }
  catch { $('#health').innerHTML = pill('bad', 'Server offline', 'The page cannot reach the server') }
}
setInterval(pollHealth, 30000)

// ── Result rendering (shared by Check and Review) ──────────────────────
// What type this was judged as, and how it was decided
function typeLabel(c) {
  const d = c.rules?.doc_type
  if (c.doc_type_hint) return esc(c.doc_type_hint)
  if (d?.source === 'detected' && d.type) return `<b>${esc(d.type)}</b> <span title="${esc(d.evidence || '')}">(detected, ${d.confidence}% sure)</span>`
  if (d?.guess) return `type unclear (best guess ${esc(d.guess)}, ${d.confidence}% sure)`
  return 'type unknown'
}

function fmtTimings(c) {
  const t = c.timings
  const sec = (ms) => `${(ms / 1000).toFixed(1)} s`
  if (!t) return c.duration_ms != null ? sec(c.duration_ms) : ''
  const names = { type: 'Type', docshield: 'Text check', ocr: 'Text reader', docuguard: 'Image check', face: 'Photo check' }
  const parts = Object.keys(names).filter((k) => t[k] != null).map((k) => `${names[k]} ${sec(t[k])}`)
  return `${sec(t.total ?? c.duration_ms)} total (${parts.join(' · ')})`
}

async function renderCheck(c) {
  const src = await imgUrl(c.image.url)
  const faceSrc = c.face_url ? await imgUrl(c.face_url) : ''
  const ds = c.docshield, dg = c.docuguard
  const regions = (ds?.regions || []).map((r) =>
    `<div class="region" style="left:${r.left}%;top:${r.top}%;width:${r.width}%;height:${r.height}%" title="${esc(r.reason)}"><span>${esc(r.label)}</span></div>`).join('')
  const list = (items) => (items?.length ? `<ul>${items.map((i) => `<li>${esc(i)}</li>`).join('')}</ul>` : '<p class="muted">none</p>')
  const stage = (name, s) => (s ? `<tr><td>${name}</td><td>${esc(String(s.predicted).replace(/_/g, ' '))}</td><td>${pct(s.confidence)}</td><td class="muted">${esc(s.model)}</td></tr>` : '')

  return `
  <div class="result card">
    <div><div class="imgbox"><img src="${src}" alt="document" />${regions}</div></div>
    <div class="engines">
      <div class="verdict v-${c.verdict}">
        <div class="verdict-main"><span class="verdict-title">${LABELS[c.verdict] || c.verdict}</span>${c.flagged ? '<span class="verdict-flag">Flagged for review</span>' : ''}</div>
        ${c.flag_reasons.length || c.notes.length ? `<div class="chips">${c.flag_reasons.map((r) => `<span class="chip">${esc(reasonLabel(r))}</span>`).join('')}${c.notes.map((n) => `<span class="chip chip-note">${esc(noteLabel(n))}</span>`).join('')}</div>` : ''}
        <div class="verdict-meta">${typeLabel(c)}${c.external_ref ? ' · ref ' + esc(c.external_ref) : ''} · ${when(c.created_at)}<br>${fmtTimings(c)}</div>
      </div>
      <div class="engine">
        <h3>Text and content check ${ds ? `<span class="badge b-${ds.verdict}">${ds.verdict} ${ds.confidence ?? ''}%</span>` : ''}</h3>
        ${c.docshield_error ? `<p class="err">${esc(generic(c.docshield_error))}</p>` : ''}
        ${ds?.reasons_swapped ? '<p class="muted small">The model listed its reasons under the opposite heading to its verdict, so they were moved to match it.</p>' : ''}
        ${ds ? `<p>${esc(ds.summary)}</p><strong>Looks fake because</strong>${list(ds.fake_indicators)}<strong>Looks real because</strong>${list(ds.real_indicators)}` : ''}
      </div>
      <div class="engine">
        <h3>Image forgery check ${dg ? `<span class="badge b-${dg.verdict}">${dg.verdict}${dg.binary?.confidence != null ? ' ' + Math.round(dg.binary.confidence * 100) + '%' : ''}</span>` : ''}</h3>
        ${c.docuguard_error ? `<p class="err">${esc(generic(c.docuguard_error))}</p>` : ''}
        ${dg ? `<p class="muted">Judged as <b>${esc(dg.judged_as)}</b>${dg.fallback ? ' using a generic built-in model (no trained model for this type yet)' : ''}</p>
        <table><tr><th>Stage</th><th>Result</th><th>Conf.</th><th>Model</th></tr>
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
    <div class="engine">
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
    <div class="engine">
      <h3>Rule checks</h3>
      ${issues.length ? `<ul>${issues.map((i) => `<li><span class="badge b-${SEV[i.severity]}">${i.severity}</span> ${esc(generic(i.detail))}</li>`).join('')}</ul>` : ''}
      ${rules.fields?.dates?.length ? `<strong>B.S. and A.D. dates (checked by code)</strong>${rules.fields.dates.map((d) => `<p>
        <span class="badge b-${d.match ? 'real' : d.match === false ? 'fake' : 'pending'}">${d.match ? 'same day' : d.match === false ? 'differ' : 'unreadable'}</span>
        ${d.field === 'issue_date' ? 'Issue date' : 'Birth date'}: ${esc(d.bs)} B.S.${d.bs_as_ad ? ` = ${d.bs_as_ad} A.D.` : ' could not be converted'} · printed ${d.ad} A.D.</p>`).join('')}` : ''}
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
        ${onDeleted ? '<button type="button" class="ghost-danger" data-delete>Delete</button>' : ''}
      </div>
      <p class="muted" style="width:100%;margin:0">Saving adds this image to the training set with your label${r.training_sample_id ? ' (already in the set; saving updates its label)' : ''}.</p>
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
      const msg = `✓ Saved as ${label} (in training set)`
      mountDecisionBox(container, updated, { onSaved, onDeleted, savedMsg: msg })
      await onSaved?.(updated)
    } catch (err) {
      buttons.forEach((b) => { b.disabled = false })
      if (feedback) { feedback.className = 'decision-feedback err'; feedback.textContent = `Save failed: ${err.message}` }
    }
  }))

  delBtn?.addEventListener('click', async () => {
    if (!confirm('Delete this check? Any training sample already saved from it will be kept.')) return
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
function addFiles(files) {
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
  if (!$('#tab-check').classList.contains('active')) return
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

$('#check-form').addEventListener('submit', async (e) => {
  e.preventDefault()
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
  const btn = $('button', e.target)
  btn.disabled = true
  fd.append('mode', 'async')
  const progress = showProgress($('#check-result'), picked.map((p) => p.url))
  try {
    if (files.length > 1) {
      $('#check-result').innerHTML = await runBatch(e.target, files, types, progress)
      return
    }
    let c = await api('/v1/checks', { method: 'POST', body: fd })
    while (c.status === 'processing') {
      progress.update([c])
      await new Promise((r) => setTimeout(r, 1000))
      c = await api(`/v1/checks/${c.id}`)
    }
    $('#check-result').innerHTML = `${await renderCheck(c)}<div id="check-decision"></div>`
    mountDecisionBox($('#check-decision'), c)
  } catch (err) {
    $('#check-result').innerHTML = `<p class="err">${esc(err.message)}</p>`
  } finally { progress.stop(); btn.disabled = false }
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
    const { items } = await api(`/v1/customers${q ? '?q=' + encodeURIComponent(q) : ''}`)
    $('#customer-list').innerHTML = items.length ? items.map((c) => `
      <li data-ref="${esc(c.external_ref)}" data-profile="${esc(c.profile || '')}">
        <div><b>${esc(c.external_ref)}</b>${PROFILES.length > 1 && c.profile ? ` <span class="badge b-pending">${esc(c.profile)}</span>` : ''}</div>
        <div class="muted">${c.documents} document${c.documents === 1 ? '' : 's'}${c.flagged ? ` · <span class="err">${c.flagged} flagged</span>` : ''} · ${when(c.last_at)}</div>
      </li>`).join('') : '<li class="muted">No customers yet. Send checks with an external ref.</li>'
    $$('#customer-list li[data-ref]').forEach((li) => li.addEventListener('click', () => openCustomer(li.dataset.ref, li.dataset.profile)))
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
}
$('#customer-refresh').addEventListener('click', loadCustomers)

async function loadReview() {
  const f = $('#review-filter').value
  let q = f === 'pending' ? '?review_status=pending' : f === 'flagged' ? '?flagged=true' : f === 'reviewed' ? '?review_status=reviewed' : ''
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
      li.addEventListener('click', () => openReview(li.dataset.id))
      li.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openReview(li.dataset.id) } })
    })
  } catch (err) { $('#review-list').innerHTML = `<li class="err">${esc(err.message)}</li>` }
}

async function openReview(id) {
  $$('#review-list li').forEach((li) => li.classList.toggle('sel', li.dataset.id === id))
  const c = await api(`/v1/checks/${id}`)
  $('#review-detail').innerHTML = `${await renderCheck(c)}<div id="review-decision"></div>`
  mountDecisionBox($('#review-decision'), c, {
    onSaved: async () => {
      await loadReview()
      $(`#review-list li[data-id="${id}"]`)?.classList.add('sel')
    },
    onDeleted: async () => {
      $('#review-detail').innerHTML = '<p class="muted">Check deleted. Pick another check on the left.</p>'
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
      if (!confirm('Remove this sample from the training set?')) return
      await api(`/v1/training/samples/${b.dataset.del}`, { method: 'DELETE' }); loadTraining()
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
  try { await postJson('/v1/training/runs', body); loadTraining() } catch (err) { alert(err.message) }
})

// ── Models tab ──────────────────────────────────────────────────────────
async function loadModels() {
  try {
    const { builtin, trained } = await api('/v1/models')
    $('#models').innerHTML = `
      <div class="card"><h2>Trained versions</h2>
      ${trained.length ? `<table><tr><th>Stage</th><th>Doc type</th><th>Val acc</th><th>Samples</th><th>Created</th><th>Why</th><th></th></tr>
      ${trained.map((m) => `<tr><td>${m.stage}</td><td>${esc(m.doc_type || '–')}</td><td>${pct(m.val_acc)}</td><td>${m.num_samples}</td><td>${when(m.created_at)}</td><td class="muted">${esc(m.activation_note || '')}</td>
        <td>${m.active ? `<span class="badge b-real">active</span> <button class="danger" data-off="${m.id}">Use built-in</button>` : `<button class="secondary" data-on="${m.id}">Activate</button>`}</td></tr>`).join('')}</table>`
        : '<p class="muted">No trained models yet. Every training run adds a version here; the newest becomes active.</p>'}
      </div>
      <div class="card"><h2>Built-in models</h2><p class="muted">${esc(builtin.builtin_dir)} · ${builtin.device}</p>
      <ul>${builtin.builtin_found.map((n) => `<li>${esc(n)}</li>`).join('') || '<li class="err">None found. Set BUILTIN_MODELS_DIR.</li>'}</ul></div>`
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

let FOR_PROFILE = null // set while the popup adds a rule from a profile
function resetRuleForm() {
  EDITING = null
  FOR_PROFILE = null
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
      try { await api(`/v1/rules/${c.dataset.toggle}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled: c.checked }) }) } catch (err) { alert(err.message) }
      loadRules()
    }))
    $$('#rules-list [data-edit]').forEach((b) => b.addEventListener('click', () => editRule(items.find((r) => r.id === b.dataset.edit))))
    $$('#rules-list [data-del]').forEach((b) => b.addEventListener('click', async () => {
      if (!confirm('Delete this rule?')) return
      try { await api(`/v1/rules/${b.dataset.del}`, { method: 'DELETE' }); loadRules() } catch (err) { alert(err.message) }
    }))
    syncRuleForm()
  } catch (err) { $('#rules-list').innerHTML = `<p class="err">${esc(err.message)}</p>` }
}

form().kind.addEventListener('change', syncRuleForm)
form().op.addEventListener('change', syncRuleForm)
$('#rule-new').addEventListener('click', newRule)
$('#rules-reset').addEventListener('click', async () => {
  if (!confirm('Put every default rule back as shipped? Your own rules are not changed.')) return
  try { const r = await api('/v1/rules/reset-defaults', { method: 'POST' }); $('#rules-reset-msg').textContent = ` ${r.reset} defaults restored.`; loadRules() } catch (err) { $('#rules-reset-msg').textContent = err.message }
})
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
  try {
    if (EDITING) await api(`/v1/rules/${EDITING.id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    else {
      const made = await postJson('/v1/rules', { ...body, kind: f.kind.value, enabled: !FOR_PROFILE, created_by: $('#reviewer-name').value || null })
      if (FOR_PROFILE) await FOR_PROFILE(made)
    }
    dialog().close()
    loadRules()
  } catch (err) { msg.textContent = err.message }
})

$('#try-run').addEventListener('click', async () => {
  const out = $('#try-out')
  try {
    const { issues } = await postJson('/v1/rules/try', { doc_type: $('#try-doc-type').value || null, fields: JSON.parse($('#try-fields').value) })
    out.innerHTML = issues.length
      ? `<ul>${issues.map((i) => `<li><span class="badge b-${SEV[i.severity]}">${i.severity}</span> ${esc(generic(i.detail))}</li>`).join('')}</ul>`
      : '<p><span class="badge b-real">pass</span> No field test failed.</p>'
  } catch (err) { out.innerHTML = `<p class="err">${esc(err.message)}</p>` }
})
$('#preview-run').addEventListener('click', async () => {
  try {
    const q = $('#preview-doc-type').value
    $('#preview-out').textContent = (await api(`/v1/rules/prompt-preview${q ? `?doc_type=${q}` : ''}`)).prompt
  } catch (err) { $('#preview-out').textContent = err.message }
})

// ── Settings tab ────────────────────────────────────────────────────────
// Rarely changed options go under "Advanced" in their card
const ADVANCED = new Set(['docshield_auth_header', 'docshield_auth_scheme', 'docshield_temperature', 'docshield_structured', 'docshield_probe_seconds',
  'ocr_timeout', 'ocr_structured', 'face_match_threshold', 'face_match_threshold_aged', 'face_different_threshold'])
const GROUPS = {
  'Text and content check': { blurb: 'Reads the document and judges it. Runs on an OpenAI-compatible server such as LM Studio.', test: '/v1/settings/test-docshield', toggle: 'docshield_enabled' },
  'Text reader (second reader / OCR)': { blurb: 'A second vision model (for example a Qwen VL) that only reads the text. Compared with the text check field by field.', test: '/v1/settings/test-ocr', toggle: 'ocr_enabled' },
  'Image forgery check': { blurb: 'Image models that look for editing and tampering. Runs on this server.', toggle: 'docuguard_enabled' },
  'Photo check (faces)': { blurb: 'Finds the holder\'s photo and compares photos across a customer\'s documents.', toggle: 'face_enabled' },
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
    ? `<span class="badge b-reviewed">changed here</span> <a href="#" data-reset="${i.key}" title="Remove the change; the value from .env applies again">Use .env value</a>`
    : '<span class="muted">from .env</span>'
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
  $$('.set-switch').forEach((w) => { w.querySelector('.muted').textContent = w.querySelector('input').checked ? 'In use' : 'Off' })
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
  if (!confirm('Delete ALL data? This cannot be undone.')) return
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
      try { await api(`/v1/settings/${a.dataset.reset}`, { method: 'DELETE' }); await loadSettings('Back to the .env value.'); pollHealth() } catch (err) { $('#set-msg').textContent = err.message }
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

loadHealth()

// ── Profiles ────────────────────────────────────────────────────────────

async function fetchProfiles() {
  try { PROFILES = (await api('/v1/profiles')).items } catch { PROFILES = [] }
  const multi = PROFILES.length > 1
  const opts = PROFILES.map((p) => `<option value="${esc(p.slug)}">${esc(p.name)}</option>`).join('')
  $('#check-profile').innerHTML = opts
  $('#check-profile-label').hidden = !multi
  $('#review-profile').innerHTML = `<option value="">All profiles</option>${opts}`
  $('#review-profile-label').hidden = !multi
  return PROFILES
}
fetchProfiles()

async function loadProfiles() {
  await fetchProfiles()
  try {
    const presets = await api('/v1/profiles/presets')
    $('#profile-preset').innerHTML = '<option value="">Nothing (the defaults)</option>' +
      Object.entries(presets).map(([k, v]) => `<option value="${k}">${esc(v.name)}</option>`).join('')
  } catch { /* the list still works */ }
  $('#profile-list').innerHTML = PROFILES.map((p) => `
    <li data-slug="${esc(p.slug)}"><div><b>${esc(p.name)}</b> <span class="muted">${esc(p.slug)}</span>${p.is_default ? ' <span class="badge b-real">defaults</span>' : ''}</div>
      <div class="muted">${p.keys} key${p.keys === 1 ? '' : 's'} · ${p.checks} check${p.checks === 1 ? '' : 's'}${p.changed.length ? ' · changes: ' + esc(p.changed.join(', ')) : ''}</div></li>`).join('')
  $$('#profile-list li').forEach((li) => li.addEventListener('click', () => openProfile(li.dataset.slug)))
}

$('#profile-new').addEventListener('submit', async (e) => {
  e.preventDefault()
  const f = new FormData(e.target)
  const msg = $('#profile-new-msg')
  try {
    const made = await postJson('/v1/profiles', { name: f.get('name'), slug: f.get('slug') || null, preset: f.get('preset') || null })
    e.target.reset()
    msg.textContent = ''
    await loadProfiles()
    openProfile(made.slug)
  } catch (err) { msg.className = 'err'; msg.textContent = err.message }
})

const barPct = (v) => (v == null ? 'no bar' : `${v}%`)
function confRow(module, c) {
  const mode = c.off ? 'off' : c.overridden ? 'own' : 'default'
  const sel = (v, t) => `<option value="${v}" ${mode === v ? 'selected' : ''}>${t}</option>`
  return `<div class="set-row" data-conf="${module}">
    <div class="set-label"><label>${esc(c.label)}</label><div class="muted small">Default: ${barPct(c.default)}</div></div>
    <div class="set-input"><select class="p-mode">${sel('default', 'Use the default')}${sel('own', 'Own bar')}${sel('off', 'No bar')}</select></div>
    <div class="set-input">${suffixed(`<input type="number" class="p-val" min="1" max="100" step="1" value="${c.overridden && !c.off ? c.value : (c.default ?? 80)}" ${mode === 'own' ? '' : 'disabled'} />`)}</div></div>`
}
function faceRow(name, f) {
  const label = { match_threshold: 'Same person at or above', match_threshold_aged: 'Same person (photos years apart)', different_threshold: 'Clearly different below',
    large_age_gap_years: 'Years apart that count as a large gap', ghost_min_similarity: 'Ghost photo must match at least', other_customer_threshold: 'Report the same face on another customer at' }[name]
  const years = name === 'large_age_gap_years'
  const shown = years ? f.value : simPct(f.value)
  const input = `<input type="number" class="p-val" min="${years ? f.min : 0}" max="${years ? f.max : 100}" step="any" value="${shown}" data-shown="${shown}" data-stored="${f.value}" ${f.overridden ? '' : 'disabled'} />`
  return `<div class="set-row" data-face="${name}">
    <div class="set-label"><label>${label}</label><div class="muted small">Default: ${years ? f.default + ' years' : Math.round(simPct(f.default)) + '%'}</div></div>
    <div class="set-input"><select class="p-mode"><option value="default">Use the default</option><option value="own" ${f.overridden ? 'selected' : ''}>Own value</option></select></div>
    <div class="set-input">${years ? input : suffixed(input)}</div></div>`
}
function ruleRow(r) {
  const state = r.overridden && r.enabled !== r.default_enabled ? (r.enabled ? 'on' : 'off') : 'default'
  const hasValue = r.default_pattern != null || r.op === 'min_age_at_issue'
  const valueLabel = r.op === 'min_age_at_issue' ? 'min. age' : 'value'
  return `<div class="set-row" data-rule="${esc(r.key)}" data-default-pattern="${esc(r.default_pattern ?? '')}" data-default-severity="${esc(r.default_severity)}">
    <div class="set-label"><label>${esc(r.name)}</label><div class="muted small">${esc(r.op || '')}${r.doc_type ? ' · ' + esc(r.doc_type) : ''} · default ${r.default_enabled ? 'on' : 'off'}, ${esc(r.default_severity)}</div></div>
    <div class="set-input"><select class="p-enabled"><option value="default" ${state === 'default' ? 'selected' : ''}>Use the default</option>
      <option value="on" ${state === 'on' ? 'selected' : ''}>On</option><option value="off" ${state === 'off' ? 'selected' : ''}>Off</option></select></div>
    <div class="set-input">${hasValue ? `<label class="small">${valueLabel} <input class="p-pattern" value="${esc(r.pattern ?? '')}" style="width:70px" /></label> ` : ''}
      <select class="p-severity"><option value="">default severity</option>${['fail', 'warn', 'note'].map((s) => `<option value="${s}" ${r.overridden && r.severity === s && r.severity !== r.default_severity ? 'selected' : ''}>${s}</option>`).join('')}</select></div></div>`
}

async function openProfile(slug) {
  $$('#profile-list li').forEach((li) => li.classList.toggle('sel', li.dataset.slug === slug))
  const d = await api(`/v1/profiles/${encodeURIComponent(slug)}`)
  const keys = (await api(`/v1/profiles/${encodeURIComponent(slug)}/keys`)).items
  const keyRows = keys.length ? keys.map((k) => `<tr><td><code>${esc(k.prefix)}…</code></td><td>${esc(k.label || '')}</td>
      <td class="muted">${when(k.created_at)}</td><td class="muted">${k.last_used_at ? when(k.last_used_at) : 'never'}</td>
      <td><button type="button" class="danger p-revoke" data-id="${k.id}">Revoke</button></td></tr>`).join('')
    : '<tr><td colspan="5" class="muted">No keys yet. Without a key of its own, callers use the main key and the default profile.</td></tr>'
  const own = d.is_default ? '<p class="muted">This is the defaults themselves. Change them in the <b>Rules</b> and <b>Settings</b> tabs; every other profile follows them unless it overrides.</p>' : `
    <div class="card set-card"><div class="set-head"><div><h2>Confidence bars</h2><p class="muted">An engine that is less sure than the bar sends the check to review.</p></div></div>
      ${Object.entries(d.confidence).map(([m, c]) => confRow(m, c)).join('')}</div>
    <div class="card set-card"><div class="set-head"><div><h2>Face matching</h2><p class="muted">How alike two photos must be, as a match %. 80% is the usual same-person line.</p></div></div>
      ${Object.entries(d.face).map(([n, f]) => faceRow(n, f)).join('')}</div>
    <div class="card set-card"><div class="set-head"><div><h2>Rules</h2><p class="muted">Switch a field test on or off for this profile, or change its value (for example the minimum age).</p></div>
      <button type="button" id="p-rule-new">+ Add a rule</button></div>
      ${d.rules.map(ruleRow).join('')}
      <p class="muted small">A rule added here is on for this profile only (it is listed as off in the Rules tab). Adding one also saves the changes above.</p></div>
    <div class="card set-card"><div class="set-head"><div><h2>Documents and extras</h2></div></div>
      <div class="set-row"><div class="set-label"><label>Accepted document types</label><div class="muted small">None ticked = every type.</div></div>
        <div class="set-input" id="p-doctypes" style="grid-column: span 2">${d.doc_types.all.map((t) => `<label class="check" style="display:inline-flex;flex-direction:row;align-items:center;gap:6px;margin-right:12px"><input type="checkbox" value="${t}" ${d.doc_types.allowed.includes(t) ? 'checked' : ''} /> ${tag(t)}</label>`).join('')}</div></div>
      <div class="set-row"><div class="set-label"><label>Text reader (second reader)</label><div class="muted small">Default: ${d.ocr_enabled.default ? 'on' : 'off'}</div></div>
        <div class="set-input"><select id="p-ocr"><option value="default">Use the default</option><option value="on" ${d.ocr_enabled.overridden && d.ocr_enabled.value ? 'selected' : ''}>On</option><option value="off" ${d.ocr_enabled.overridden && !d.ocr_enabled.value ? 'selected' : ''}>Off</option></select></div><div></div></div>
      <div class="set-row"><div class="set-label"><label>Callback secret</label><div class="muted small">Signs this profile's callbacks. ${d.callback_secret_set ? 'One is set.' : 'None: the main secret is used.'} It is never shown.</div></div>
        <div class="set-input"><input type="password" id="p-secret" autocomplete="new-password" placeholder="${d.callback_secret_set ? 'unchanged' : 'optional'}" /></div>
        <div class="set-input">${d.callback_secret_set ? '<label class="check"><input type="checkbox" id="p-secret-clear" /> Remove it</label>' : ''}</div></div></div>
    <div class="row-form"><button type="button" id="p-save">Save profile</button><span id="p-msg" class="muted"></span>
      <button type="button" class="danger" id="p-delete">Delete profile</button></div>`
  $('#profile-detail').innerHTML = `
    <div class="card set-card"><div class="set-head"><div><h2>${esc(d.name)} <span class="muted">${esc(d.slug)}</span></h2></div></div>
      ${d.is_default ? '' : `<div class="set-row"><div class="set-label"><label>Name</label></div><div class="set-input"><input id="p-name" value="${esc(d.name)}" /></div><div></div></div>`}
      <h3>API keys</h3>
      <p class="muted small">Send a key as the <code>X-API-Key</code> header: the key decides the profile, and it can only see that profile's checks and customers.</p>
      <table><tr><th>Key</th><th>Label</th><th>Created</th><th>Last used</th><th></th></tr>${keyRows}</table>
      <div class="row-form" style="margin-top:8px"><label>New key label <input id="p-key-label" placeholder="e.g. production" /></label><button type="button" id="p-key-new">Create key</button></div>
      <div id="p-key-shown"></div></div>${own}`

  $$('.p-revoke').forEach((b) => b.addEventListener('click', async () => {
    if (!confirm('Revoke this key? Anything using it stops working.')) return
    await api(`/v1/profiles/${slug}/keys/${b.dataset.id}`, { method: 'DELETE' })
    openProfile(slug)
  }))
  $('#p-key-new').addEventListener('click', async () => {
    const k = await postJson(`/v1/profiles/${slug}/keys`, { label: $('#p-key-label').value })
    $('#p-key-shown').innerHTML = `<div class="card" style="border-color:#c9a227"><b>Copy this key now. It is not shown again.</b>
      <p><code id="p-key-text">${esc(k.key)}</code> <button type="button" id="p-key-copy">Copy</button></p></div>`
    $('#p-key-copy').addEventListener('click', () => navigator.clipboard?.writeText(k.key))
    fetchProfiles()
  })
  if (d.is_default) return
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
      const sev = $('.p-severity', row).value
      if (sev && sev !== row.dataset.defaultSeverity) c.severity = sev
      if (Object.keys(c).length) rules[row.dataset.rule] = c
    })
    if (Object.keys(rules).length) ov.rules = rules
    const types = $$('#p-doctypes input:checked').map((i) => i.value)
    if (types.length) ov.doc_types = types
    const ocr = $('#p-ocr').value
    if (ocr !== 'default') ov.ocr_enabled = ocr === 'on'
    if ($('#p-secret').value) ov.callback_secret = $('#p-secret').value
    if ($('#p-secret-clear')?.checked) ov.callback_secret = ''
    return ov
  }
  const save = async (ov) => {
    await putJson(`/v1/profiles/${slug}`, { name: $('#p-name').value, overrides: ov })
    await loadProfiles()
    openProfile(slug)
  }
  $('#p-save').addEventListener('click', async () => {
    const msg = $('#p-msg')
    try { await save(collect()); msg.className = 'ok'; msg.textContent = 'Saved' }
    catch (err) { msg.className = 'err'; msg.textContent = err.message }
  })
  // A rule of this profile's own: created switched off for everyone, switched on here
  $('#p-rule-new').addEventListener('click', async () => {
    const { options } = await api('/v1/rules')
    fillRuleOptions(options)
    resetRuleForm()
    FOR_PROFILE = async (rule) => {
      const ov = collect()
      ov.rules = { ...ov.rules, [rule.id]: { enabled: true } }
      try { await save(ov) } catch (err) { await api(`/v1/rules/${rule.id}`, { method: 'DELETE' }); throw err }
    }
    form().kind.value = 'field'
    form().kind.disabled = true
    $('#rule-form-title').textContent = `Add a rule for ${d.name}`
    syncRuleForm()
    dialog().showModal()
  })
  $('#p-delete').addEventListener('click', async () => {
    if (!confirm(`Delete profile "${d.name}" and its keys?`)) return
    try { await api(`/v1/profiles/${slug}`, { method: 'DELETE' }); $('#profile-detail').innerHTML = '<p class="muted">Deleted.</p>'; loadProfiles() }
    catch (err) { $('#p-msg').className = 'err'; $('#p-msg').textContent = err.message }
  })
}
