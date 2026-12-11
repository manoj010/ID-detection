import { renderAccessSummary, setAccessSaveHandler, userAccessChecks } from '../access-dialogs.js'
import { putJson } from '../api.js'
import { $, $$ } from '../dom.js'
import { fetchAssignableUsers } from './profiles.js'

// Who has the selfie module, shown and picked the same way as the users of a project
export async function loadSelfieAccess() {
  const people = await fetchAssignableUsers()
  const names = people.filter((u) => u.selfie_access).map((u) => u.username)
  $('#selfie-access-body').innerHTML = `<table class="data-table"><thead><tr><th>Feature</th><th>Users with access</th><th class="end"></th></tr></thead><tbody>
    <tr><td><b>Selfie checks</b></td><td>${renderAccessSummary(names)}</td>
      <td class="end"><button type="button" class="secondary" data-selfie-access>Manage</button></td></tr></tbody></table>`
  $('#selfie-access-body [data-selfie-access]').addEventListener('click', editAccess)
}

async function editAccess() {
  const people = await fetchAssignableUsers()
  const box = $('#access-modal-users')
  $('#access-modal-sub').textContent = 'Selfie · Assigned users can run selfie checks and review them.'
  $('#access-modal-msg').textContent = ''
  userAccessChecks(box, people.filter((u) => u.selfie_access).map((u) => u.username), { modal: true, hint: 'Can use selfie checks' })
  setAccessSaveHandler(async () => {
    const on = new Set($$('input:checked', box).map((i) => i.value))
    for (const u of people.filter((u) => !!u.selfie_access !== on.has(u.username))) {
      await putJson(`/v1/users/${u.id}/selfie`, { enabled: !u.selfie_access })
    }
    await loadSelfieAccess()
  })
  $('#access-dialog').showModal()
}
