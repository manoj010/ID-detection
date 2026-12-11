import { $, $$, esc } from './dom.js'
import { ASSIGNABLE_USERS } from './views/profiles.js'

const userInitials = (u) => (u.full_name || u.username || '?').trim().split(/\s+/).map((w) => w[0]).join('').slice(0, 2).toUpperCase()
export function userAccessChecks(container, selected = [], { modal = false, hint = 'Full project access' } = {}) {
  const chosen = new Set(selected)
  if (!ASSIGNABLE_USERS.length) {
    container.innerHTML = '<div class="access-empty muted small">No regular users yet. Add one under <b>System → Users</b>.</div>'
    return
  }
  const ordered = [...ASSIGNABLE_USERS].sort((a, b) => Number(chosen.has(b.username)) - Number(chosen.has(a.username)) || a.username.localeCompare(b.username))
  container.innerHTML = `<div class="access-box ${modal ? 'is-modal' : ''}">
    <div class="access-bar">
      <span class="access-summary"></span>
      <div class="access-tools">
        ${modal ? '<button type="button" class="secondary access-filter" aria-pressed="false">Assigned only</button>' : ''}
        ${modal || ordered.length > 4 ? '<input type="search" class="access-search" placeholder="Filter users…" aria-label="Filter users" />' : ''}
      </div>
    </div>
    <div class="access-list">${ordered.map((u) => {
      const on = chosen.has(u.username)
      const sub = u.full_name ? `@${esc(u.username)} · ` : ''
      return `<div class="access-row ${on ? 'is-on' : ''}" data-search="${esc(`${u.username} ${u.full_name || ''}`.toLowerCase())}">
        <label class="access-user">
          <input type="checkbox" class="access-check" value="${esc(u.username)}" ${on ? 'checked' : ''} />
          <span class="access-avatar" aria-hidden="true">${esc(userInitials(u))}</span>
          <span class="access-meta"><b>${esc(u.full_name || u.username)}</b><small class="muted">${sub}<span class="access-hint">${on ? hint : 'No access'}</span></small></span>
        </label>
        <span class="access-badge">${on ? 'Access' : 'Off'}</span>
      </div>`
    }).join('')}</div>
  </div>`

  let onlyAssigned = false
  const applyFilter = () => {
    const q = $('.access-search', container)?.value.trim().toLowerCase() || ''
    for (const row of $$('.access-row', container)) {
      const checked = $('.access-check', row).checked
      row.hidden = (onlyAssigned && !checked) || (!!q && !row.dataset.search.includes(q))
    }
  }
  const refresh = () => {
    const rows = $$('.access-row', container)
    let count = 0
    for (const row of rows) {
      const on = $('.access-check', row).checked
      if (on) count++
      row.classList.toggle('is-on', on)
      $('.access-hint', row).textContent = on ? hint : 'No access'
      $('.access-badge', row).textContent = on ? 'Access' : 'Off'
    }
    $('.access-summary', container).textContent = count
      ? `${count} of ${rows.length} user${rows.length === 1 ? '' : 's'} with access`
      : 'No users assigned (superadmin only)'
    applyFilter()
  }
  refresh()
  container.onchange = (e) => {
    if (e.target.matches('.access-check')) refresh()
  }
  $('.access-search', container)?.addEventListener('input', applyFilter)
  $('.access-filter', container)?.addEventListener('click', (e) => {
    onlyAssigned = !onlyAssigned
    e.currentTarget.setAttribute('aria-pressed', String(onlyAssigned))
    e.currentTarget.classList.toggle('active', onlyAssigned)
    applyFilter()
  })
}
export function renderAccessSummary(users = []) {
  if (!users.length) return '<span class="badge b-platform">No users assigned (superadmin only)</span>'
  const shown = users.slice(0, 6)
  const extra = users.length - shown.length
  return `<div class="access-chips">${shown.map((u) => `<span class="access-chip"><b>${esc(u)}</b></span>`).join('')}${extra > 0 ? `<span class="badge b-platform">+${extra} more</span>` : ''}</div>`
}
let ACCESS_SAVE_HANDLER = null
export function setAccessSaveHandler(value) { ACCESS_SAVE_HANDLER = value }

$('#access-cancel').addEventListener('click', () => $('#access-dialog').close())
$('#access-modal-form').addEventListener('submit', async (e) => {
  e.preventDefault()
  if (!ACCESS_SAVE_HANDLER) return
  const btn = $('#access-save')
  const msg = $('#access-modal-msg')
  btn.disabled = true
  msg.textContent = ''
  try { await ACCESS_SAVE_HANDLER(); $('#access-dialog').close() }
  catch (err) { msg.textContent = err.message }
  finally { btn.disabled = false }
})
let KEY_DONE_HANDLER = null
export function setKeyDoneHandler(value) { KEY_DONE_HANDLER = value }

$('#key-modal-copy').addEventListener('click', async (e) => {
  await navigator.clipboard?.writeText($('#key-modal-secret').textContent)
  e.target.textContent = 'Copied'
  setTimeout(() => { if (e.target.isConnected) e.target.textContent = 'Copy' }, 1500)
})
$('#key-modal-label').addEventListener('input', (e) => {
  $('#key-modal-done').textContent = e.target.value.trim() ? 'Save label & close' : 'Done'
})
$('#key-modal-form').addEventListener('submit', async (e) => {
  e.preventDefault()
  const btn = $('#key-modal-done')
  const msg = $('#key-modal-msg')
  btn.disabled = true
  msg.textContent = ''
  try {
    if (KEY_DONE_HANDLER) await KEY_DONE_HANDLER($('#key-modal-label').value.trim())
    $('#key-dialog').close()
  } catch (err) { msg.textContent = err.message }
  finally { btn.disabled = false }
})
