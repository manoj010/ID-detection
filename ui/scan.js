// The "reading the card" show that runs while a check is processed.
// It finds the lines of print in the uploaded picture, locks onto them one by one and lifts each strip into a feed,
// and locks onto any detected face(s) to lift their portrait crop(s) into the extraction panel as well.
// Words are only ever shown once the server has really read them: until then the feed holds the picture's own pixels.

const SVG_NS = 'http://www.w3.org/2000/svg'
const GLYPHS = 'ABCDEFGHJKLMNPQRSTUVWXYZ0123456789#%&<>/\\|=+'
const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches
const hex = () => Math.floor(Math.random() * 0xffff).toString(16).toUpperCase().padStart(4, '0')
const toNorm = ([left, top, width, height]) => ({ x: left / 100, y: top / 100, w: width / 100, h: height / 100 })

// Text is where there are many sharp left-right changes packed together: mark those, smear them sideways
// so letters join into lines, and keep the blobs that are shaped like a line of print.
function textLines(img) {
  const w = 420
  const h = Math.round(img.naturalHeight * w / img.naturalWidth)
  if (!h) return []
  const canvas = Object.assign(document.createElement('canvas'), { width: w, height: h })
  const g = canvas.getContext('2d', { willReadFrequently: true })
  g.drawImage(img, 0, 0, w, h)
  const px = g.getImageData(0, 0, w, h).data
  const grey = new Float32Array(w * h)
  for (let i = 0; i < grey.length; i++) grey[i] = .3 * px[i * 4] + .59 * px[i * 4 + 1] + .11 * px[i * 4 + 2]
  const ink = new Uint8Array(w * h)
  for (let y = 0; y < h; y++) {
    let last = -99
    for (let x = 1; x < w - 1; x++) {
      const i = y * w + x
      if (Math.abs(grey[i + 1] - grey[i - 1]) < 42) continue
      for (let k = x - last <= 7 ? last : x; k <= x; k++) ink[y * w + k] = 1
      last = x
    }
  }
  const seen = new Uint8Array(w * h)
  const lines = []
  for (let start = 0; start < ink.length; start++) {
    if (!ink[start] || seen[start]) continue
    let x1 = w, x2 = 0, y1 = h, y2 = 0, n = 0
    const todo = [start]
    seen[start] = 1
    while (todo.length) {
      const i = todo.pop()
      const x = i % w, y = (i - x) / w
      x1 = Math.min(x1, x); x2 = Math.max(x2, x); y1 = Math.min(y1, y); y2 = Math.max(y2, y); n++
      for (const j of [x > 0 ? i - 1 : -1, x < w - 1 ? i + 1 : -1, i - w, i + w]) {
        if (j >= 0 && j < ink.length && ink[j] && !seen[j]) { seen[j] = 1; todo.push(j) }
      }
    }
    const bw = x2 - x1 + 1, bh = y2 - y1 + 1
    if (bh >= 5 && bh <= h * .11 && bw >= 34 && bw >= bh * 2.4 && n / (bw * bh) > .38) {
      lines.push({ x: x1 / w, y: y1 / h, w: bw / w, h: bh / h, area: bw * bh })
    }
  }
  return lines.sort((a, b) => b.area - a.area).slice(0, 12).sort((a, b) => a.y - b.y || a.x - b.x)
}

// Letters spin through noise and settle left to right
function decode(el, text, delay = 0) {
  if (still()) { el.textContent = text; return }
  const letters = Array.from(text)
  const begin = performance.now() + delay
  const frame = (now) => {
    if (!el.isConnected) return
    const done = Math.max(0, Math.floor((now - begin) / 28))
    el.textContent = letters.map((c, i) => (i < done || c === ' ' ? c : GLYPHS[Math.floor(Math.random() * GLYPHS.length)])).join('')
    if (done < letters.length) requestAnimationFrame(frame)
  }
  requestAnimationFrame(frame)
}

export function scanShow(card, labels) {
  const view = card.querySelector('.scan-view')
  const img = view.querySelector('img')
  const extract = card.querySelector('.extract')
  const faceRow = card.querySelector('.extract-face')
  const feed = card.querySelector('.extract-feed')
  const count = card.querySelector('.extract-count')
  const overlay = view.querySelector('.lines')
  const cross = view.querySelector('.cross')
  const faceBox = view.querySelector('.face-box:not(.ghost)')
  const ghostBox = view.querySelector('.face-box.ghost')
  const readout = card.querySelector('.hud-readout')
  let lines = [], at = 0, read = false, fieldCount = 0, loaded = false, timer = 0
  let faceState = null, faceShown = false

  const faceSummary = () => {
    if (!faceState) return ''
    if (faceState.status === 'found') {
      if (faceState.ghost_box) return 'Face + ghost detected'
      if ((faceState.faces_found || 1) > 1) return `${faceState.faces_found} faces detected`
      return 'Face detected'
    }
    if (faceState.status === 'not_found') return 'No face found'
    return ''
  }

  const refreshCount = () => {
    const faceTag = faceSummary()
    if (read) {
      count.textContent = faceTag ? `${faceTag} · ${fieldCount} fields read` : `${fieldCount} fields read`
    } else if (lines.length) {
      const textPart = at ? `${Math.min(at, lines.length)} of ${lines.length} lines captured` : `${lines.length} lines of text found`
      count.textContent = faceTag ? `${faceTag} · ${textPart}` : textPart
    } else {
      count.textContent = faceTag || (loaded ? 'Scanning the picture…' : 'Locating text & face…')
    }
  }

  const strip = (box, targetHeight = 44, pad = .012) => {
    const sx = Math.max(0, (box.x - pad) * img.naturalWidth), sy = Math.max(0, (box.y - pad) * img.naturalHeight)
    const sw = Math.min(img.naturalWidth - sx, (box.w + pad * 2) * img.naturalWidth)
    const sh = Math.min(img.naturalHeight - sy, (box.h + pad * 2) * img.naturalHeight)
    const canvas = Object.assign(document.createElement('canvas'), { height: targetHeight, width: Math.max(1, Math.round(targetHeight * sw / Math.max(1, sh))) })
    canvas.getContext('2d').drawImage(img, sx, sy, sw, sh, 0, 0, canvas.width, canvas.height)
    return canvas
  }

  // A copy of the strip or face crop flies from its place on the card to its row in the feed
  const fly = (box, to, cls = 'fly-strip', pad = .012, height = 44) => {
    if (still() || !to.animate || !view.offsetWidth || !img.naturalWidth) return
    const from = view.getBoundingClientRect(), end = to.getBoundingClientRect()
    if (!end.width || !end.height) return
    const ghost = strip(box, height, pad)
    ghost.className = cls
    const left = from.left + box.x * from.width, top = from.top + box.y * from.height
    Object.assign(ghost.style, { left: `${left}px`, top: `${top}px`, width: `${box.w * from.width}px`, height: `${box.h * from.height}px` })
    // a modal dialog is drawn above the page, so the strip has to be inside it to be seen
    ;(view.closest('dialog') || document.body).append(ghost)
    to.style.visibility = 'hidden'
    const landed = () => { ghost.remove(); to.style.visibility = '' }
    ghost.animate([
      { transform: 'none', opacity: 1 },
      { transform: `translate(${(end.left - left) * .1}px, -14px) scale(1.35)`, opacity: 1, offset: .3 },
      { transform: `translate(${end.left - left}px, ${end.top - top}px) scale(${end.width / Math.max(1, box.w * from.width)}, ${end.height / Math.max(1, box.h * from.height)})`, opacity: .95 },
    ], { duration: 750, easing: 'cubic-bezier(.6, 0, .2, 1)' }).finished.then(landed, landed)
  }

  const placeBox = (el, boxPct, label) => {
    if (!el || !boxPct) return
    el.hidden = false
    el.classList.toggle('tag-below', boxPct[1] < 8)
    Object.assign(el.style, { left: `${boxPct[0]}%`, top: `${boxPct[1]}%`, width: `${boxPct[2]}%`, height: `${boxPct[3]}%` })
    const tag = el.querySelector('.face-tag')
    if (tag) tag.textContent = label
  }

  const showFace = (info) => {
    if (!info || faceShown || !loaded || !img.naturalWidth) return
    faceState = info
    if (info.status !== 'found' || !info.box) {
      faceShown = true
      refreshCount()
      return
    }
    faceShown = true
    const scorePct = info.score != null ? `${Math.round(info.score * 100)}%` : ''
    placeBox(faceBox, info.box, scorePct ? `FACE · ${scorePct}` : 'FACE LOCKED')
    if (info.ghost_box) {
      placeBox(ghostBox, info.ghost_box, info.ghost_match === false ? 'GHOST · CHECK' : 'GHOST FACE')
    }
    const norm = toNorm(info.box)
    if (!read) {
      Object.assign(cross.style, { left: `${(norm.x + norm.w / 2) * 100}%`, top: `${(norm.y + norm.h / 2) * 100}%` })
      cross.hidden = false
      const facesLabel = info.ghost_box || (info.faces_found || 1) > 1 ? `${info.faces_found || 2} FACES` : 'FACE'
      readout.textContent = `${facesLabel} DETECTED · X ${String(Math.round(norm.x * 1000)).padStart(3, '0')} Y ${String(Math.round(norm.y * 1000)).padStart(3, '0')} · 0x${hex()}`
    }
    if (extract && faceRow) {
      extract.classList.add('has-face')
      faceRow.hidden = false
      faceRow.innerHTML = `<span class="ex-key">${info.ghost_box ? 'FACES' : 'FACE'}</span><span class="ex-face-thumbs"></span><span class="ex-code"></span>`
      const thumbs = faceRow.querySelector('.ex-face-thumbs')
      const mainThumb = strip(norm, 68, .025)
      mainThumb.className = 'ex-face-img'
      thumbs.append(mainThumb)
      if (info.ghost_box) {
        const ghostThumb = strip(toNorm(info.ghost_box), 52, .02)
        ghostThumb.className = 'ex-face-img ghost-thumb'
        thumbs.append(ghostThumb)
      }
      const code = info.ghost_box
        ? (info.ghost_match === false ? 'GHOST MISMATCH' : 'FACE + GHOST')
        : (scorePct ? `DETECTED · ${scorePct}` : 'DETECTED')
      decode(faceRow.querySelector('.ex-code'), code, 350)
      fly(norm, mainThumb, 'fly-face', .025, 68)
    }
    refreshCount()
  }

  const step = () => {
    if (!view.isConnected) return stop()
    if (read || !lines.length) return
    const n = at++ % lines.length
    const box = lines[n]
    const marks = overlay.children
    for (const m of marks) m.classList.remove('on')
    const mark = marks[n]
    mark.classList.add('on', 'seen')
    Object.assign(cross.style, { left: `${(box.x + box.w / 2) * 100}%`, top: `${(box.y + box.h / 2) * 100}%` })
    cross.hidden = false
    readout.textContent = `LINE ${String(n + 1).padStart(2, '0')}/${lines.length} · X ${String(Math.round(box.x * 1000)).padStart(3, '0')} Y ${String(Math.round(box.y * 1000)).padStart(3, '0')} · 0x${hex()}`
    const row = document.createElement('li')
    row.innerHTML = `<span class="ex-key">LINE ${String(n + 1).padStart(2, '0')}</span><span class="ex-strip"></span><span class="ex-code"></span>`
    const picture = strip(box)
    row.querySelector('.ex-strip').append(picture)
    feed.prepend(row)
    decode(row.querySelector('.ex-code'), `${hex()}·${hex()}`, 500)
    while (feed.children.length > 4) feed.lastChild.remove()
    refreshCount()
    fly(box, picture)
  }

  const stop = () => { clearInterval(timer) }

  // A new picture: look for its lines of print and start walking through them
  const load = (src) => {
    stop()
    lines = []; at = 0; read = false; fieldCount = 0; loaded = false
    faceState = null; faceShown = false
    feed.innerHTML = ''; overlay.innerHTML = ''; cross.hidden = true
    if (faceBox) faceBox.hidden = true
    if (ghostBox) ghostBox.hidden = true
    if (faceRow) { faceRow.hidden = true; faceRow.innerHTML = '' }
    extract?.classList.remove('has-face')
    card.classList.remove('has-fields')
    refreshCount()
    img.onload = () => {
      loaded = true
      try { lines = textLines(img) } catch { lines = [] }
      for (const box of lines) {
        const mark = document.createElementNS(SVG_NS, 'svg')
        mark.setAttribute('class', 'line-box')
        Object.assign(mark.style, { left: `${box.x * 100}%`, top: `${box.y * 100}%`, width: `${box.w * 100}%`, height: `${box.h * 100}%` })
        overlay.append(mark)
      }
      refreshCount()
      if (faceState) showFace(faceState)
      if (!read) { step(); timer = setInterval(step, 1150) }
    }
    img.src = src
  }

  // The server has detected the face(s) on the card: lock onto them and lift the portrait into the panel
  const face = (info) => {
    if (!info || faceShown) return
    faceState = info
    if (loaded && img.naturalWidth) showFace(info)
  }

  // The server has read the card: replace the strips with the words, decoding into place
  const fields = (values) => {
    const rows = Object.entries(values || {}).filter(([key, value]) => value && labels[key])
    if (read || !rows.length) return false
    read = true
    fieldCount = rows.length
    stop()
    card.classList.add('has-fields')
    cross.hidden = true
    for (const m of overlay.children) { m.classList.remove('on'); m.classList.add('seen') }
    feed.innerHTML = ''
    rows.forEach(([key, value], n) => {
      const row = document.createElement('li')
      row.className = 'ex-field'
      row.style.animationDelay = `${n * 140}ms`
      row.innerHTML = '<span class="ex-key"></span><span class="ex-value"></span>'
      row.querySelector('.ex-key').textContent = labels[key]
      feed.append(row)
      decode(row.querySelector('.ex-value'), String(value), n * 140)
    })
    refreshCount()
    readout.textContent = faceState?.status === 'found' ? `FACE + TEXT DECODED · 0x${hex()}` : `TEXT DECODED · 0x${hex()}`
    return true
  }

  return { load, face, fields, stop }
}
