import { postJson, putJson } from '../api.js'
import { $, say } from '../dom.js'
import { ME, start } from './sign-in.js'

export function loadAccount() {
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
