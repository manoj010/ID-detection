import { $, $$ } from './dom.js'

// ── Theme (light / dark) ────────────────────────────────────────────────
const THEME_KEY = 'id-verify-theme'
function applyTheme(theme) {
  const dark = theme === 'dark'
  document.documentElement.dataset.theme = dark ? 'dark' : 'light'
  const meta = $('meta[name="color-scheme"]')
  if (meta) meta.content = dark ? 'dark' : 'light'
  $$('[data-theme-toggle]').forEach((el) => { el.checked = dark })
  $$('[data-theme-label]').forEach((el) => { el.textContent = dark ? 'Dark' : 'Light' })
  const menuLabel = $('[data-theme-menu-label]')
  if (menuLabel) menuLabel.textContent = dark ? 'Light mode' : 'Dark mode'
}
function setTheme(theme) {
  localStorage.setItem(THEME_KEY, theme)
  applyTheme(theme)
}
applyTheme(localStorage.getItem(THEME_KEY) === 'light' ? 'light' : 'dark')
$$('[data-theme-toggle]').forEach((el) => el.addEventListener('change', (e) => setTheme(e.target.checked ? 'dark' : 'light')))
$('#menu-theme-toggle')?.addEventListener('click', () => {
  setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark')
})
