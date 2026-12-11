import { api, postJson, putJson } from '../api.js'
import { num } from '../charts.js'
import { uiConfirm } from '../dialogs.js'
import { $, $$, esc, say } from '../dom.js'

// ── Plans (super admin) ─────────────────────────────────────────────────
export let PLANS = []
export function setPlans(value) { PLANS = value }

const limit = (v) => (v == null ? 'No limit' : num(v))
export async function loadPlans() {
  try {
    PLANS = (await api('/v1/plans')).items
    $('#plans-list').innerHTML = `<table class="data-table"><tr><th>Plan</th><th>Checks a month</th><th>Projects</th><th>Ends after</th><th class="end">Actions</th></tr>${PLANS.map((p) => `<tr>
      <td><b>${esc(p.name)}</b></td><td>${limit(p.monthly_checks)}</td><td>${limit(p.max_apis)}</td><td>${p.trial_days ? `${p.trial_days} days` : 'Never'}</td>
      <td class="end"><button type="button" class="secondary" data-edit-plan="${p.id}">Edit</button> <button type="button" class="ghost-danger" data-delete-plan="${p.id}">Delete</button></td></tr>`).join('')
      || '<tr><td colspan="5" class="muted">No plans yet. Users without a plan have no limits.</td></tr>'}</table>`
    $$('[data-edit-plan]').forEach((b) => b.addEventListener('click', () => openPlan(PLANS.find((p) => p.id === b.dataset.editPlan))))
    $$('[data-delete-plan]').forEach((b) => b.addEventListener('click', async () => {
      if (!await uiConfirm('Delete this plan? Users who have it keep their limits.', { title: 'Delete plan', okText: 'Delete plan', danger: true })) return
      await api(`/v1/plans/${b.dataset.deletePlan}`, { method: 'DELETE' })
      loadPlans()
    }))
  } catch (err) { say($('#plans-msg'), err.message, false) }
}
function openPlan(plan) {
  const f = $('#plan-form')
  f.reset()
  f.dataset.id = plan?.id || ''
  $('#plan-title').textContent = plan ? 'Edit plan' : 'Add plan'
  for (const k of ['name', 'monthly_checks', 'max_apis', 'trial_days']) f.elements[k].value = plan?.[k] ?? ''
  $('#plan-msg').textContent = ''
  $('#plan-dialog').showModal()
}
$('#plan-add').addEventListener('click', () => openPlan())
$('#plan-cancel').addEventListener('click', () => $('#plan-dialog').close())
$('#plan-form').addEventListener('submit', async (e) => {
  e.preventDefault()
  const f = e.target.elements
  const optional = (el) => (el.value === '' ? null : Number(el.value))
  const body = { name: f.name.value, monthly_checks: optional(f.monthly_checks), max_apis: optional(f.max_apis), trial_days: optional(f.trial_days) }
  try {
    await (e.target.dataset.id ? putJson(`/v1/plans/${e.target.dataset.id}`, body) : postJson('/v1/plans', body))
    $('#plan-dialog').close()
    loadPlans()
  } catch (err) { $('#plan-msg').textContent = err.message }
})
