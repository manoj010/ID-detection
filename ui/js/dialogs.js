import { $ } from './dom.js'

// ── In-app modal dialogs (replaces browser confirm/alert/prompt) ────────
let activeDialog = null
function openUiDialog({ title = '', message = '', okText = 'OK', cancelText = 'Cancel', showCancel = true, danger = false, input = null }) {
  if (activeDialog) activeDialog.abort()
  const dlg = $('#ui-dialog')
  const form = $('#ui-dialog-form')
  const titleEl = $('#ui-dialog-title')
  const msgEl = $('#ui-dialog-msg')
  const fieldEl = $('#ui-dialog-field')
  const labelEl = $('#ui-dialog-label')
  const inputEl = $('#ui-dialog-input')
  const okBtn = $('#ui-dialog-ok')
  const cancelBtn = $('#ui-dialog-cancel')

  form.reset()
  titleEl.textContent = title
  titleEl.hidden = !title
  msgEl.textContent = message
  msgEl.hidden = !message

  if (input) {
    fieldEl.hidden = false
    labelEl.textContent = input.label || ''
    inputEl.type = input.type || 'text'
    inputEl.value = input.value ?? ''
    inputEl.placeholder = input.placeholder || ''
    inputEl.autocomplete = input.autocomplete || 'off'
    inputEl.required = input.required !== false
    if (input.minLength != null) inputEl.minLength = input.minLength
    else inputEl.removeAttribute('minlength')
    inputEl.disabled = false
  } else {
    fieldEl.hidden = true
    inputEl.required = false
    inputEl.removeAttribute('minlength')
    inputEl.disabled = true
  }

  okBtn.textContent = okText
  okBtn.className = danger ? 'danger' : ''
  cancelBtn.textContent = cancelText
  cancelBtn.hidden = !showCancel

  return new Promise((resolve) => {
    let accepted = false
    let settled = false
    const detach = () => {
      form.removeEventListener('submit', onSubmit)
      dlg.removeEventListener('cancel', onCancel)
      cancelBtn.removeEventListener('click', onDismiss)
      dlg.removeEventListener('click', onBackdrop)
      dlg.removeEventListener('close', onClose)
    }
    const finish = (value) => {
      if (settled) return
      settled = true
      detach()
      if (activeDialog?.finish === finish) activeDialog = null
      resolve(value)
    }
    const onSubmit = (e) => { e.preventDefault(); accepted = true; dlg.close() }
    const onCancel = () => { accepted = false }
    const onDismiss = () => { accepted = false; dlg.close() }
    const onBackdrop = (e) => { if (e.target === dlg) onDismiss() }
    const onClose = () => finish(!accepted ? (input ? null : false) : (input ? inputEl.value : true))

    activeDialog = {
      finish,
      abort: () => {
        finish(input ? null : false)
        if (dlg.open) dlg.close()
      },
    }
    form.addEventListener('submit', onSubmit)
    dlg.addEventListener('cancel', onCancel)
    cancelBtn.addEventListener('click', onDismiss)
    dlg.addEventListener('click', onBackdrop)
    dlg.addEventListener('close', onClose)
    dlg.showModal()

    if (input) inputEl.focus()
    else if (danger && showCancel) cancelBtn.focus()
    else okBtn.focus()
  })
}
export const uiConfirm = (message, opts = {}) => openUiDialog({ title: 'Confirm', message, okText: 'Confirm', ...opts, showCancel: true })
export const uiAlert = (message, opts = {}) => openUiDialog({ title: 'Notice', message, okText: 'OK', ...opts, showCancel: false })
export const uiPrompt = ({ label = '', type = 'text', value = '', placeholder = '', autocomplete = 'off', required = true, minLength = null, ...opts } = {}) =>
  openUiDialog({ okText: 'Submit', ...opts, showCancel: true, input: { label, type, value, placeholder, autocomplete, required, minLength } })
