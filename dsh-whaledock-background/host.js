/**
 * DSH client background plugin — Host half.
 *
 * Reads the small JSON manifests WhaleDock publishes under
 * %LOCALAPPDATA%\WhaleDock\harness-bridge and serves them, plus allowlisted
 * wallpaper image bytes, over same-origin routes of the running DSH client.
 * Plugin-owned settings live under <DSH_HOME>/whaledock-background/settings.json.
 * No network, no new port, no dependency on WhaleDock's SQLite database.
 */
import { promises as fs } from 'node:fs'
import { existsSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'

export const name = 'whaledock-background'
export const inject = ['webServer']

const API_PREFIX = '/api/dsh-whaledock'
const DSH_HOME = process.env.DSH_HOME || path.join(os.homedir(), '.dsh')
const SETTINGS_DIR = path.join(DSH_HOME, 'whaledock-background')
const SETTINGS_FILE = path.join(SETTINGS_DIR, 'settings.json')
const DIAGNOSTICS_FILE = path.join(SETTINGS_DIR, 'diagnostics.json')
const LOCAL_APPDATA = process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local')
const WHALEDOCK_HOME = process.env.WHALEDOCK_HOME || path.join(LOCAL_APPDATA, 'WhaleDock')
const BRIDGE_CANDIDATES = Array.from(new Set([
  process.env.WHALEDOCK_BRIDGE_DIR,
  path.join(WHALEDOCK_HOME, 'harness-bridge'),
  path.join(LOCAL_APPDATA, 'WhaleDock', 'harness-bridge'),
  path.join(process.env.USERPROFILE || os.homedir(), 'AppData', 'Local', 'WhaleDock', 'harness-bridge'),
  path.join(os.homedir(), 'AppData', 'Local', 'WhaleDock', 'harness-bridge'),
  path.join(path.dirname(DSH_HOME), 'AppData', 'Local', 'WhaleDock', 'harness-bridge'),
].filter(Boolean)))
const BRIDGE_DIR =
  BRIDGE_CANDIDATES.find((dir) => existsSync(path.join(dir, 'state.json')) || existsSync(path.join(dir, 'library.json'))) ||
  BRIDGE_CANDIDATES[0] ||
  ''
const STATE_FILE = BRIDGE_DIR ? path.join(BRIDGE_DIR, 'state.json') : ''
const LIBRARY_FILE = BRIDGE_DIR ? path.join(BRIDGE_DIR, 'library.json') : ''

const DEFAULTS = Object.freeze({
  enabled: true,
  source: 'follow',
  fixedId: '',
  dimMode: 'whale',
  dim: 50,
  blur: 2,
  match: 0,
})

const IMAGE_TYPES = new Map([
  ['.jpg', 'image/jpeg'],
  ['.jpeg', 'image/jpeg'],
  ['.png', 'image/png'],
  ['.webp', 'image/webp'],
  ['.gif', 'image/gif'],
  ['.bmp', 'image/bmp'],
])

function clamp(value, min, max, fallback) {
  const number = Number(value)
  if (!Number.isFinite(number)) return fallback
  return Math.max(min, Math.min(max, Math.round(number)))
}

function normalizeSettings(value) {
  const source = value && typeof value === 'object' ? value : {}
  return {
    enabled: source.enabled !== false,
    source: source.source === 'fixed' ? 'fixed' : 'follow',
    fixedId: typeof source.fixedId === 'string' ? source.fixedId.slice(0, 160) : '',
    dimMode: source.dimMode === 'custom' ? 'custom' : 'whale',
    dim: clamp(source.dim, 0, 85, DEFAULTS.dim),
    blur: clamp(source.blur, 0, 40, DEFAULTS.blur),
    match: clamp(source.match, 0, 100, DEFAULTS.match),
  }
}

async function readJsonFile(file) {
  if (!file) return null
  try {
    return JSON.parse(await fs.readFile(file, 'utf8'))
  } catch (error) {
    if (error && error.code === 'ENOENT') return null
    throw error
  }
}

async function readSettings() {
  try {
    return normalizeSettings(await readJsonFile(SETTINGS_FILE))
  } catch (error) {
    console.warn('[whaledock-background] unreadable settings, using defaults:', error && error.message)
    return normalizeSettings(null)
  }
}

async function writeSettings(next) {
  await fs.mkdir(SETTINGS_DIR, { recursive: true })
  const tmp = path.join(SETTINGS_DIR, `.settings.${process.pid}.${Date.now()}.tmp`)
  try {
    await fs.writeFile(tmp, JSON.stringify(next, null, 2), 'utf8')
    await fs.rename(tmp, SETTINGS_FILE)
  } finally {
    await fs.rm(tmp, { force: true }).catch(() => {})
  }
}

function sendJson(res, status, payload, extraHeaders = {}) {
  const body = Buffer.from(JSON.stringify(payload), 'utf8')
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
    'Content-Length': body.length,
    'X-Content-Type-Options': 'nosniff',
    ...extraHeaders,
  })
  res.end(body)
}

async function readJsonBody(req, limit = 16 * 1024) {
  const chunks = []
  let size = 0
  for await (const chunk of req) {
    size += chunk.length
    if (size > limit) throw new Error('request body too large')
    chunks.push(chunk)
  }
  const text = Buffer.concat(chunks).toString('utf8').trim()
  return text ? JSON.parse(text) : {}
}

function publicCurrent(current) {
  if (!current || typeof current !== 'object' || typeof current.id !== 'string') return null
  return {
    id: current.id,
    title: typeof current.title === 'string' ? current.title : current.id,
    filename: typeof current.filename === 'string' ? current.filename : '',
    width: Number(current.width) || 0,
    height: Number(current.height) || 0,
    resolution: typeof current.resolution === 'string' ? current.resolution : '',
    fileSize: Number(current.fileSize) || 0,
    mtimeMs: Number(current.mtimeMs) || 0,
    token: typeof current.token === 'string' ? current.token : String(current.id),
    origin: current.origin === 'local' ? 'local' : 'wallhaven',
    favorite: Boolean(current.favorite),
    purity: typeof current.purity === 'string' ? current.purity : '',
    category: typeof current.category === 'string' ? current.category : '',
    localName: typeof current.localName === 'string' ? current.localName : '',
  }
}

function makeAssetUrl(route, id, token) {
  return `${API_PREFIX}/${route}?id=${encodeURIComponent(id)}&v=${encodeURIComponent(token || '')}`
}

function publicLibraryItem(item) {
  if (!item || typeof item !== 'object' || typeof item.id !== 'string') return null
  const token = typeof item.token === 'string' ? item.token : item.id
  return {
    id: item.id,
    title: typeof item.title === 'string' ? item.title : item.id,
    width: Number(item.width) || 0,
    height: Number(item.height) || 0,
    resolution: typeof item.resolution === 'string' ? item.resolution : '',
    token,
    origin: item.origin === 'local' ? 'local' : 'wallhaven',
    favorite: Boolean(item.favorite),
    purity: typeof item.purity === 'string' ? item.purity : '',
    category: typeof item.category === 'string' ? item.category : '',
    hasThumb: typeof item.thumbFile === 'string' && item.thumbFile.length > 0,
    imageUrl: makeAssetUrl('background', item.id, token),
    thumbUrl: makeAssetUrl('thumbnail', item.id, token),
  }
}

function safeInside(baseDir, fileName) {
  if (typeof baseDir !== 'string' || typeof fileName !== 'string' || !baseDir || !fileName) return null
  const base = path.resolve(baseDir)
  const target = path.resolve(base, fileName)
  if (target === base || !target.startsWith(base + path.sep)) return null
  return target
}

async function serveFile(req, res, file, contentType, etag, cacheControl) {
  let stat
  try {
    stat = await fs.stat(file)
  } catch (error) {
    if (error && error.code === 'ENOENT') {
      sendJson(res, 404, { ok: false, error: 'not found' })
      return
    }
    throw error
  }
  if (!stat.isFile()) {
    sendJson(res, 404, { ok: false, error: 'not found' })
    return
  }
  const headers = {
    'Content-Type': contentType,
    'Cache-Control': cacheControl,
    'X-Content-Type-Options': 'nosniff',
    ETag: etag,
    'Content-Length': stat.size,
  }
  const inm = String(req.headers['if-none-match'] || '')
  if (inm.split(',').some((value) => value.trim().replace(/^W\//, '') === etag || value.trim() === '*')) {
    res.writeHead(304, headers)
    res.end()
    return
  }
  res.writeHead(200, headers)
  if (req.method === 'HEAD') {
    res.end()
    return
  }
  const bytes = await fs.readFile(file)
  res.end(bytes)
}

async function handle(req, res) {
  const parsed = new URL(req.url || '/', 'http://localhost')
  const pathname = parsed.pathname
  if (!pathname.startsWith(API_PREFIX)) {
    sendJson(res, 404, { ok: false, error: 'not found' })
    return
  }
  const route = pathname.slice(API_PREFIX.length) || '/'
  const method = req.method || 'GET'
  const query = parsed.searchParams

  if (route === '/state' && (method === 'GET' || method === 'HEAD')) {
    const raw = await readJsonFile(STATE_FILE)
    const settings = await readSettings()
    if (!raw) {
      sendJson(res, 200, { ok: true, available: false, state: null, settings })
      return
    }
    const current = publicCurrent(raw.current)
    sendJson(res, 200, {
      ok: true,
      available: true,
      state: {
        schema: Number(raw.schema) || 1,
        appVersion: typeof raw.appVersion === 'string' ? raw.appVersion : '',
        generatedAt: Number(raw.generatedAt) || 0,
        revision: typeof raw.revision === 'string' ? raw.revision : '',
        current: current ? { ...current, imageUrl: makeAssetUrl('background', current.id, current.token) } : null,
        settings: {
          backgroundDim: clamp(raw.settings && raw.settings.backgroundDim, 0, 100, 60),
          backgroundBlur: clamp(raw.settings && raw.settings.backgroundBlur, 0, 40, 24),
        },
      },
      settings,
    })
    return
  }

  if (route === '/library' && (method === 'GET' || method === 'HEAD')) {
    const raw = await readJsonFile(LIBRARY_FILE)
    const settings = await readSettings()
    if (!raw) {
      sendJson(res, 200, { ok: true, available: false, items: [], count: 0, settings })
      return
    }
    const items = Array.isArray(raw.items) ? raw.items.map(publicLibraryItem).filter(Boolean) : []
    sendJson(res, 200, {
      ok: true,
      available: true,
      revision: typeof raw.revision === 'string' ? raw.revision : '',
      count: items.length,
      items,
      settings,
    })
    return
  }

  if (route === '/settings' && method === 'GET') {
    sendJson(res, 200, { ok: true, settings: await readSettings() })
    return
  }

  if (route === '/diagnostics' && method === 'GET') {
    const raw = await readJsonFile(DIAGNOSTICS_FILE)
    sendJson(res, 200, { ok: true, diagnostics: raw })
    return
  }

  if (route === '/diagnostics' && method === 'POST') {
    let body
    try {
      body = await readJsonBody(req, 24 * 1024)
    } catch (error) {
      sendJson(res, 400, { ok: false, error: 'invalid diagnostics body' })
      return
    }
    // Only the shape the Client half sends; no credentials or paths beyond values it computed.
    const report = {
      receivedAt: Date.now(),
      client: body && typeof body === 'object' ? body : {},
    }
    await fs.mkdir(SETTINGS_DIR, { recursive: true })
    await fs.writeFile(DIAGNOSTICS_FILE, JSON.stringify(report, null, 2), 'utf8')
    sendJson(res, 200, { ok: true })
    return
  }

  if (route === '/settings' && method === 'POST') {
    let body
    try {
      body = await readJsonBody(req)
    } catch (error) {
      sendJson(res, 400, { ok: false, error: 'invalid JSON body' })
      return
    }
    const current = await readSettings()
    const next = normalizeSettings({ ...current, ...body })
    try {
      await writeSettings(next)
    } catch (error) {
      console.error('[whaledock-background] could not save settings:', error && error.message)
      sendJson(res, 500, { ok: false, error: 'could not save settings' })
      return
    }
    sendJson(res, 200, { ok: true, settings: next })
    return
  }

  if ((route === '/background' || route === '/thumbnail') && (method === 'GET' || method === 'HEAD')) {
    const id = query.get('id') || ''
    if (!id || id.length > 160) {
      sendJson(res, 400, { ok: false, error: 'missing id' })
      return
    }
    const raw = await readJsonFile(LIBRARY_FILE)
    let item = raw && Array.isArray(raw.items) ? raw.items.find((entry) => entry && entry.id === id) : null
    if (!item && route === '/background' && raw) {
      // Rotation race: state.json may already name the new current image a
      // few milliseconds before library.json gains its entry. The state is
      // written by WhaleDock too, so use its filename as a trusted fallback
      // and keep the same path-traversal guard.
      const stateRaw = await readJsonFile(STATE_FILE)
      const current = stateRaw && stateRaw.current
      if (current && current.id === id && typeof current.filename === 'string') {
        item = { id: current.id, filename: current.filename, token: current.token, thumbFile: '' }
      }
    }
    if (!item) {
      sendJson(res, 404, { ok: false, error: 'wallpaper not found' })
      return
    }
    const token = typeof item.token === 'string' ? item.token : ''
    if (route === '/background') {
      const file = safeInside(raw.repoDir, item.filename)
      const ext = file ? path.extname(file).toLowerCase() : ''
      const type = IMAGE_TYPES.get(ext)
      if (!file || !type) {
        sendJson(res, 404, { ok: false, error: 'image not available' })
        return
      }
      const cacheControl = token && query.get('v') === token ? 'private, max-age=31536000, immutable' : 'no-store'
      await serveFile(req, res, file, type, `"${token || id}"`, cacheControl)
      return
    }
    const thumbFile = typeof item.thumbFile === 'string' && item.thumbFile ? safeInside(raw.thumbsDir, item.thumbFile) : null
    if (thumbFile) {
      try {
        const stat = await fs.stat(thumbFile)
        if (stat.isFile()) {
          await serveFile(req, res, thumbFile, 'image/jpeg', `"${token || id}-thumb"`, 'private, max-age=3600')
          return
        }
      } catch (error) {
        if (!error || error.code !== 'ENOENT') throw error
      }
    }
    // No cached thumbnail yet: fall back to the original; CSS crops it to the grid cell.
    const original = safeInside(raw.repoDir, item.filename)
    const ext = original ? path.extname(original).toLowerCase() : ''
    const type = IMAGE_TYPES.get(ext)
    if (!original || !type) {
      sendJson(res, 404, { ok: false, error: 'thumbnail not available' })
      return
    }
    await serveFile(req, res, original, type, `"${token || id}-thumbnail-original"`, 'private, max-age=3600')
    return
  }

  sendJson(res, 405, { ok: false, error: 'method not allowed' })
}

export function apply(ctx) {
  ctx.effect(
    () =>
      ctx.webServer.register({
        kind: 'prefix',
        path: API_PREFIX,
        handler: async (req, res) => {
          try {
            await handle(req, res)
          } catch (error) {
            console.error('[whaledock-background] route failed:', error && error.stack ? error.stack : error)
            if (!res.headersSent) {
              sendJson(res, 500, { ok: false, error: 'internal error' })
            } else {
              res.end()
            }
          }
        },
      }),
    'whaledock-background: local bridge routes',
  )
}
