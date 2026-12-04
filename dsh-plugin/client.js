/**
 * BiVox composer bridge — browser half (D-031).
 *
 * A mic button in the conversation input activity slot (the same seam the
 * experimental voice-input uses). Click: opens the SSE relay, asks core for
 * a CLAIMED dictation session, streams partials into a live preview, and on
 * the final inserts it into the draft through the composer's own
 * inputActions API — exact cursor placement, no AT-SPI, no clipboard.
 * Click again while live: stop (flush) — the final inserts when it arrives.
 */
window.__ModuleLoader__.load({
  id: '@bivox/dsh-composer',
  factory(require) {
    const React = require('react')
    const h = React.createElement

    const PREFIX = '/bivox'

    function BiVoxButton({ inputActions, onActiveChange, locked }) {
      // idle | connecting | live | error
      const [phase, setPhase] = React.useState('idle')
      const [preview, setPreview] = React.useState('')
      const [note, setNote] = React.useState('')
      const esRef = React.useRef(null)
      const liveRef = React.useRef(false)
      liveRef.current = phase === 'connecting' || phase === 'live'

      const teardown = React.useCallback((sendStop) => {
        if (esRef.current) {
          try { esRef.current.close() } catch {}
          esRef.current = null
        }
        if (sendStop && liveRef.current) {
          fetch(PREFIX + '/session', {
            method: 'POST',
            headers: { 'content-type': 'application/json' },
            body: JSON.stringify({ op: 'stop' }),
          }).catch(() => {})
        }
        setPreview('')
        setPhase('idle')
        if (onActiveChange) onActiveChange(false)
      }, [onActiveChange])

      React.useEffect(() => () => teardown(false), [teardown])

      const fail = React.useCallback((message) => {
        if (esRef.current) {
          try { esRef.current.close() } catch {}
          esRef.current = null
        }
        setNote(message)
        setPhase('error')
        if (onActiveChange) onActiveChange(false)
        // v0.2.26: the error STAYS (until the next click) — field reports
        // showed a 2.6 s flash is impossible to read while dictating
      }, [onActiveChange])

      const begin = React.useCallback(async () => {
        setNote('')
        setPhase('connecting')
        if (onActiveChange) onActiveChange(true)
        // v0.2.26 pre-flight: /ping distinguishes the three failure worlds
        // that all looked like "nothing happens" on the nuc box:
        //   - fetch itself fails        -> DSH server unreachable (wrong page?)
        //   - reply is not JSON (HTML)  -> SPA fallback: the plugin's HOST
        //     half is not loaded (old bundle, not installed, or not enabled)
        //   - JSON ok:false             -> loaded, but a BiVox socket is
        //     unreachable: names the path + uid + XDG_RUNTIME_DIR — the
        //     classic case is DSH running as another user than bivox-core
        let ping
        try {
          const r = await fetch(PREFIX + '/ping', { cache: 'no-store' })
          ping = await r.json().catch(() => null)
          if (!ping) {
            return fail('plugin host not loaded in DSH — reinstall/update the bundle')
          }
          if (!ping.ok) {
            const which = !ping.bus.reachable ? 'bus (' + ping.bus.path + ': ' + ping.bus.err + ')'
              : !ping.core.reachable ? 'core (' + ping.core.path + ': ' + ping.core.err + ')' : '?'
            return fail('bridge cannot reach bivox: ' + which
              + (ping.host_user != null ? ' [host uid ' + ping.host_user
                 + ', XDG_RUNTIME_DIR ' + (ping.xdg_runtime || 'unset') + ']' : ''))
          }
        } catch {
          return fail('no /bivox route on this DSH server — plugin not installed/enabled')
        }
        // stream FIRST so no early partial is lost, then claim-start
        let es
        try {
          es = new EventSource(PREFIX + '/stream')
        } catch {
          return fail('cannot open the BiVox stream')
        }
        esRef.current = es
        let sawFinal = false
        es.onmessage = (e) => {
          let m
          try { m = JSON.parse(e.data) } catch { return }
          if (m.t === 'asr.partial') {
            setPhase('live')
            setPreview(m.text || '')
          } else if (m.t === 'asr.final') {
            sawFinal = true
            const text = m.text || ''
            if (text && inputActions && inputActions.insertText) {
              const span = inputActions.captureInsertion
                ? inputActions.captureInsertion()
                : undefined
              if (!inputActions.insertText(text, span)) {
                setNote('draft changed — dictating again inserts at cursor')
                setPhase('error')
                setTimeout(() => { setPhase('idle'); setNote('') }, 2600)
              }
            }
            try { es.close() } catch {}
            esRef.current = null
            setPreview('')
            setPhase('idle')
            if (onActiveChange) onActiveChange(false)
          }
        }
        es.onerror = () => {
          // the host closes a dead bus stream with 503 BEFORE the browser
          // ever started a session; reconnect storms end as this failure
          if (!sawFinal && liveRef.current) fail('bivox bus unreachable — is bivox-core running?')
        }
        es.onopen = () => {
          fetch(PREFIX + '/session', {
            method: 'POST',
            headers: { 'content-type': 'application/json' },
            body: JSON.stringify({ op: 'start', mode: 'auto' }),
          })
            .then((r) => r.json().catch(() => ({ ok: false })))
            .then((v) => { if (!v.ok) fail('core refused the session') })
            .catch(() => fail('bridge POST failed'))
        }
      }, [inputActions, onActiveChange, fail])

      const onClick = () => {
        if (!liveRef.current) begin()
        else teardown(true)
      }

      const recording = phase === 'connecting' || phase === 'live'
      const label = phase === 'connecting' ? 'BiVox…'
        : phase === 'live' ? 'BiVox ● stop'
        : phase === 'error' ? '⚠ BiVox'
        : '🎤 BiVox'

      return h('span', { style: { display: 'inline-flex', alignItems: 'center', gap: 6 } },
        h('button', {
          type: 'button',
          title: recording
            ? 'Stop dictation (flush + insert into draft)'
            : 'Dictate with BiVox into this composer',
          disabled: !!locked && !recording,
          onClick,
          style: {
            display: 'inline-flex', alignItems: 'center', gap: 5,
            padding: '3px 10px', borderRadius: 8, cursor: 'pointer',
            fontSize: 12, lineHeight: '18px',
            border: '1px solid ' + (phase === 'error'
              ? '#c34' : recording ? '#f4c63e' : 'var(--dsw-alias-border, #444)'),
            background: recording ? 'rgba(244,198,62,.12)' : 'transparent',
            color: 'var(--dsw-alias-text, inherit)',
          },
        },
          recording ? h('span', {
            'aria-hidden': true,
            style: { color: phase === 'live' ? '#e5484d' : '#f4c63e' },
          }, phase === 'live' ? '●' : '○') : null,
          label,
        ),
        phase === 'error' && note
          ? h('span', {
              role: 'alert',
              style: { fontSize: 12, color: '#e5484d', maxWidth: 420,
                overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' },
              title: note,
            }, note)
          : null,
        phase === 'live' && preview
          ? h('span', {
              role: 'status',
              style: {
                fontSize: 12, opacity: 0.75, maxWidth: 280,
                overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
              },
            }, '“' + preview.slice(-60) + '”')
          : null,
      )
    }

    return {
      inject: ['slots'],
      apply(ctx) {
        ctx.slots.inject('conversation.input.activity', () => ctx.slots.register({
          name: 'conversation.input.activity',
          id: 'bivox-composer',
          order: 20,
        }, BiVoxButton))
      },
    }
  },
})
