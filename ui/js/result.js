import { api, imgUrl, postJson } from './api.js'
import { mountDecisionBox } from './decision-box.js'
import { $, $$, esc } from './dom.js'
import { LABELS, generic, matchText, noteLabel, pct, reasonLabel, typeName, typeOption, when } from './format.js'
import { DOC_TYPES } from './health.js'
import { showProgress } from './progress.js'
import { isAdminView } from './views/profiles.js'
import { loadReview, openReview } from './views/review.js'
import { selfieVerify } from './views/selfie.js'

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
  const photoIssues = [...(face?.issues || []), ...(rules.liveness?.issues || []), ...(rules.selfie_match?.issues || [])]
  const items = [['text', 'Text', engine(c.docshield, c.docshield_error)], ['image', 'Image', engine(c.docuguard, c.docuguard_error)],
    ['photo', 'Photo', !face ? 'off' : worst(photoIssues, face.status === 'found' ? 'pass' : face.status === 'unavailable' ? 'warn' : 'off')],
    ['rules', 'Rules', worst(ruleIssues, 'pass')]]
  const word = { pass: 'Pass', fail: 'Fail', warn: 'Check', off: 'Not run' }
  return `<div class="sumrow">${items.map(([key, name, s]) =>
    `<button type="button" class="ghost sum s-${s}" data-jump="${key}"><span>${name}</span><b>${word[s]}</b></button>`).join('')}</div>`
}
export async function renderCheck(c, slot = '') {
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
        ${await selfieVerify(c)}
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
      ${renderSelfie(c.rules)}
      ${renderIdentity(c.rules?.identity, c.external_ref)}
    </div>
  </div>`
}
export function renderSelfie(rules) {
  const live = rules?.liveness, match = rules?.selfie_match
  if (!live) return ''
  const state = { live: ['real', 'live'], suspect: ['fake', 'suspect'], not_checked: ['pending', 'not checked'] }[live.status]
  const issues = [...(live.issues || []), ...(match?.issues || [])]
  return `
    <div class="engine">
      <h3>Live selfie <span class="badge b-${state[0]}">${state[1]}</span></h3>
      ${live.score != null ? `<p>Anti-spoofing score ${pct(live.score)} · asked to turn ${esc(live.challenge)}</p>` : ''}
      ${match?.similarity != null ? `<p>Against the ID: ${matchText(match.similarity)}</p>` : ''}
      ${issues.length ? `<ul>${issues.map((i) => `<li><span class="badge b-${SEV[i.severity]}">${i.severity}</span> ${esc(i.detail)}</li>`).join('')}</ul>` : ''}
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
export const SEV = { fail: 'fake', warn: 'pending', note: 'reviewed' }
export const FIELD_LABELS = {
  document_kind: 'Document', full_name_en: 'Name (English)', full_name_np: 'Name (Nepali)',
  date_of_birth_ad: 'Birth date A.D.', date_of_birth_bs: 'Birth date B.S.', document_number: 'Number',
  issue_date_ad: 'Issued A.D.', issue_date_bs: 'Issued B.S.', expiry_date_ad: 'Expires A.D.',
  issuing_authority: 'Issued by', gender: 'Gender', nationality: 'Nationality',
  father_name: "Father's name", mother_name: "Mother's name", citizenship_number: 'Citizenship no.',
  grandfather_name: "Grandfather's name", birth_place: 'Birth place', foreign_passport_number: 'Foreign passport no.',
}
const STATUS_BADGE = { match: 'real', variant: 'pending', weak: 'pending', differs: 'fake', different: 'fake' }
export const issueList = (issues) => (issues?.length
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
export function renderIdentity(idn, ref) {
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
