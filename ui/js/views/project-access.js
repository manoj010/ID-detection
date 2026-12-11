import { renderAccessSummary, setAccessSaveHandler, userAccessChecks } from '../access-dialogs.js'
import { api, putJson } from '../api.js'
import { $, $$, esc } from '../dom.js'
import { PROFILES, fetchAssignableUsers, fetchProfiles } from './profiles.js'

// Who may use each project. The Default project is the superadmin's, so it is not listed.
export async function loadProjectAccess() {
  await fetchProfiles()
  const items = PROFILES.filter((p) => !p.is_default)
  $('#project-access-body').innerHTML = `<table class="data-table"><thead><tr><th>Project</th><th>Users with access</th><th class="end"></th></tr></thead><tbody>${items.map((p) => `
    <tr><td><b>${esc(p.name)}</b> <code class="slug">${esc(p.slug)}</code></td>
      <td>${renderAccessSummary(p.access_users || [])}</td>
      <td class="end"><button type="button" class="secondary" data-access="${esc(p.slug)}">Manage</button></td></tr>`).join('')
    || '<tr><td colspan="3" class="muted">No projects yet. Create one under Setup.</td></tr>'}</tbody></table>`
  $$('#project-access-body [data-access]').forEach((b) => b.addEventListener('click', () => editAccess(b.dataset.access)))
}

async function editAccess(slug) {
  const project = PROFILES.find((p) => p.slug === slug)
  await fetchAssignableUsers()
  $('#access-modal-sub').textContent = `${project.name} · Assigned users get full access to use this project, manage their keys, and edit its rules.`
  $('#access-modal-msg').textContent = ''
  userAccessChecks($('#access-modal-users'), project.access_users || [], { modal: true })
  setAccessSaveHandler(async () => {
    await putJson(`/v1/profiles/${encodeURIComponent(slug)}`, { access_users: $$('input:checked', $('#access-modal-users')).map((i) => i.value) })
    await loadProjectAccess()
  })
  $('#access-dialog').showModal()
}
