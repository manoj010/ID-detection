import { api, postJson, putJson } from '../api.js'
import { num } from '../charts.js'
import { uiAlert, uiPrompt } from '../dialogs.js'
import { $, $$, esc, say } from '../dom.js'
import { when } from '../format.js'
import { PLANS, setPlans } from './plans.js'
import { LIMITS, ME } from './sign-in.js'

let USERS = []
function renderUsers() {
  const q = $('#user-q').value.trim().toLowerCase()
  const role = $('#user-role').value
  const items = USERS.filter((u) => (!role || u.role === role) && `${u.username} ${u.full_name || ''}`.toLowerCase().includes(q))
  $('#users-list').innerHTML = `<table class="data-table"><tr><th>User</th><th>Email</th><th>Role</th>${LIMITS ? '<th>Plan</th><th>This month</th>' : ''}<th>Added</th><th class="end">Actions</th></tr>${items.map((u) => `<tr>
    <td><b>${esc(u.full_name || u.username)}</b>${u.id === ME?.id ? ' <span class="muted">(you)</span>' : ''}${u.company ? `<div class="muted small">${esc(u.company)} · ${esc(u.phone || '')}</div>` : ''}</td><td>${esc(u.username)}</td>
    <td><span class="badge b-reviewed">${u.role === 'superadmin' ? 'Superadmin' : 'User'}</span></td>
    ${LIMITS ? `<td>${u.role === 'superadmin' ? '<span class="muted">–</span>' : `<select data-plan-user="${u.id}" aria-label="Plan for ${esc(u.username)}"><option value="">No limits</option>${PLANS.map((p) => `<option value="${p.id}" ${p.id === u.plan_id ? 'selected' : ''}>${esc(p.name)}</option>`).join('')}${u.plan_id && !PLANS.some((p) => p.id === u.plan_id) ? `<option value="${u.plan_id}" selected>${esc(u.plan)} (deleted)</option>` : ''}</select>`}</td><td>${num(u.used_this_month)}${u.monthly_checks == null ? '' : ` of ${num(u.monthly_checks)}`}${u.expires_at && new Date(u.expires_at) < new Date() ? ' <span class="badge b-fake">ended</span>' : ''}</td>` : ''}
    <td class="muted">${when(u.created_at)}</td>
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
export async function loadUsers() {
  try {
    ;{ const [users, plans] = (await Promise.all([api('/v1/users'), api('/v1/plans')])).map((r) => r.items); USERS = users; setPlans(plans) }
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
