import { api } from '../api.js'
import { $, $$, esc } from '../dom.js'
import { loadHealth } from '../health.js'
import { fetchProfiles, syncProfilesMode } from './profiles.js'

// ── Sign in and My account ──────────────────────────────────────────────
export let ME = null // the signed-in user; stays null when the server has login switched off
export let LIMITS = false // plans and per-user selfie access: shown only when the server enforces them
const TIPS = [
  ['Check a document in one go', 'Text, image and photo checks run side by side, then your rules decide.'],
  ['One person, every document', 'Documents with the same reference are compared: names, birth dates and faces.'],
  ['You have the last word', 'Anything uncertain waits for review, and each decision is saved under your name.'],
]
let loginShown = false
export function showLogin() {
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
export async function start() {
  loadHealth()
  if (await openEmailLink()) return
  let me
  try { me = await api('/v1/auth/me') } catch { return } // not signed in: the form is showing
  ME = me.user
  LIMITS = !!me.limits_enabled
  const admin = !ME || ME.role === 'superadmin'
  $$('[data-admin]').forEach((b) => { b.hidden = !admin })
  $$('[data-limits]').forEach((b) => { b.hidden = !LIMITS || !admin })
  if (!admin) {
    $$('nav [data-group="verify"] button, nav [data-group="selfie"] button').forEach((b) => { b.hidden = true }) // that section leaves the rail: checks are run inside a project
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
