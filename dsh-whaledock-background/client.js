/**
 * DSH client background plugin — Client half.
 *
 * Presentation only: one wallpaper layer behind the DSH client window and a
 * settings page in 设置 → 鲸坞背景. No session/agent hooks, no panel restyling.
 * Every DOM/CSS/timer write is owned by a Cordis effect and undone on dispose.
 */
window.__ModuleLoader__.load({
  id: 'dsh-whaledock-background',
  factory(require) {
    var module = { exports: {} }
    var React = require('react')
    var h = React.createElement
    var useState = React.useState
    var useEffect = React.useEffect

    var API = '/api/dsh-whaledock'
    var DEFAULTS = { enabled: true, source: 'follow', fixedId: '', dimMode: 'whale', dim: 50, blur: 2, match: 0 }
    var activeStore = null
    var POLL_MS = 2000

    // ------------------------------------------------------------- utilities
    function clamp(value, min, max, fallback) {
      var n = Number(value)
      if (!isFinite(n)) return fallback
      return Math.max(min, Math.min(max, Math.round(n)))
    }

    function normalizeSettings(value) {
      var s = value && typeof value === 'object' ? value : {}
      return {
        enabled: s.enabled !== false,
        source: s.source === 'fixed' ? 'fixed' : 'follow',
        fixedId: typeof s.fixedId === 'string' ? s.fixedId.slice(0, 160) : '',
        dimMode: s.dimMode === 'custom' ? 'custom' : 'whale',
        dim: clamp(s.dim, 0, 85, DEFAULTS.dim),
        blur: clamp(s.blur, 0, 40, DEFAULTS.blur),
        match: clamp(s.match, 0, 100, DEFAULTS.match),
      }
    }

    function errorText(error) {
      return error && error.message ? error.message : String(error)
    }

    function isPortrait(item) {
      if (!item) return false
      var width = Number(item.width)
      var height = Number(item.height)
      return width > 0 && height > width
    }

    async function getJson(url, options) {
      var response = await fetch(url, Object.assign({ cache: 'no-store' }, options || {}))
      var text = await response.text()
      var data = null
      try { data = text === '' ? null : JSON.parse(text) } catch (_) { data = null }
      if (!response.ok || !data || data.ok === false) {
        throw new Error((data && data.error) || ('HTTP ' + response.status))
      }
      return data
    }

    // ---------------------------------------------------------------- store
    function createStore() {
      var snapshot = {
        loading: true,
        settings: normalizeSettings(null),
        confirmedSettings: normalizeSettings(null),
        settingsReady: false,
        settingsError: '',
        bridge: null,
        bridgeAvailable: false,
        bridgeError: '',
        library: [],
        libraryAvailable: false,
        libraryLoaded: false,
        libraryError: '',
        saving: false,
        savedAt: 0,
        saveError: '',
        lastStateAt: 0,
        applyInfo: { state: 'starting', mode: 'off', title: '', message: '' },
      }
      var listeners = new Set()
      var disposed = false
      var pollTimer = null
      var saveTimer = null
      var localRevision = 0
      var libraryRequest = 0

      function emit() {
        listeners.forEach(function (listener) {
          try { listener(snapshot) } catch (error) {
            /* a view must never break the poller */
            console.error('[whaledock-background] view update failed', error)
          }
        })
      }
      function get() { return snapshot }
      function update(patch) {
        if (disposed) return
        snapshot = Object.assign({}, snapshot, patch)
        emit()
      }
      function subscribe(listener) {
        listeners.add(listener)
        return function () { listeners.delete(listener) }
      }

      async function refreshSettings() {
        var revision = localRevision
        try {
          var data = await getJson(API + '/settings')
          if (disposed || revision !== localRevision) return
          var loaded = normalizeSettings(data.settings)
          update({ settings: loaded, confirmedSettings: loaded, settingsReady: true, settingsError: '', saveError: '' })
        } catch (error) {
          if (disposed || revision !== localRevision) return
          update({ settingsReady: true, settingsError: errorText(error) })
        }
      }

      async function refreshState() {
        try {
          var data = await getJson(API + '/state')
          if (disposed) return
          update({
            bridge: data.state || null,
            bridgeAvailable: Boolean(data.available && data.state),
            bridgeError: '',
            lastStateAt: Date.now(),
          })
        } catch (error) {
          if (disposed) return
          update({ bridgeError: errorText(error) })
        }
      }

      async function refreshLibrary() {
        var request = ++libraryRequest
        try {
          var data = await getJson(API + '/library')
          if (disposed || request !== libraryRequest) return
          update({
            library: Array.isArray(data.items) ? data.items : [],
            libraryAvailable: Boolean(data.available),
            libraryLoaded: true,
            libraryError: '',
          })
        } catch (error) {
          if (disposed || request !== libraryRequest) return
          update({ libraryError: errorText(error), libraryLoaded: true })
        }
      }

      async function flushSettings(next, revision) {
        try {
          var data = await getJson(API + '/settings', {
            method: 'POST',
            headers: { 'content-type': 'application/json' },
            body: JSON.stringify(next),
          })
          if (disposed || revision !== localRevision) return
          var saved = normalizeSettings(data.settings)
          update({ settings: saved, confirmedSettings: saved, settingsReady: true, saving: false, savedAt: Date.now(), saveError: '' })
        } catch (error) {
          if (disposed || revision !== localRevision) return
          update({ settings: snapshot.confirmedSettings, saving: false, saveError: errorText(error) })
        }
      }

      function updateSettings(patch) {
        if (disposed) return
        var next = normalizeSettings(Object.assign({}, snapshot.settings, patch))
        localRevision += 1
        var revision = localRevision
        update({ settings: next, settingsReady: true, saving: true, saveError: '' })
        if (saveTimer !== null) clearTimeout(saveTimer)
        saveTimer = setTimeout(function () {
          saveTimer = null
          flushSettings(next, revision)
        }, 180)
      }

      function start() {
        pollTimer = setInterval(function () { refreshState() }, POLL_MS)
        Promise.allSettled([refreshSettings(), refreshState(), refreshLibrary()]).then(function () {
          if (!disposed) update({ loading: false })
        })
      }


      function dispose() {
        disposed = true
        if (pollTimer !== null) clearInterval(pollTimer)
        if (saveTimer !== null) clearTimeout(saveTimer)
        listeners.clear()
      }

      return {
        get: get,
        update: update,
        subscribe: subscribe,
        start: start,
        dispose: dispose,
        refreshSettings: refreshSettings,
        refreshState: refreshState,
        refreshLibrary: refreshLibrary,
        updateSettings: updateSettings,
      }
    }

    // ------------------------------------------------------------- controller
    function createController(store) {
      var body = document.body
      var style = document.createElement('style')
      style.id = 'dsh-whaledock-bg-dynamic'
      document.head.appendChild(style)
      var previous = body.getAttribute('data-dsh-whaledock-bg')

      var latest = null
      var loadedUrl = null
      var requestedUrl = null
      var generation = 0
      var nonce = 0
      var failedUrl = ''
      var failedAt = 0
      var currentMode = ''
      var suppress = false
      var lastInfoKey = ''
      var image = null
      var lastDiagKey = ''
      var lastDiagAt = 0

      function setApplyInfo(info) {
        var clean = Object.assign({ loading: false, error: '', message: '', mode: 'off', state: 'off', title: '' }, info || {})
        var key = JSON.stringify(clean)
        if (key === lastInfoKey) return
        lastInfoKey = key
        suppress = true
        try { store.update({ applyInfo: clean }) } finally { suppress = false }
      }

      function reportDiagnostics(info) {
        try {
          var key = JSON.stringify([info.state, info.mode, info.loading, info.error, info.itemId, style.textContent.slice(0, 180), style.textContent.length])
          var now = Date.now()
          if (key === lastDiagKey && now - lastDiagAt < 30000) return
          lastDiagKey = key
          lastDiagAt = now
          var cs = getComputedStyle(body)
          var before = getComputedStyle(body, '::before')
          var root = document.getElementById('root')
          var rootCs = root ? getComputedStyle(root) : null
          var payload = {
            time: now,
            href: location.href,
            readyState: document.readyState,
            info: info,
            bodyAttr: body.getAttribute('data-dsh-whaledock-bg'),
            styleLength: style.textContent.length,
            bodyBackground: cs.backgroundColor,
            baseToken: cs.getPropertyValue('--dsw-alias-bg-base').trim(),
            layer1Token: cs.getPropertyValue('--dsw-alias-bg-layer-1').trim(),
            sidebarToken: cs.getPropertyValue('--dsw-specific-sidebar-fill').trim(),
            beforeContent: before.content,
            beforeBackground: String(before.backgroundImage || '').slice(0, 320),
            beforeFilter: before.filter,
            beforeZIndex: before.zIndex,
            beforePosition: before.position,
            rootBackground: rootCs ? rootCs.backgroundColor : null,
            htmlBackground: getComputedStyle(document.documentElement).backgroundColor,
          }
          fetch(API + '/diagnostics', {
            method: 'POST',
            headers: { 'content-type': 'application/json' },
            body: JSON.stringify(payload),
          }).catch(function () { /* diagnostics are best-effort */ })
        } catch (_) { /* diagnostics must never break the background */ }
      }

      function releaseBackground() {
        style.textContent = ''
        if (previous === null) body.removeAttribute('data-dsh-whaledock-bg')
        else body.setAttribute('data-dsh-whaledock-bg', previous)
      }

      function clear(info) {
        generation += 1
        requestedUrl = null
        loadedUrl = null
        failedUrl = ''
        failedAt = 0
        latest = null
        image = null
        releaseBackground()
        currentMode = ''
        reportDiagnostics(Object.assign({}, info || { state: 'no-image', mode: 'off' }, { loading: false, error: '' }))
        setApplyInfo(info || { state: 'no-image', mode: 'off', message: '没有可用的壁纸' })
      }

      function candidate(snapshot) {
        var settings = snapshot.settings
        if (!settings.enabled) {
          return { info: { state: 'disabled', mode: 'off', message: '已关闭，使用 DSH 默认背景' } }
        }
        var source = snapshot.bridge && snapshot.bridge.settings ? snapshot.bridge.settings : null
        var dim = settings.dimMode === 'custom' ? settings.dim : (source ? source.backgroundDim : 60)
        var blur = settings.dimMode === 'custom' ? settings.blur : (source ? source.backgroundBlur : 2)
        dim = clamp(dim, 0, 100, 60)
        blur = clamp(blur, 0, 40, 2)
        if (settings.source === 'fixed') {
          if (!snapshot.libraryLoaded) {
            return { info: { state: 'library-loading', mode: 'fixed', title: '', message: '正在读取鲸坞图库…' } }
          }
          var item = null
          for (var i = 0; i < snapshot.library.length; i += 1) {
            if (snapshot.library[i].id === settings.fixedId) { item = snapshot.library[i]; break }
          }
          if (!item) {
            return {
              info: {
                state: 'missing-fixed', mode: 'fixed', title: '',
                message: settings.fixedId ? '固定壁纸不在鲸坞图库里了，请重新选一张' : '还没选固定壁纸',
              },
            }
          }
          if (isPortrait(item)) {
            return {
              info: {
                state: 'portrait-fixed', mode: 'fixed', title: item.title, itemId: item.id,
                resolution: item.resolution, message: '这张是竖屏壁纸，DSH 只能横向用，请换一张横图',
              },
            }
          }
          return {
            url: item.imageUrl, dim: dim, blur: blur,
            info: { state: 'ready', mode: 'fixed', title: item.title, itemId: item.id, resolution: item.resolution },
          }
        }
        if (!snapshot.bridgeAvailable || !snapshot.bridge) {
          return {
            info: { state: 'no-bridge', mode: 'follow', message: snapshot.bridgeError ? ('读取鲸坞桥失败：' + snapshot.bridgeError) : '还没收到鲸坞的壁纸桥。启动鲸坞后会自动出现' },
          }
        }
        if (!snapshot.bridge.current) {
          return { info: { state: 'no-current', mode: 'follow', message: '鲸坞当前没有壁纸。先在鲸坞里换一张' } }
        }
        var current = snapshot.bridge.current
        if (isPortrait(current)) {
          return {
            keep: true,
            info: {
              state: 'portrait-skip', mode: 'follow', title: current.title, itemId: current.id,
              resolution: current.resolution, message: '鲸坞当前是竖屏壁纸，DSH 不跟随，等待下一张横图',
            },
          }
        }
        return {
          url: current.imageUrl, dim: dim, blur: blur,
          info: { state: 'ready', mode: 'follow', title: current.title, itemId: current.id, resolution: current.resolution },
        }
      }

      function tokenCss(dark) {
        // Main reading surfaces are transparent; the only theme tint is the
        // optional match-degree layer in body::before. Popups/menus stay
        // nearly opaque so their text never mixes with the wallpaper.
        var selector = dark
          ? 'html body[data-dsh-whaledock-bg="on"][data-ds-dark-theme]'
          : 'html body[data-dsh-whaledock-bg="on"]'
        var block = [
          selector + ' {',
          '  --dsw-alias-bg-base: transparent;',
          '  --dsw-alias-bg-layer-1: transparent;',
          '  --dsw-alias-bg-layer-2: transparent;',
          '  --dsw-alias-bg-layer-3: transparent;',
          '  --dsw-alias-bg-overlay: ' + (dark ? 'rgba(22, 27, 36, 0.965)' : 'rgba(252, 253, 255, 0.975)') + ';',
          '  --dsw-specific-sidebar-fill: transparent;',
          '  --dsw-specific-menu: ' + (dark ? 'rgba(24, 29, 38, 0.975)' : 'rgba(252, 253, 255, 0.975)') + ';',
          '}',
        ]
        return block.join('\n')
      }

      function applyStyle(c, animate, matchValue) {
        var alpha = Math.max(0, Math.min(0.9, c.dim / 100))
        var blur = Math.max(0, Math.min(40, c.blur))
        var match = Math.max(0, Math.min(1, Number(matchValue) / 100 || 0))
        var n = ++nonce
        var animation = animate
          ? '  animation: wd-bg-in-' + n + ' 460ms ease-out both;\n@keyframes wd-bg-in-' + n + ' { from { opacity: 0; } to { opacity: 1; } }'
          : ''
        var dimColor = 'rgba(0, 0, 0, ' + alpha.toFixed(3) + ')'
        var dimLayer = 'linear-gradient(' + dimColor + ', ' + dimColor + ')'
        var imageLayer = 'url(' + JSON.stringify(c.url) + ')'
        // Match degree blends the wallpaper toward the *current DSH theme's*
        // base colour: light → near-white veil, dark → near-black veil. 0%
        // means both the tint and dim are transparent, so the original image
        // is shown unmodified.
        var lightTint = 'linear-gradient(rgba(249, 250, 251, ' + match.toFixed(3) + '), rgba(249, 250, 251, ' + match.toFixed(3) + '))'
        var darkTint = 'linear-gradient(rgba(10, 13, 18, ' + match.toFixed(3) + '), rgba(10, 13, 18, ' + match.toFixed(3) + '))'
        var lines = [
          'html body[data-dsh-whaledock-bg="on"] { background-color: transparent !important; }',
          'html body[data-dsh-whaledock-bg="on"] #root { background: transparent !important; }',
          'html body[data-dsh-whaledock-bg="on"]::before {',
          '  content: ""; position: fixed; inset: -64px; z-index: -1; pointer-events: none;',
          '  background-image: ' + lightTint + ', ' + dimLayer + ', ' + imageLayer + ';',
          '  background-size: cover; background-position: center; background-repeat: no-repeat;',
          '  filter: blur(' + blur + 'px); transform: translateZ(0);',
          animation,
          '}',
        ]
        lines.push(
          'html body[data-dsh-whaledock-bg="on"][data-ds-dark-theme]::before {',
          '  background-image: ' + darkTint + ', ' + dimLayer + ', ' + imageLayer + ';',
          '}',
        )
        lines.push(tokenCss(false), tokenCss(true))
        style.textContent = lines.join('\n')
        body.setAttribute('data-dsh-whaledock-bg', 'on')
        currentMode = c.info && c.info.mode ? c.info.mode : ''
        reportDiagnostics(Object.assign({}, c.info, { loading: false, error: '', applied: true }))
      }

      function update(snapshot) {
        if (suppress) return
        var c = candidate(snapshot)
        if (!c.url) {
          if (c.keep) {
            // A portrait wallpaper is skipped. Keep the last accepted
            // landscape image only if this very layer is what is showing.
            if (loadedUrl && currentMode === 'follow') {
              var skipped = Object.assign({}, c.info, { loading: false, message: '鲸坞当前是竖屏壁纸，DSH 不跟随，保留上一张横图' })
              setApplyInfo(skipped)
              reportDiagnostics(skipped)
              return
            }
          }
          clear(Object.assign({}, c.info, { loading: false }))
          return
        }
        latest = c
        if (c.url === failedUrl) {
          var retryFixed = store.get().settings.source === 'fixed'
          var retryMessage = retryFixed
            ? '背景图加载失败，可能固定图片已被移走，请到「固定一张」重新选择'
            : '背景图加载失败，正在自动重试…'
          if (Date.now() - failedAt < 1200) {
            setApplyInfo(Object.assign({}, c.info, { state: 'image-error', error: retryMessage, message: retryMessage }))
            return
          }
          // A transient 404 can happen while the two WhaleDock bridge
          // manifests are being refreshed around a rotation, or when the old
          // image was just evicted. Retry the same URL after a short pause.
          failedUrl = ''
        }
        if (loadedUrl === c.url) {
          applyStyle(c, false, snapshot.settings.match)
          setApplyInfo(c.info)
          return
        }
        if (requestedUrl === c.url) {
          setApplyInfo(Object.assign({}, c.info, { loading: true }))
          return
        }
        var my = ++generation
        requestedUrl = c.url
        loadedUrl = null
        image = null
        setApplyInfo(Object.assign({}, c.info, { loading: true }))
        var preload = new Image()
        preload.decoding = 'async'
        preload.onload = function () {
          if (my !== generation) return
          loadedUrl = c.url
          failedUrl = ''
          failedAt = 0
          image = preload
          var target = latest && latest.url === c.url ? latest : c
          applyStyle(target, true, store.get().settings.match)
          setApplyInfo(target.info)
        }
        preload.onerror = function () {
          if (my !== generation) return
          failedUrl = c.url
          failedAt = Date.now()
          requestedUrl = null
          loadedUrl = null
          image = null
          generation += 1
          // Keep the last good image on screen while we refresh the index and
          // retry; only a definitive no-image state clears the background.
          var fixedFailed = store.get().settings.source === 'fixed'
          var failedMessage = fixedFailed
            ? '背景图加载失败，可能固定图片已被移走，请到「固定一张」重新选择'
            : '背景图加载失败，正在自动重试…'
          setApplyInfo(Object.assign({}, c.info, { state: 'image-error', error: failedMessage, message: failedMessage }))
          store.refreshLibrary()
        }
        preload.src = c.url
      }

      var unsubscribe = store.subscribe(update)
      update(store.get())

      function dispose() {
        unsubscribe()
        generation += 1
        latest = null
        requestedUrl = null
        loadedUrl = null
        image = null
        releaseBackground()
        style.remove()
      }

      return { dispose: dispose }
    }

    var activeDimDrag = null

    function createDimDrag(store) {
      var FIELDS = {
        dim: { label: '暗化', min: 0, max: 85, unit: '%' },
        blur: { label: '模糊', min: 0, max: 40, unit: ' px' },
        match: { label: '主题匹配度', min: 0, max: 100, unit: '%' },
      }
      var hud = document.createElement('div')
      hud.className = 'wdbg-dim-hud'
      hud.setAttribute('data-open', 'false')
      hud.innerHTML = [
        '<div class="wdbg-dim-hud-label"><span class="wdbg-dim-hud-title">暗化</span>',
        '<strong class="wdbg-dim-hud-value">0%</strong>',
        '<span class="wdbg-dim-hud-hint">左右拖动 · 松开返回设置</span></div>',
        '<div class="wdbg-dim-track"><div class="wdbg-dim-fill"></div><div class="wdbg-dim-thumb"></div></div>',
      ].join('')
      document.body.appendChild(hud)
      var titleEl = hud.querySelector('.wdbg-dim-hud-title')
      var valueEl = hud.querySelector('.wdbg-dim-hud-value')
      var fillEl = hud.querySelector('.wdbg-dim-fill')
      var thumbEl = hud.querySelector('.wdbg-dim-thumb')
      var rect = null
      var active = false
      var activeField = 'dim'
      var hiddenPortal = null

      function fieldConfig(field) { return FIELDS[field] || FIELDS.dim }

      function findSettingsPortal() {
        var dialog = document.querySelector('[data-shortcut-modal="settings"]')
        if (!dialog) {
          var dialogs = document.querySelectorAll('[role="dialog"][aria-modal="true"]')
          dialog = dialogs.length ? dialogs[dialogs.length - 1] : null
        }
        if (!dialog) return null
        var portal = dialog
        while (portal && portal.parentNode && portal.parentNode !== document.body) portal = portal.parentNode
        if (portal && portal.parentNode === document.body && portal.id !== 'root') return portal
        return dialog
      }

      function syncVisuals(value, field) {
        var cfg = fieldConfig(field)
        var val = Math.max(cfg.min, Math.min(cfg.max, Number(value) || 0))
        titleEl.textContent = cfg.label
        valueEl.textContent = val + cfg.unit
        var pct = ((val - cfg.min) / (cfg.max - cfg.min) * 100).toFixed(2) + '%'
        fillEl.style.width = pct
        thumbEl.style.left = pct
      }

      function updateFromX(clientX) {
        if (!rect) return
        var cfg = fieldConfig(activeField)
        var ratio = (clientX - rect.left) / Math.max(1, rect.width)
        var val = cfg.min + Math.round(Math.max(0, Math.min(1, ratio)) * (cfg.max - cfg.min))
        var patch = {}
        patch[activeField] = val
        store.updateSettings(patch)
        syncVisuals(val, activeField)
      }

      function onMove(event) { updateFromX(event.clientX) }
      function onUp() { endDrag() }
      function onKey(event) { if (event.key === 'Escape') { event.preventDefault(); endDrag() } }

      function endDrag() {
        if (!active) return
        active = false
        window.removeEventListener('pointermove', onMove, true)
        window.removeEventListener('pointerup', onUp, true)
        window.removeEventListener('pointercancel', onUp, true)
        window.removeEventListener('keydown', onKey, true)
        hud.setAttribute('data-open', 'false')
        document.body.removeAttribute('data-dsh-whaledock-preview')
        if (hiddenPortal) {
          hiddenPortal.removeAttribute('data-dsh-whaledock-preview-hide')
          hiddenPortal = null
        }
      }

      function begin(event, field) {
        if (active) return
        var key = FIELDS[field] ? field : 'dim'
        var current = store.get().settings
        if (!current.enabled) return
        if (key !== 'match' && current.dimMode !== 'custom') return
        if (event.button !== undefined && event.button !== 0 && event.pointerType !== 'touch') return
        event.preventDefault()
        var input = event.currentTarget
        if (!input || typeof input.getBoundingClientRect !== 'function') return
        var box = input.getBoundingClientRect()
        rect = { left: box.left, top: box.top, width: box.width, height: box.height }
        active = true
        activeField = key
        hiddenPortal = findSettingsPortal()
        if (hiddenPortal) hiddenPortal.setAttribute('data-dsh-whaledock-preview-hide', '')
        document.body.setAttribute('data-dsh-whaledock-preview', 'dim')
        hud.style.left = box.left + 'px'
        hud.style.top = box.top + 'px'
        hud.style.width = box.width + 'px'
        hud.style.height = Math.max(18, box.height) + 'px'
        hud.setAttribute('data-open', 'true')
        syncVisuals(current[key], activeField)
        updateFromX(event.clientX)
        window.addEventListener('pointermove', onMove, true)
        window.addEventListener('pointerup', onUp, true)
        window.addEventListener('pointercancel', onUp, true)
        window.addEventListener('keydown', onKey, true)
      }

      var unsubscribe = store.subscribe(function (snapshot) {
        if (active) syncVisuals(snapshot.settings[activeField], activeField)
      })
      function dispose() {
        endDrag()
        unsubscribe()
        hud.remove()
      }
      return { begin: begin, dispose: dispose }
    }

    // -------------------------------------------------------------- React UI
    function useStore(store) {
      var pair = useState(store ? store.get() : null)
      var setValue = pair[1]
      useEffect(function () {
        if (!store) return undefined
        setValue(store.get())
        return store.subscribe(function () { setValue(store.get()) })
      }, [store])
      return pair[0]
    }

    function StatusDot(props) {
      return h('span', { className: 'wdbg-dot wdbg-dot-' + (props.tone || 'wait'), 'aria-hidden': true })
    }

    function Toggle(props) {
      return h('button', {
        type: 'button',
        role: 'switch',
        'aria-checked': Boolean(props.checked),
        'aria-label': props.label || '开关',
        className: 'wdbg-switch' + (props.checked ? ' wdbg-switch-on' : ''),
        disabled: Boolean(props.disabled),
        onClick: function () { if (!props.disabled) props.onChange(!props.checked) },
      }, h('span', { className: 'wdbg-switch-thumb' }))
    }

    function Segmented(props) {
      return h('div', { className: 'wdbg-segment', role: 'group', 'aria-label': props.label || '' },
        props.options.map(function (option) {
          var on = props.value === option.value
          return h('button', {
            key: option.value,
            type: 'button',
            className: 'wdbg-seg' + (on ? ' wdbg-seg-on' : ''),
            'aria-pressed': on,
            onClick: function () { props.onChange(option.value) },
          }, option.label)
        }))
    }

    function RangeRow(props) {
      return h('label', { className: 'wdbg-range-row' },
        h('div', { className: 'wdbg-range-head' },
          h('span', { className: 'wdbg-range-label' }, props.label),
          h('span', { className: 'wdbg-range-value' }, String(props.value) + props.unit)),
        h('input', {
          type: 'range', className: 'wdbg-range', min: props.min, max: props.max, step: 1,
          value: props.value, 'aria-label': props.label,
          onChange: function (event) { props.onChange(Number(event.target.value)) },
          onPointerDown: props.onPointerDown,
        }))
    }

    function describeStatus(snapshot, settings) {
      if (!settings.enabled) return { tone: 'off', text: '已关闭 · 当前显示 DSH 默认背景' }
      if (settings.source === 'fixed') {
        if (!snapshot.libraryLoaded) return { tone: 'wait', text: '正在读取鲸坞图库…' }
        if (snapshot.libraryError) return { tone: 'error', text: '读取图库失败：' + snapshot.libraryError }
        var foundItem = null
        for (var i = 0; i < snapshot.library.length; i += 1) {
          if (snapshot.library[i].id === settings.fixedId) { foundItem = snapshot.library[i]; break }
        }
        if (!settings.fixedId) return { tone: 'wait', text: '固定一张：请从下面的鲸坞图库里选一张壁纸。' }
        if (!foundItem) return { tone: 'error', text: '固定壁纸已经不在鲸坞图库里了，请重新选一张。' }
        if (isPortrait(foundItem)) return { tone: 'error', text: '这张是竖屏壁纸，DSH 只能横向用，请换一张横图。' }
        var info = snapshot.applyInfo || {}
        if (info.error) return { tone: 'error', text: info.error }
        return { tone: 'ok', text: '固定壁纸 · 《' + (info.title || foundItem.title) + '》 · 不跟随鲸坞轮播' + (info.loading ? ' · 正在加载图片…' : '') }
      }
      if (snapshot.bridgeError) return { tone: 'error', text: '读取鲸坞桥失败：' + snapshot.bridgeError }
      if (!snapshot.bridgeAvailable || !snapshot.bridge) {
        return { tone: 'wait', text: '还没收到鲸坞的壁纸桥。启动鲸坞后，它会把当前壁纸交到这里。' }
      }
      var current = snapshot.bridge.current
      if (!current) return { tone: 'wait', text: '鲸坞当前没有壁纸。先在鲸坞里换一张。' }
      var applyInfo = snapshot.applyInfo || {}
      if (isPortrait(current)) {
        return { tone: 'wait', text: applyInfo.state === 'portrait-skip' && applyInfo.message ? applyInfo.message : '鲸坞当前是竖屏壁纸，DSH 不跟随，等待下一张横图。' }
      }
      if (applyInfo.error) return { tone: 'error', text: applyInfo.error }
      return {
        tone: 'ok',
        text: '跟随鲸坞当前 · 《' + current.title + '》 · ' + current.resolution + (applyInfo.loading ? ' · 正在加载图片…' : ''),
      }
    }

    function SettingsPage(props) {
      var store = props.store
      var snapshot = useStore(store)
      useEffect(function () {
        if (!store) return undefined
        store.refreshLibrary()
        store.refreshState()
        return undefined
      }, [store])

      if (!store || !snapshot) {
        return h('div', { className: 'wdbg-page' }, h('div', { className: 'wdbg-title' }, '鲸坞背景'), h('div', { className: 'wdbg-sub' }, '正在准备设置…'))
      }

      var settings = snapshot.settings || normalizeSettings(null)
      var bridge = snapshot.bridge
      var status = describeStatus(snapshot, settings)
      var info = snapshot.applyInfo || {}
      var whaleDim = bridge && bridge.settings ? bridge.settings.backgroundDim : null
      var whaleBlur = bridge && bridge.settings ? bridge.settings.backgroundBlur : null
      var library = snapshot.library || []
      // DSH is a landscape workspace: portrait wallpaper is skipped in follow
      // mode and never offered as a fixed pick.
      var landscapeLibrary = library.filter(function (item) { return !isPortrait(item) })
      var portraitCount = library.length - landscapeLibrary.length
      var fixedItem = null
      for (var i = 0; i < library.length; i += 1) if (library[i].id === settings.fixedId) { fixedItem = library[i]; break }

      function chooseSource(nextSource) {
        if (nextSource === settings.source) return
        var patch = { source: nextSource }
        if (nextSource === 'fixed' && !settings.fixedId) {
          var preferred = bridge && bridge.current && !isPortrait(bridge.current) ? bridge.current.id : ''
          var pick = null
          for (var j = 0; j < landscapeLibrary.length; j += 1) {
            if (landscapeLibrary[j].id === preferred) { pick = landscapeLibrary[j]; break }
          }
          if (!pick && landscapeLibrary.length > 0) pick = landscapeLibrary[0]
          if (pick) patch.fixedId = pick.id
        }
        store.updateSettings(patch)
      }

      function chooseFixed(item) {
        store.updateSettings({ source: 'fixed', fixedId: item.id })
      }

      var saveLine = snapshot.saving
        ? '正在保存…'
        : (snapshot.saveError ? '保存失败，已还原上一份设置：' + snapshot.saveError
          : (snapshot.settingsError ? '读取设置失败：' + snapshot.settingsError
            : (snapshot.savedAt ? '自动保存 · 立即生效' : '')))

      var children = [
        h('div', { key: 'head', className: 'wdbg-head' },
          h('div', null,
            h('div', { className: 'wdbg-title' }, '鲸坞背景'),
            h('div', { className: 'wdbg-sub' }, '让 DSH 客户端背景跟着鲸坞的当前壁纸走。只动色彩与壁纸层，不重排版、不改聊天内容；鲸坞里的壁纸、轮播和设置不会被动。'))),
        h('div', { key: 'status', className: 'wdbg-card wdbg-status-card' },
          h('div', { className: 'wdbg-card-head' },
            h('div', { className: 'wdbg-status-line' },
              h(StatusDot, { tone: status.tone }),
              h('div', null,
                h('div', { className: 'wdbg-card-title' }, '背景状态'),
                h('div', { className: 'wdbg-hint wdbg-status-text', role: 'status', 'aria-live': 'polite' }, status.text),
                h('div', { className: 'wdbg-meta' }, snapshot.lastStateAt ? ('上次收到鲸坞状态：' + new Date(snapshot.lastStateAt).toLocaleTimeString()) : '正在等待鲸坞状态…'))),
            h('div', { className: 'wdbg-control' },
              h('span', { className: 'wdbg-control-label' }, '启用鲸坞背景'),
              h(Toggle, { checked: settings.enabled, label: '启用鲸坞背景', onChange: function (value) { store.updateSettings({ enabled: value }) } })))),
        h('div', { key: 'source', className: 'wdbg-card' },
          h('div', { className: 'wdbg-card-top' },
            h('div', null,
              h('div', { className: 'wdbg-card-title' }, '壁纸来源'),
              h('div', { className: 'wdbg-hint' }, '「跟随」会实时跟着鲸坞的桌面壁纸，遇到竖屏图自动跳过并保留上一张横图；「固定」只显示你从鲸坞图库里挑的那一张横图，鲸坞轮播也不会把它换走。')),
            h(Segmented, {
              label: '壁纸来源', value: settings.source,
              options: [{ value: 'follow', label: '跟随鲸坞当前' }, { value: 'fixed', label: '固定一张' }],
              onChange: chooseSource,
            })),
          settings.source === 'fixed'
            ? h('div', { className: 'wdbg-picker' },
                h('div', { className: 'wdbg-picker-head' },
                  h('div', { className: 'wdbg-hint' }, '鲸坞图库' + (!snapshot.libraryLoaded ? ' · 正在读取…' : (snapshot.libraryAvailable ? ' · ' + landscapeLibrary.length + ' 张横图' + (portraitCount > 0 ? '（已忽略 ' + portraitCount + ' 张竖图）' : '') : ' · 还没读到图库')) + (fixedItem ? ' · 已选《' + fixedItem.title + '》' : '')),
                  h('button', { type: 'button', className: 'wdbg-linkbtn', onClick: function () { store.refreshLibrary() } }, '刷新图库')),
                snapshot.libraryError
                  ? h('div', { className: 'wdbg-hint wdbg-error' }, '读取图库失败：' + snapshot.libraryError)
                  : !snapshot.libraryLoaded
                    ? h('div', { className: 'wdbg-hint' }, '正在读取鲸坞图库…')
                    : landscapeLibrary.length === 0
                      ? h('div', { className: 'wdbg-hint' }, library.length > 0 ? '图库里只有竖屏壁纸；DSH 只能横向用，先往鲸坞里抓几张横图或把横图拖进去。' : '图库还是空的；先到鲸坞里抓图，或把本地图片拖进鲸坞。')
                      : h('div', { className: 'wdbg-grid', role: 'group', 'aria-label': '鲸坞图库' },
                        landscapeLibrary.map(function (item) {
                          var selected = item.id === settings.fixedId
                          var meta = (item.origin === 'local' ? '本地 · ' : '') + (item.resolution || '')
                          return h('button', {
                            key: item.id, type: 'button', title: item.title + ' · ' + (item.resolution || ''),
                            className: 'wdbg-thumb' + (selected ? ' wdbg-thumb-on' : ''),
                            'aria-pressed': selected,
                            onClick: function () { chooseFixed(item) },
                          },
                            h('img', { src: item.thumbUrl, alt: '', loading: 'lazy', draggable: false }),
                            selected ? h('span', { className: 'wdbg-thumb-check', 'aria-hidden': true }, '✓') : null,
                            h('span', { className: 'wdbg-thumb-meta' },
                              h('span', { className: 'wdbg-thumb-title' }, item.title),
                              h('span', { className: 'wdbg-thumb-sub' }, meta)))
                        })))
            : null),
        h('div', { key: 'effect', className: 'wdbg-card' },
          h('div', { className: 'wdbg-card-top' },
            h('div', null,
              h('div', { className: 'wdbg-card-title' }, '画面效果'),
              h('div', { className: 'wdbg-hint' }, '暗化只把壁纸压暗；主题匹配度让壁纸向当前 DSH 浅/深主题的底色靠拢。匹配度 0% 不加任何色罩，所以暗化 0% 就是鲸坞原图。模糊只作用在底图上，不糊文字和按钮。')),
            h('div', { className: 'wdbg-control' },
              h('span', { className: 'wdbg-control-label' }, '沿用鲸坞的暗化与模糊'),
              h(Toggle, {
                checked: settings.dimMode === 'whale', label: '沿用鲸坞的暗化与模糊',
                onChange: function (value) {
                  if (value) store.updateSettings({ dimMode: 'whale' })
                  else store.updateSettings({
                    dimMode: 'custom',
                    dim: whaleDim === null ? settings.dim : clamp(whaleDim, 0, 85, settings.dim),
                    blur: whaleBlur === null ? settings.blur : clamp(whaleBlur, 0, 40, settings.blur),
                  })
                },
              }))),
          settings.dimMode === 'whale'
            ? h('div', { className: 'wdbg-effect-note' },
                h('span', null, whaleDim === null ? '鲸坞设置暂时没读到' : '鲸坞当前：暗化 ' + whaleDim + '% · 模糊 ' + whaleBlur + ' px'),
                h('span', { className: 'wdbg-meta' }, '想单独调就关掉上面的开关'))
            : h('div', { className: 'wdbg-sliders' },
                h(RangeRow, {
                  label: '暗化', value: settings.dim, min: 0, max: 85, unit: '%',
                  onChange: function (value) { store.updateSettings({ dim: value }) },
                  onPointerDown: function (event) { if (activeDimDrag) activeDimDrag.begin(event, 'dim') },
                }),
                h(RangeRow, {
                  label: '模糊', value: settings.blur, min: 0, max: 40, unit: ' px',
                  onChange: function (value) { store.updateSettings({ blur: value }) },
                  onPointerDown: function (event) { if (activeDimDrag) activeDimDrag.begin(event, 'blur') },
                }),
                h('div', { className: 'wdbg-preview-row' },
                  h('span', { className: 'wdbg-hint' }, '按住暗化 / 模糊滑条左右拖动：设置面板会让位给当前对话，滑条留在原位、背景实时变化；松开或按 Esc 回到设置。'))),
          h('div', { className: 'wdbg-match-block' },
            h(RangeRow, {
              label: '主题匹配度', value: settings.match, min: 0, max: 100, unit: '%',
              onChange: function (value) { store.updateSettings({ match: value }) },
              onPointerDown: function (event) { if (activeDimDrag) activeDimDrag.begin(event, 'match') },
            }),
            h('div', { className: 'wdbg-hint' }, '0% = 不加主题色罩，保留原图颜色；越高，壁纸越接近当前浅/深主题的底色，文字越容易读。按住滑条左右拖动也会进入原位沉浸预览。'))),
        h('div', { key: 'foot', className: 'wdbg-foot' },
          h('span', { className: 'wdbg-hint' }, '鲸坞没开时，DSH 继续显示最后一次接到的壁纸；桥文件不存在或插件停用后回到 DSH 默认背景。'),
          saveLine ? h('span', { className: 'wdbg-save', role: 'status', 'aria-live': 'polite' }, saveLine) : null),
      ]
      return h('div', { className: 'wdbg-page' }, children)
    }

    // ------------------------------------------------------------------ CSS
    var BASE_CSS = [
      '.wdbg-page { padding: 22px 26px 44px; max-width: 940px; color: var(--dsw-alias-label-primary, #e8edf2); font-family: inherit; }',
      '.wdbg-head { margin-bottom: 2px; }',
      '.wdbg-title { font-size: 22px; font-weight: 650; letter-spacing: .01em; line-height: 1.3; }',
      '.wdbg-sub { margin-top: 7px; max-width: 780px; color: var(--dsw-alias-label-secondary, #9aa5b1); font-size: 12.5px; line-height: 1.75; }',
      '.wdbg-card { margin-top: 14px; padding: 16px 18px; border: 1px solid var(--dsw-alias-border-l1, rgba(255,255,255,.11)); border-radius: 14px; background: color-mix(in srgb, var(--dsw-alias-label-primary, #fff) 5%, transparent); }',
      '.wdbg-card-top, .wdbg-card-head { display: flex; align-items: center; justify-content: space-between; gap: 16px; }',
      '.wdbg-card-title { font-size: 13.5px; font-weight: 650; line-height: 1.45; }',
      '.wdbg-hint { margin-top: 4px; color: var(--dsw-alias-label-secondary, #9aa5b1); font-size: 12px; line-height: 1.65; }',
      '.wdbg-meta { margin-top: 7px; color: var(--dsw-alias-label-secondary, #9aa5b1); font-size: 11.5px; line-height: 1.5; }',
      '.wdbg-status-card { padding-bottom: 15px; }',
      '.wdbg-status-line { display: flex; align-items: flex-start; gap: 10px; min-width: 0; }',
      '.wdbg-dot { flex: none; width: 8px; height: 8px; margin-top: 6px; border-radius: 50%; background: var(--dsw-alias-state-idle-primary, #8b96a3); }',
      '.wdbg-dot-ok { background: var(--dsw-alias-state-success-primary, #4ac28a); box-shadow: 0 0 0 3px color-mix(in srgb, var(--dsw-alias-state-success-primary, #4ac28a) 16%, transparent); }',
      '.wdbg-dot-wait { background: var(--dsw-alias-state-warn-primary, #e5a84b); }',
      '.wdbg-dot-error { background: var(--dsw-alias-state-error-primary, #e06c75); }',
      '.wdbg-dot-off { background: var(--dsw-alias-state-idle-primary, #8b96a3); }',
      '.wdbg-status-text { color: var(--dsw-alias-label-primary, #e8edf2); font-size: 12.5px; word-break: break-word; }',
      '.wdbg-control { display: flex; align-items: center; gap: 9px; flex: none; }',
      '.wdbg-control-label { white-space: nowrap; color: var(--dsw-alias-label-secondary, #9aa5b1); font-size: 12px; }',
      '.wdbg-switch { position: relative; width: 38px; height: 22px; flex: none; border: 1px solid var(--dsw-alias-border-l2, rgba(255,255,255,.18)); border-radius: 999px; background: color-mix(in srgb, var(--dsw-alias-label-primary, #fff) 14%, transparent); padding: 0; cursor: pointer; transition: background .15s ease, border-color .15s ease; }',
      '.wdbg-switch:disabled { opacity: .5; cursor: default; }',
      '.wdbg-switch-thumb { position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; border-radius: 50%; background: var(--dsw-alias-label-primary, #fff); box-shadow: 0 1px 3px rgba(0,0,0,.25); transition: transform .15s ease; }',
      '.wdbg-switch-on { background: var(--dsw-alias-brand-primary, #4d6bfe); border-color: transparent; }',
      '.wdbg-switch-on .wdbg-switch-thumb { transform: translateX(16px); background: var(--dsw-alias-label-primary-foreground, #fff); }',
      '.wdbg-switch:focus-visible, .wdbg-seg:focus-visible, .wdbg-thumb:focus-visible, .wdbg-linkbtn:focus-visible, .wdbg-range:focus-visible { outline: 2px solid var(--dsw-alias-brand-primary, #4d6bfe); outline-offset: 2px; }',
      '.wdbg-segment { display: inline-flex; flex: none; gap: 2px; padding: 3px; border-radius: 10px; background: color-mix(in srgb, var(--dsw-alias-label-primary, #fff) 7%, transparent); }',
      '.wdbg-seg { border: 0; border-radius: 8px; padding: 6px 12px; background: transparent; color: var(--dsw-alias-label-secondary, #9aa5b1); font: inherit; font-size: 12px; line-height: 1.4; cursor: pointer; white-space: nowrap; }',
      '.wdbg-seg-on { background: var(--dsw-alias-brand-primary, #4d6bfe); color: var(--dsw-alias-label-primary-foreground, #fff); }',
      '.wdbg-picker { margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--dsw-alias-border-l1, rgba(255,255,255,.1)); }',
      '.wdbg-picker-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }',
      '.wdbg-linkbtn { flex: none; border: 0; padding: 3px 5px; border-radius: 6px; background: transparent; color: var(--dsw-alias-brand-primary, #7fa0ff); font: inherit; font-size: 11.5px; cursor: pointer; }',
      '.wdbg-linkbtn:hover { background: color-mix(in srgb, var(--dsw-alias-brand-primary, #4d6bfe) 12%, transparent); }',
      '.wdbg-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(126px, 1fr)); gap: 10px; max-height: 330px; margin-top: 10px; padding: 2px 4px 4px 2px; overflow: auto; }',
      '.wdbg-thumb { position: relative; display: flex; flex-direction: column; padding: 0; overflow: hidden; border: 2px solid transparent; border-radius: 10px; background: color-mix(in srgb, var(--dsw-alias-label-primary, #fff) 6%, transparent); color: var(--dsw-alias-label-primary, #e8edf2); text-align: left; font: inherit; cursor: pointer; }',
      '.wdbg-thumb:hover { border-color: color-mix(in srgb, var(--dsw-alias-brand-primary, #4d6bfe) 46%, transparent); }',
      '.wdbg-thumb-on { border-color: var(--dsw-alias-brand-primary, #4d6bfe); box-shadow: 0 0 0 2px color-mix(in srgb, var(--dsw-alias-brand-primary, #4d6bfe) 24%, transparent); }',
      '.wdbg-thumb img { display: block; width: 100%; aspect-ratio: 16 / 10; object-fit: cover; background: rgba(0,0,0,.25); }',
      '.wdbg-thumb-meta { display: flex; flex-direction: column; gap: 2px; min-width: 0; padding: 6px 8px 7px; }',
      '.wdbg-thumb-title { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-size: 11.5px; line-height: 1.4; }',
      '.wdbg-thumb-sub { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; color: var(--dsw-alias-label-secondary, #9aa5b1); font-size: 11px; line-height: 1.4; }',
      '.wdbg-thumb-check { position: absolute; top: 6px; right: 6px; display: flex; align-items: center; justify-content: center; width: 20px; height: 20px; border-radius: 50%; background: var(--dsw-alias-brand-primary, #4d6bfe); color: var(--dsw-alias-label-primary-foreground, #fff); font-size: 12px; font-weight: 700; line-height: 1; box-shadow: 0 1px 4px rgba(0,0,0,.35); }',
      '.wdbg-effect-note { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-top: 12px; padding: 10px 12px; border-radius: 10px; background: color-mix(in srgb, var(--dsw-alias-label-primary, #fff) 5%, transparent); color: var(--dsw-alias-label-primary, #e8edf2); font-size: 12px; line-height: 1.5; }',
      '.wdbg-effect-note .wdbg-meta { margin-top: 0; }',
      '.wdbg-sliders { display: grid; gap: 10px; margin-top: 13px; }',
      '.wdbg-range-row { display: block; }',
      '.wdbg-range-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 4px; }',
      '.wdbg-range-label { color: var(--dsw-alias-label-secondary, #9aa5b1); font-size: 12px; }',
      '.wdbg-range-value { font-size: 12px; font-variant-numeric: tabular-nums; }',
      '.wdbg-range { display: block; width: 100%; margin: 0; accent-color: var(--dsw-alias-brand-primary, #4d6bfe); cursor: pointer; }',
      '.wdbg-error { color: var(--dsw-alias-state-error-primary, #e06c75); }',
      '.wdbg-foot { display: flex; align-items: center; justify-content: space-between; gap: 14px; flex-wrap: wrap; margin-top: 14px; padding: 0 2px; }',
      '.wdbg-save { flex: none; color: var(--dsw-alias-label-secondary, #9aa5b1); font-size: 11.5px; }',
      'html body[data-dsh-whaledock-bg="on"] :is(dialog, [role="dialog"], [role="alertdialog"], [data-shortcut-modal="settings"]) { background-color: #f9fafb !important; }',
      'html body[data-dsh-whaledock-bg="on"][data-ds-dark-theme] :is(dialog, [role="dialog"], [role="alertdialog"], [data-shortcut-modal="settings"]), html body[data-dsh-whaledock-bg="on"][data-dsh-whaledock-theme="wallpaper"] :is(dialog, [role="dialog"], [role="alertdialog"], [data-shortcut-modal="settings"]) { background-color: #151517 !important; }',
      '.wdbg-preview-row { display: flex; align-items: center; justify-content: space-between; gap: 14px; margin-top: 2px; }',
      '.wdbg-preview-row .wdbg-hint { margin-top: 0; }',
      '.wdbg-match-block { margin-top: 13px; padding-top: 12px; border-top: 1px solid var(--dsw-alias-border-l1, rgba(255,255,255,.1)); }',
      '.wdbg-dim-hud { display: none; position: fixed; z-index: 2147483647; box-sizing: border-box; }',
      '.wdbg-dim-hud[data-open="true"] { display: block; }',
      'html body [data-dsh-whaledock-preview-hide] { display: none !important; }',
      '.wdbg-dim-track { position: absolute; left: 0; right: 0; top: 50%; height: 6px; transform: translateY(-50%); border-radius: 999px; background: rgba(255,255,255,.28); box-shadow: 0 1px 6px rgba(0,0,0,.28); }',
      '.wdbg-dim-fill { height: 100%; width: 0%; border-radius: 999px; background: #fff; }',
      '.wdbg-dim-thumb { position: absolute; left: 0%; top: 50%; width: 18px; height: 18px; border-radius: 50%; background: #fff; transform: translate(-50%, -50%); box-shadow: 0 1px 6px rgba(0,0,0,.5); }',
      '.wdbg-dim-hud-label { position: absolute; left: 0; bottom: calc(100% + 10px); display: flex; align-items: baseline; gap: 10px; white-space: nowrap; padding: 6px 12px; border-radius: 10px; background: rgba(15,19,26,.88); color: #f4f7fa; border: 1px solid rgba(255,255,255,.16); box-shadow: 0 6px 20px rgba(0,0,0,.35); font-family: inherit; font-size: 12px; line-height: 1.4; pointer-events: none; }',
      '.wdbg-dim-hud-title { color: rgba(244,247,250,.72); }',
      '.wdbg-dim-hud-value { font-size: 16px; font-variant-numeric: tabular-nums; }',
      '.wdbg-dim-hud-hint { color: rgba(244,247,250,.72); font-size: 11px; }',
      '@media (max-width: 720px) { .wdbg-page { padding: 16px 14px 32px; } .wdbg-card-top, .wdbg-card-head { align-items: flex-start; flex-direction: column; } .wdbg-control { width: 100%; justify-content: space-between; } .wdbg-segment { width: 100%; } .wdbg-seg { flex: 1; } }',
    ].join('\n')

    function apply(ctx) {
      var store = createStore()
      activeStore = store
      ctx.effect(function () {
        var style = document.createElement('style')
        style.id = 'dsh-whaledock-bg-base'
        style.textContent = BASE_CSS
        document.head.appendChild(style)
        return function () { style.remove() }
      }, 'whaledock-background: settings page styles')

      ctx.effect(function () {
        store.start()
        var controller = createController(store)
        var drag = createDimDrag(store)
        activeDimDrag = drag
        return function () {
          if (activeDimDrag === drag) activeDimDrag = null
          drag.dispose()
          controller.dispose()
          store.dispose()
          if (activeStore === store) activeStore = null
        }
      }, 'whaledock-background: wallpaper layer and bridge poller')

      ctx.slots.inject('settings.section', function () {
        return ctx.slots.register({
          name: 'settings.section',
          id: 'whaledock-background',
          order: 46,
          label: function () { return '鲸坞背景' },
        }, function (props) {
          return h(SettingsPage, Object.assign({}, props, { store: activeStore }))
        })
      })
    }

    module.exports = { inject: ['slots'], apply: apply }
    return module.exports
  },
})


