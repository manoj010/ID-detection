import { showLogin } from './views/sign-in.js'

// ── API ─────────────────────────────────────────────────────────────────
// Signed in with a session cookie, which the browser sends by itself (images included).
export async function api(path, opts = {}) {
  const res = await fetch(path, opts)
  if (res.status === 401) { showLogin(); throw new Error('Please sign in.') }
  const data = res.headers.get('content-type')?.includes('json') ? await res.json() : null
  if (!res.ok) throw new Error(typeof data?.detail === 'string' ? data.detail : JSON.stringify(data?.detail || res.statusText))
  return data
}
export const putJson = (path, body) => api(path, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
export const postJson = (path, body) => api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
export const imgUrl = async (path) => path
