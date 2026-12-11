import { api } from './api.js'
import { DETAILS, closeDetail, showDetail } from './detail-window.js'
import { $, $$, esc } from './dom.js'
import { loadAccount } from './views/account.js'
import { loadActivity } from './views/activity.js'
import { showApplied } from './views/check.js'
import { loadCustomers, openCustomer } from './views/customers.js'
import { loadModels } from './views/models.js'
import { openProfile } from './views/profile-editor.js'
import { PROFILES, canSelfie, fetchProfiles, isAdminView, loadProfiles, setSelectedProfile } from './views/profiles.js'
import { setResultsoffset } from './views/results.js'
import { loadReview, openReview } from './views/review.js'
import { loadProjectAccess } from './views/project-access.js'
import { loadSelfieAccess } from './views/selfie-access.js'
import { loadSelfieReview, openSelfieReview } from './views/selfie-review.js'
import { loadSelfies } from './views/selfie.js'
import { loadSettings } from './views/settings.js'
import { ME } from './views/sign-in.js'
import { loadTraining } from './views/training.js'
import { loadUsers } from './views/users.js'

// ── Tabs ────────────────────────────────────────────────────────────────
export const loaders = { check: () => fetchProfiles().then(showApplied), review: loadReview, customers: loadCustomers, selfie: () => loadSelfies(), 'selfie-review': () => loadSelfieReview(), 'selfie-access': loadSelfieAccess, profiles: loadProfiles, 'project-access': loadProjectAccess, training: loadTraining, models: loadModels, settings: loadSettings, account: loadAccount, users: loadUsers, activity: () => loadActivity() }
// The rail picks a section, the panel beside it lists that section's pages
function showSection(key) {
  $$('.rail-btn').forEach((x) => x.classList.toggle('active', x.dataset.section === (key === 'project' ? 'setup' : key)))
  $$('nav [data-group]').forEach((g) => { g.hidden = g.dataset.group !== key })
  $('#panel-title').textContent = $(`nav [data-group="${key}"]`).dataset.title
}
$$('.rail-btn').forEach((b) => b.addEventListener('click', () => $(`nav [data-group="${b.dataset.section}"] button:not([hidden])`).click()))
// Every page has its own address (/review, /review/<check id>, /customers/<ref>)
export const inProject = (path) => (PROJECT ? `/projects/${encodeURIComponent(PROJECT)}${path}` : path)
export const push = (path) => { const to = inProject(path); if (to !== location.pathname + location.search) history.pushState(null, '', to) }
// ── One project's workspace: the same pages, held to that project ──
export let PROJECT = ''
const WS_PAGES = [['dashboard', 'Overview'], ['check', 'ID check'], ['selfie', 'Selfie check'], ['selfie-review', 'Selfie review'], ['results', 'Checks'], ['review', 'Review'], ['customers', 'Customers'],
  ['reports', 'Reports'], ['rules', 'Rules'], ['api', 'API & keys']]
const wsTab = (page) => (page === 'rules' || page === 'api' ? 'profiles' : page)
const wsPage = () => $('nav [data-ptab].active')?.dataset.ptab || 'dashboard'
export function mountWorkspaceNav() {
  const group = document.createElement('div')
  Object.assign(group.dataset, { group: 'project', title: 'Project' })
  group.hidden = true
  const icon = (page) => $(`nav [data-tab="${wsTab(page)}"] svg`).outerHTML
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
  for (const id of ['liveness-list', 'selfie-review-list', 'selfie-review-detail', 'review-list', 'review-detail', 'customer-list', 'customer-detail', 'dash-body', 'results-body', 'report-body']) $(`#${id}`).innerHTML = ''
  setResultsoffset(0)
  $('#review-profile').value = ''
  $('#check-profile-label').hidden = !!slug
  if ($('#check-form').classList.contains('done') && !$('#check-result .progress-card')) $('#check-again').click()
}
export function goProject(slug, page = 'dashboard') {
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
  $('[data-ptab="selfie"]').hidden = $('[data-ptab="selfie-review"]').hidden = !canSelfie()
  $('[data-ptab="api"]').hidden = false
  if ($(`[data-ptab="${page}"]`).hidden) { page = 'dashboard'; history.replaceState(null, '', inProject('/dashboard')) }
  $('nav [data-group="project"]').dataset.title = project.name
  $('#ws-switch').innerHTML = PROFILES.map((p) => `<option value="${esc(p.slug)}">${esc(p.name)}</option>`).join('')
  $('#ws-switch').value = PROJECT
  showPage(wsTab(page), page)
  if (wsTab(page) !== 'profiles') { await loaders[page]?.(); return }
  setSelectedProfile(PROJECT)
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
export async function route() {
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
      if ((page === 'review' || page === 'selfie-review') && arg) { try { slug = (await api(`/v1/checks/${arg}`)).profile } catch { arg = '' } }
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
        $('#profile-detail').innerHTML = `<div class="detail-nav"><button type="button" class="secondary" id="p-err-back">← Back to Rules & API</button></div><p class="err">${esc(err.message)}</p>`
        $('#p-err-back').addEventListener('click', () => { push('/profiles'); loadProfiles() })
      }
      return
    }
  }
  if (!arg) {
    if (page in DETAILS) closeDetail(page)
    return
  }
  const detail = $(`#${DETAILS[page]}-detail`)
  try {
    if (page === 'review') await openReview(arg)
    else if (page === 'selfie-review') await openSelfieReview(arg)
    else await openCustomer(decodeURIComponent(arg), new URLSearchParams(location.search).get('profile') || '')
  } catch (err) {
    detail.innerHTML = `<p class="err">${esc(err.message)}</p>`
    if (page in DETAILS) showDetail(page)
  }
}
addEventListener('popstate', () => { if (!document.body.classList.contains('signed-out')) route() })
