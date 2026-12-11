// The page a selfie link opens: ask for the ID if needed, open the camera, take a forward and a turned photo, send them.
const $ = (s) => document.querySelector(s)
const token = location.pathname.split('/').filter(Boolean).pop()
const api = `/v1/capture/${encodeURIComponent(token)}`
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const say = (text) => { $('#msg').textContent = text }
let info = null, stream = null

const show = (part) => ['#start', '#camera'].forEach((id) => { $(id).hidden = id !== part })

async function json(url, opts) {
  const res = await fetch(url, opts)
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw Object.assign(new Error(data.detail?.message || (typeof data.detail === 'string' ? data.detail : 'Something went wrong. Try again.')), { status: res.status, detail: data.detail })
  return data
}

function stopCamera() {
  stream?.getTracks().forEach((t) => t.stop())
  stream = null
}

function finish(text, returnUrl) {
  stopCamera()
  show(null)
  say(text)
  if (returnUrl) { $('#back').href = returnUrl; $('#back').hidden = false }
}

async function waitForResult(state) {
  say('Checking your photos…')
  show(null)
  stopCamera()
  while (state.status === 'processing') {
    await sleep(2000)
    state = await json(`${api}/status`).catch(() => state)
  }
  finish(state.status === 'done' ? 'Done. Your photos were received. You can close this page.' : 'This could not be completed. Ask for a new link.', state.return_url)
}

async function openCamera() {
  if (info.needs_id && !$('#id-file').files[0]) return say('Choose a photo of your ID first.')
  if (!navigator.mediaDevices?.getUserMedia) return say('This browser cannot open the camera here. The address must start with https.')
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: 'user', width: { ideal: 1280 }, height: { ideal: 960 } } })
  } catch {
    return say('The camera did not open. Allow camera access for this page and try again.')
  }
  $('#video').srcObject = stream
  await $('#video').play()
  show('#camera')
  say('Fill the oval with your face, in good light. Then press Start.')
}

function snap() {
  const v = $('#video')
  const scale = Math.min(1, 1280 / Math.max(v.videoWidth, v.videoHeight))
  const canvas = Object.assign(document.createElement('canvas'), { width: Math.round(v.videoWidth * scale), height: Math.round(v.videoHeight * scale) })
  canvas.getContext('2d').drawImage(v, 0, 0, canvas.width, canvas.height) // not mirrored: the server reads left and right from it
  return new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.92))
}

async function countdown(text) {
  say(text)
  for (const n of [3, 2, 1]) { $('#count').textContent = n; await sleep(900) }
  $('#count').textContent = ''
  return snap()
}

async function take() {
  $('#take').disabled = true
  try {
    const front = await countdown('Look straight at the camera.')
    await sleep(300)
    const turned = await countdown(`Now turn your head to your ${info.challenge.toUpperCase()} and hold it.`)
    say('Sending…')
    const body = new FormData()
    body.append('front', front, 'front.jpg')
    body.append('turned', turned, 'turned.jpg')
    if (info.needs_id) body.append('id_image', $('#id-file').files[0])
    await waitForResult(await json(api, { method: 'POST', body }))
  } catch (err) {
    const left = err.detail?.attempts_left
    if (left === 0 || err.status === 410 || err.status === 403) finish(left === 0 ? `${err.message} No tries are left. Ask for a new link.` : err.message)
    else say(left ? `${err.message} Tries left: ${left}.` : err.message)
  } finally {
    $('#take').disabled = false
  }
}

async function start() {
  try {
    info = await json(api)
  } catch (err) {
    return say(err.message)
  }
  if (info.status === 'processing') return waitForResult(info)
  if (info.status !== 'pending') return finish(info.status === 'done' ? 'This link was already used.' : 'This link has expired. Ask for a new one.', info.return_url)
  $('#id-field').hidden = !info.needs_id
  say(info.needs_id ? 'You need your ID and your face.' : 'We will take two photos of your face.')
  show('#start')
}

$('#open').addEventListener('click', openCamera)
$('#take').addEventListener('click', take)
window.addEventListener('pagehide', stopCamera)
start()
