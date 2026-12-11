import { esc } from './dom.js'
import { simPct, suffixed, tag } from './format.js'

const barPct = (v) => (v == null ? 'no bar' : `${v}%`)
export function confRow(module, c, editable = true) {
  const mode = c.off ? 'off' : c.overridden ? 'own' : 'default'
  const sel = (v, t) => `<option value="${v}" ${mode === v ? 'selected' : ''}>${t}</option>`
  return `<div class="set-row" data-conf="${module}">
    <div class="set-label"><label>${esc(c.label)}</label><div class="muted small">Default: ${barPct(c.default)}</div></div>
    <div class="set-input"><select class="p-mode" ${editable ? '' : 'disabled'}>${sel('default', 'Use the default')}${sel('own', 'Own bar')}${sel('off', 'No bar')}</select></div>
    <div class="set-input">${suffixed(`<input type="number" class="p-val" min="1" max="100" step="1" value="${c.overridden && !c.off ? c.value : (c.default ?? 80)}" ${editable && mode === 'own' ? '' : 'disabled'} />`)}</div></div>`
}
export function faceRow(name, f, editable = true) {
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
export const ruleGroups = (rules, editable, canDelete) => [['field', 'Field tests'], ['prompt', 'Instructions to the text check']].map(([kind, title]) => {
  const rows = rules.filter((r) => r.kind === kind)
  return rows.length ? `<h3 class="rule-group">${title}</h3>${rows.map((r) => ruleRow(r, editable, canDelete)).join('')}` : ''
}).join('')
