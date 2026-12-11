import { esc } from './dom.js'

export const pct = (v) => (v == null ? '–' : `${Math.round(v * 100)}%`)
export const when = (iso) => (iso ? new Date(iso).toLocaleString() : '')
// Flag reasons use engine names in the API; show them in plain words
const REASONS = {
  docshield_fake: 'text/content check says fake', docuguard_fake: 'image forgery check says fake',
  docshield_unavailable: 'text/content check unavailable', docuguard_unavailable: 'image forgery check unavailable',
  low_confidence_docshield: 'text/content check not sure enough', low_confidence_docuguard: 'image forgery check not sure enough',
  low_confidence_face: 'photo check not sure enough',
  spoof_suspected: 'selfie may not be a live person', spoof_not_checked: 'liveness not checked', frames_differ: 'selfie frames show different faces',
  selfie_id_mismatch: 'selfie does not match the ID', selfie_not_compared: 'selfie not compared with the ID', ocr_mismatch: 'the two text readers disagree', ocr_unavailable: 'text reader unavailable', duplicate_image: 'same image sent before',
  doc_type_uncertain: 'document type unclear', doc_type_mismatch: 'text does not match the chosen type',
}
export const reasonLabel = (r) => REASONS[r] || r.replace(/_/g, ' ')
// Notes are short codes, some with a value after a colon (docuguard_not_trained_for:national_id_front)
export const noteLabel = (n) => n.replace(/^docshield_/, 'text_check_').replace(/^docuguard_disabled/, 'image_check_disabled').replace(/^docuguard_not_trained_for:(.+)$/, 'no trained image model for $1 yet').replace(/_/g, ' ')
export const LABELS = { likely_real: 'Likely real', suspected_fake: 'Suspected fake', inconclusive: 'Inconclusive', processing: 'Processing…' }
// A document type as words and as a coloured tag. Front and back of a document share its colour.
export const typeName = (d) => {
  if (!d) return 'All documents'
  const [, base, side] = d.match(/^(.*?)(?:_(front|back))?$/)
  const words = base.replace(/_/g, ' ').replace(/\bid\b/, 'ID')
  return words.charAt(0).toUpperCase() + words.slice(1) + (side ? ` · ${side}` : '')
}
export const tag = (d) => `<span class="tag tag-${esc((d || 'all').replace(/_(front|back)$/, ''))}">${d ? esc(typeName(d)) : 'All'}</span>`
export const typeOption = (d, selected) => `<option value="${esc(d)}"${selected ? ' selected' : ''}>${esc(typeName(d))}</option>`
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
export const simPct = (sim) => Math.round(scale(Number(sim), 0, 1))
export const pctSim = (p) => Number(scale(Number(p), 1, 0).toFixed(4))
export const matchText = (sim) => `${Math.round(simPct(sim))}% match`
export const suffixed = (input) => `<span class="suffix">${input}<i>%</i></span>`
export const SIM_SETTINGS = ['face_match_threshold', 'face_match_threshold_aged', 'face_different_threshold']
// Messages (including ones saved with older checks) name the engines: show what they do instead
export const generic = (s) => String(s ?? '').replace(/DocShield/gi, 'text check').replace(/DocuGuard/gi, 'image check')
