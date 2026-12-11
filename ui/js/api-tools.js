import { api } from './api.js'
import { $, $$, esc } from './dom.js'
import { renderCheck } from './result.js'
import { docTypeOptions } from './views/check.js'

// ── Using an API: sample code and a test request ────────────────────────
function samples(slug) {
  const url = `${location.origin}/v1/checks`
  return {
    curl: `curl -X POST ${url} \\\n  -H "X-API-Key: YOUR_API_KEY" \\\n  -F "image=@citizenship.jpg" \\\n  -F "external_ref=customer-1001"`,
    Python: `import requests\n\nwith open("citizenship.jpg", "rb") as f:\n    r = requests.post("${url}",\n                      headers={"X-API-Key": "YOUR_API_KEY"},\n                      files={"image": f},\n                      data={"external_ref": "customer-1001"},\n                      timeout=300)\nr.raise_for_status()\nprint(r.json()["verdict"], r.json()["flag_reasons"])`,
    PHP: `$ch = curl_init('${url}');\ncurl_setopt_array($ch, [\n    CURLOPT_RETURNTRANSFER => true,\n    CURLOPT_TIMEOUT => 300,\n    CURLOPT_HTTPHEADER => ['X-API-Key: YOUR_API_KEY'],\n    CURLOPT_POSTFIELDS => [\n        'image' => new CURLFile('citizenship.jpg'),\n        'external_ref' => 'customer-1001',\n    ],\n]);\n$result = json_decode(curl_exec($ch), true);`,
  }
}
export function mountApiTools(detail, slug) {
  const code = samples(slug)
  const card = document.createElement('div')
  card.className = 'card set-card'
  card.innerHTML = `<div class="set-head"><div><h2>Use this project</h2><p class="muted">Send a document with one of the keys above. Add <code>mode=async</code> and a <code>callback_url</code> to be told when it is done.</p></div></div>
    <div class="chips">${Object.keys(code).map((k, i) => `<button type="button" class="${i ? 'secondary' : ''}" data-lang="${k}">${k}</button>`).join('')}
      <button type="button" class="ghost" data-copy>Copy</button></div>
    <pre class="code"></pre>
    <h3>Try it</h3>
    <form class="row-form" data-try><label>Image <input type="file" name="image" accept="image/*" required /></label>
      <label>Document type <select name="doc_type">${docTypeOptions()}</select></label><button type="submit">Send test</button></form>
    <p class="muted small">A test is a real check: it is kept with this project's checks and counts towards the monthly limit.</p>
    <div data-result></div>`
  detail.append(card)
  const pre = $('.code', card)
  const pick = (lang) => {
    pre.textContent = code[lang]
    $$('[data-lang]', card).forEach((b) => b.classList.toggle('secondary', b.dataset.lang !== lang))
  }
  pick('curl')
  $$('[data-lang]', card).forEach((b) => b.addEventListener('click', () => pick(b.dataset.lang)))
  $('[data-copy]', card).addEventListener('click', () => navigator.clipboard?.writeText(pre.textContent))
  $('[data-try]', card).addEventListener('submit', async (e) => {
    e.preventDefault()
    const out = $('[data-result]', card)
    const button = $('button[type=submit]', e.target)
    const body = new FormData(e.target)
    body.append('profile', slug)
    body.append('source', 'ui')
    button.disabled = true
    out.innerHTML = '<p class="muted">Checking… this can take a minute.</p>'
    try { out.innerHTML = await renderCheck(await api('/v1/checks', { method: 'POST', body })) }
    catch (err) { out.innerHTML = `<p class="err">${esc(err.message)}</p>` }
    button.disabled = false
  })
}
