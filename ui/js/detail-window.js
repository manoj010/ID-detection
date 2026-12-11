import { $, $$ } from './dom.js'
import { inProject } from './router.js'

// Review and Customers: the details open in a window over the list. Closing it takes the ID off the
// screen and the item out of the address.
export const DETAILS = { review: 'review', 'selfie-review': 'selfie-review', customers: 'customer' } // page -> id prefix
export function closeDetail(page) {
  const name = DETAILS[page]
  if ($(`#${name}-dialog`).open) $(`#${name}-dialog`).close()
  $(`#${name}-detail`).innerHTML = ''
  $$(`#${name}-list li`).forEach((li) => li.classList.remove('sel'))
}
export function showDetail(page) {
  const dialog = $(`#${DETAILS[page]}-dialog`)
  if (!dialog.open) { dialog.showModal(); dialog.scrollTop = 0 }
}
for (const [page, name] of Object.entries(DETAILS)) {
  const dialog = $(`#${name}-dialog`)
  $('.detail-close', dialog).addEventListener('click', () => dialog.close())
  dialog.addEventListener('click', (e) => { if (e.target === dialog) dialog.close() }) // the dark area around it
  dialog.addEventListener('close', () => {
    closeDetail(page)
    if (new RegExp(`/${page}/[^/]+$`).test(location.pathname)) history.replaceState(null, '', inProject(`/${page}`))
  })
}
