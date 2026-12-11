import { api } from '../api.js'
import { $, $$, esc } from '../dom.js'
import { pct, tag, when } from '../format.js'

// ── Models tab ──────────────────────────────────────────────────────────
const STAGES = { doc_type: 'Document type', binary: 'Real or fake', fraud_type: 'Fraud type' }
// "vit_drivers_license_binary_15k.pth" in words: what the file does, for which document, and its network
function builtinModel(file) {
  const net = file.startsWith('resnet18') ? 'ResNet-18' : 'ViT'
  const [, doc, kind] = file.match(/^(?:vit|resnet18)_(.+?)_(document_classifier|binary|fraud_type)_/) || []
  const task = file.includes('document_classifier') ? STAGES.doc_type : STAGES[kind] || 'Other'
  return `<tr><td>${task}</td><td>${file.includes('document_classifier') || !doc ? '<span class="muted">Every document</span>' : tag(doc)}</td><td>${net}</td><td class="muted"><code>${esc(file)}</code></td></tr>`
}
export async function loadModels() {
  try {
    const { builtin, trained } = await api('/v1/models')
    $('#models').innerHTML = `
      <div class="card"><h2>Trained versions</h2><p class="muted">An active version is used instead of the built-in model for that document. Accuracy is measured on images kept out of training; 50% is no better than guessing.</p>
      ${trained.length ? `<table class="data-table"><tr><th>Document</th><th>Checks</th><th>Accuracy</th><th>Samples</th><th>Created</th><th>Note</th><th>Status</th><th class="end">Action</th></tr>
      ${trained.map((m) => `<tr><td>${m.doc_type ? tag(m.doc_type) : '<span class="muted">Every document</span>'}</td><td>${STAGES[m.stage] || esc(m.stage)}</td>
        <td><b>${pct(m.val_acc)}</b>${m.val_acc < 0.8 ? ' <span class="badge b-inconclusive">low</span>' : ''}</td><td>${Number(m.num_samples).toLocaleString()}</td><td class="muted">${when(m.created_at)}</td><td class="muted">${esc(m.activation_note || '')}</td>
        <td>${m.active ? '<span class="badge b-real">Active</span>' : '<span class="muted">Off</span>'}</td>
        <td class="end">${m.active ? `<button type="button" class="secondary" data-off="${m.id}">Use built-in</button>` : `<button type="button" class="secondary" data-on="${m.id}">Activate</button>`}</td></tr>`).join('')}</table>`
        : '<p class="muted">No trained models yet. Every training run adds a version here.</p>'}
      </div>
      <div class="card"><h2>Built-in models</h2><p class="muted">Used where no trained version is active. Running on ${builtin.device === 'cpu' ? 'the processor (CPU)' : 'the graphics card'}, from <code>${esc(builtin.builtin_dir)}</code>.</p>
      ${builtin.builtin_found.length ? `<table class="data-table"><tr><th>Checks</th><th>Document</th><th>Network</th><th>File</th></tr>${builtin.builtin_found.map(builtinModel).join('')}</table>`
        : '<p class="err">None found. Set BUILTIN_MODELS_DIR.</p>'}</div>`
    $$('#models [data-on]').forEach((b) => b.addEventListener('click', async () => { await api(`/v1/models/${b.dataset.on}/activate`, { method: 'POST' }); loadModels() }))
    $$('#models [data-off]').forEach((b) => b.addEventListener('click', async () => { await api(`/v1/models/${b.dataset.off}/deactivate`, { method: 'POST' }); loadModels() }))
  } catch (err) { $('#models').innerHTML = `<p class="err">${esc(err.message)}</p>` }
}
