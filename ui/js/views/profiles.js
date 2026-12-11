import { api, postJson } from '../api.js'
import { num } from '../charts.js'
import { $, $$, esc } from '../dom.js'
import { when } from '../format.js'
import { PROJECT, goProject, push } from '../router.js'
import { ME } from './sign-in.js'
import { openProfile } from './profile-editor.js'

export let PROFILES = []
export async function fetchProfiles() {
  try { PROFILES = (await api('/v1/profiles')).items } catch { PROFILES = [] }
  const multi = PROFILES.length > 1
  const opts = PROFILES.map((p) => `<option value="${esc(p.slug)}">${esc(p.name)}</option>`).join('')
  const prevCheck = $('#check-profile').value, prevSelfie = $('#liveness-profile').value
  const blocked = !isAdminView() && !PROFILES.length
  $('#check-profile').innerHTML = PROFILES.length ? opts : '<option value="">No project assigned</option>'
  if (PROFILES.some((p) => p.slug === prevCheck)) $('#check-profile').value = prevCheck
  $('#check-no-api').hidden = !blocked
  $('#dropzone').classList.toggle('disabled', blocked)
  $('#check-files').disabled = $('#check-selfie-take').disabled = blocked
  $('#check-profile').disabled = blocked
  $('#check-form input[name="external_ref"]').disabled = blocked
  $('#check-form button[type="submit"]').disabled = blocked
  $('#liveness-profile').innerHTML = $('#check-profile').innerHTML
  if (PROFILES.some((p) => p.slug === prevSelfie)) $('#liveness-profile').value = prevSelfie
  $('#liveness-profile-label').hidden = !!PROJECT
  if (PROJECT) $('#liveness-profile').value = PROJECT
  $('#liveness-make').disabled = $('#liveness-here').disabled = blocked
  $('#review-profile').innerHTML = `<option value="">All projects</option>${opts}`
  $('#review-profile-label').hidden = !!PROJECT || !multi
  $('#check-profile-label').hidden = !!PROJECT
  if (PROJECT) { $('#check-profile').value = PROJECT; $('#review-profile').value = PROJECT }
  return PROFILES
}
let SELECTED_PROFILE = null
export function setSelectedProfile(value) { SELECTED_PROFILE = value }
function showProfileList() {
  setSelectedProfile(null)
  $('#tab-profiles').classList.remove('is-detail')
  $('#profile-detail').innerHTML = ''
}
export function goProfilePage(slug) {
  push(`/profiles/${encodeURIComponent(slug)}`)
  scrollTo(0, 0)
  return openProfile(slug)
}

export let ASSIGNABLE_USERS = []
export const isAdminView = () => !ME || ME.role === 'superadmin'
export const canSelfie = () => isAdminView() || !!ME.selfie_access // the selfie module: the superadmin gives it per user
const profileEmptyText = () => (isAdminView()
  ? 'Click a project above to inspect settings or manage keys.'
  : (PROFILES.length ? 'Pick a project on the left.' : 'No projects assigned to you yet. Ask the superadmin for access.'))
export function syncProfilesMode() {
  const admin = isAdminView()
  $('#nav-profiles-label').textContent = admin ? 'Rules & API' : 'My projects'
  $('#profiles-title').textContent = admin ? 'Rules & API' : 'My projects'
  $('#profiles-subtitle').textContent = admin
    ? 'The rules and API keys for each kind of verification. Who may use each project is set under Manage access.'
    : 'Projects assigned to you by the superadmin. You can use them, manage keys, and add custom rules.'
  $('#profile-new').hidden = true
  $('#profiles-admin').hidden = !admin
  $('#profile-list').hidden = admin
  $('#profiles-split').classList.remove('split') // the editor takes the full width, under the list
}
export async function fetchAssignableUsers() {
  if (!isAdminView()) return []
  try {
    const { items } = await api('/v1/users')
    ASSIGNABLE_USERS = items.filter((u) => u.role !== 'superadmin')
  } catch { ASSIGNABLE_USERS = [] }
  return ASSIGNABLE_USERS
}
function renderProfilesTable() {
  const q = $('#profile-q').value.trim().toLowerCase()
  const items = PROFILES.filter((p) => !q || `${p.name} ${p.slug}`.toLowerCase().includes(q))
  $('#profiles-table').innerHTML = `<table class="data-table"><thead><tr><th>Project</th><th>Keys</th><th>Checks this month</th><th>Last used</th><th>Overrides</th></tr></thead><tbody>${items.map((p) => {
    return `<tr data-slug="${esc(p.slug)}">
      <td><b>${esc(p.name)}</b></td>
      <td>${num(p.keys)}</td>
      <td>${num(p.checks_this_month)}${p.checks > p.checks_this_month ? ` <span class="muted small">(${num(p.checks)} total)</span>` : ''}</td>
      <td class="muted">${p.last_used_at ? when(p.last_used_at) : 'never'}</td>
      <td class="muted">${p.changed.length ? esc(p.changed.join(', ')) : 'defaults'}</td>
    </tr>`
  }).join('') || '<tr><td colspan="5" class="muted">No project matches.</td></tr>'}</tbody></table>`
  $$('#profiles-table tbody tr[data-slug]').forEach((tr) => tr.addEventListener('click', () => goProfilePage(tr.dataset.slug)))
}
export async function loadProfiles() {
  syncProfilesMode()
  if (!PROJECT) showProfileList()
  $('#profile-detail').hidden = !isAdminView() && !PROJECT
  await fetchProfiles()
  if (isAdminView()) {
    renderProfilesTable()
  } else {
    $('#profile-list').innerHTML = PROFILES.map((p) => `
      <li data-slug="${esc(p.slug)}"><b>${esc(p.name)}</b><button type="button">Open workspace</button></li>`).join('') || '<li class="muted">No projects assigned yet.</li>'
    $$('#profile-list li[data-slug]').forEach((li) => li.addEventListener('click', () => goProject(li.dataset.slug)))
  }
}
async function createProfileFromForm(formEl, msgEl, onDone) {
  const f = new FormData(formEl)
  try {
    const made = await postJson('/v1/profiles', { name: f.get('name'), slug: f.get('slug') || null })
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
  createProfileFromForm(e.target, $('#profile-modal-msg'), () => $('#profile-dialog').close())
})
$('#profile-add').addEventListener('click', () => {
  $('#profile-modal-new').reset()
  $('#profile-modal-msg').textContent = ''
  $('#profile-dialog').showModal()
})
$('#profile-cancel').addEventListener('click', () => $('#profile-dialog').close())
$('#profile-q').addEventListener('input', renderProfilesTable)
