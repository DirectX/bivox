#!/usr/bin/env node
/* v0.2.21 regression: DSH plugin host half (@bivox/dsh-composer).
 *
 * Real unix sockets (fake bus fan-out + fake core ctl server), a real HTTP
 * server fed by the plugin's registered routes. Asserts:
 *   1. GET  /bivox/stream relays bus NDJSON as SSE data: lines
 *   2. POST /bivox/session start -> core receives {op:start, claim:true}
 *   3. bad op -> 400; non-GET stream -> 405
 *   4. bus dead -> 503 JSON (never a fake-open stream)
 *   5. client disconnect mid-session (partials seen, no final) -> plugin
 *      POSTs cancel to core (claim released, no orphan session)
 */
import { createServer } from 'node:http'
import { createConnection, createServer as netServer } from 'node:net'
import { rmSync, mkdirSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import assert from 'node:assert/strict'

const RT = join(tmpdir(), `bivox-dsh-${process.pid}`)
rmSync(RT, { recursive: true, force: true })
mkdirSync(RT, { recursive: true })
const BUS = join(RT, 'bus.sock')
const CORE = join(RT, 'core.sock')

const mod = await import(new URL('../dsh-plugin/index.js', import.meta.url).href)
assert.deepEqual(mod.inject, ['webServer'], 'inject declares webServer')

// ---- fake core: records every ctl line, replies {ok:true} ----
const coreReqs = []
const coreSrv = netServer((conn) => {
  let buf = ''
  conn.on('data', (d) => {
    buf += d
    let nl
    while ((nl = buf.indexOf('\n')) >= 0) {
      const line = buf.slice(0, nl); buf = buf.slice(nl + 1)
      coreReqs.push(JSON.parse(line))
      conn.write(JSON.stringify({ ok: true, state: {} }) + '\n')
    }
  })
})
coreSrv.listen(CORE)

// ---- fake bus: fan-out NDJSON server ----
let busClients = []
let busSrv = netServer((conn) => {
  busClients.push(conn)
  conn.on('close', () => { busClients = busClients.filter(c => c !== conn) })
})
busSrv.listen(BUS)
const fanout = (obj) => busClients.forEach(c => c.write(JSON.stringify(obj) + '\n'))
const sleep = (ms) => new Promise(r => setTimeout(r, ms))

// ---- mount the plugin against a fake ctx + real HTTP ----
const routes = new Map()
const effects = []
const ctx = {
  webServer: {
    register(r) { routes.set(r.path, r.handler); return () => routes.delete(r.path) },
  },
  effect(fn, name) { effects.push(fn); fn() }, // cordis runs effects on setup
}
mod.apply(ctx, { route_prefix: '/bivox', bus_sock: BUS, core_sock: CORE })
assert.equal(routes.size, 3, 'three routes registered (stream, session, ping)')

const http = createServer((req, res) => {
  const path = new URL(req.url, 'http://x').pathname
  const h = routes.get(path)
  if (!h) { res.writeHead(404); return res.end() }
  h(req, res)
})
await new Promise(r => http.listen(0, '127.0.0.1', r))
const base = `http://127.0.0.1:${http.address().port}`

let fails = 0, total = 0
const check = (cond, label) => {
  total++
  console.log(`${cond ? 'PASS' : 'FAIL'}: ${label}`)
  if (!cond) fails++
}

// 0) ping: healthy sockets
{
  const r = await fetch(`${base}/bivox/ping`)
  const v = await r.json()
  check(r.status === 200 && v.ok && v.bus.reachable && v.core.reachable
    && typeof v.plugin === 'string',
    `ping healthy (plugin ${v.plugin}, uid ${v.host_user})`)
}
// 0b) ping: dead bus reports it
{
  const routes3 = new Map()
  const ctx3 = { webServer: { register(r) { routes3.set(r.path, r.handler); return () => {} } }, effect(fn) { fn() } }
  mod.apply(ctx3, { route_prefix: '/b3', bus_sock: join(RT, 'nope.sock'), core_sock: CORE })
  const http3 = createServer((req, res) => {
    const h = routes3.get('/b3/ping')
    if (h) return h(req, res)
    res.writeHead(404); res.end()
  })
  await new Promise(r => http3.listen(0, '127.0.0.1', r))
  const r3 = await fetch(`http://127.0.0.1:${http3.address().port}/b3/ping`)
  const v3 = await r3.json()
  check(r3.status === 200 && !v3.ok && v3.bus.reachable === false
    && v3.core.reachable === true, 'ping names the dead socket (bus)')
  http3.close()
}
// 1) session start posts claim=true
{
  const r = await fetch(`${base}/bivox/session`, {
    method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ op: 'start', mode: 'auto' }),
  })
  const v = await r.json()
  check(r.status === 200 && v.ok, 'POST start -> 200 ok')
  const last = coreReqs.at(-1)
  check(last && last.op === 'start' && last.claim === true && last.mode === 'auto',
    `core got claim=true (got ${JSON.stringify(last)})`)
}
// 2) bad op -> 400; wrong method -> 405
{
  const r = await fetch(`${base}/bivox/session`, {
    method: 'POST', body: 'nope',
  })
  check(r.status === 400, 'POST garbage -> 400')
  const r2 = await fetch(`${base}/bivox/stream`, { method: 'POST', body: '{}' })
  check(r2.status === 405, 'POST stream -> 405')
}
// 3) SSE relay
{
  const ac = new AbortController()
  const res = await fetch(`${base}/bivox/stream`, { signal: ac.signal })
  check(res.status === 200 && (res.headers.get('content-type') || '').includes('text/event-stream'),
    'GET stream -> 200 event-stream')
  await sleep(150) // bus connection accepted
  fanout({ t: 'asr.partial', sid: 's1', text: 'привет' })
  fanout({ t: 'asr.final', sid: 's1', text: 'привет мир', reason: 'endpoint' })
  const reader = res.body.getReader()
  const dec = new TextDecoder()
  let acc = ''
  const t0 = Date.now()
  while (!acc.includes('asr.final') && Date.now() - t0 < 3000) {
    const { value, done } = await reader.read()
    if (done) break
    acc += dec.decode(value, { stream: true })
  }
  check(acc.includes('data: {"t":"asr.partial"') && acc.includes('привет'),
    'SSE relays partial (utf8 intact)')
  check(acc.includes('asr.final') && acc.includes('привет мир'), 'SSE relays final')
  ac.abort()
  await sleep(300)
}
// 4) client disconnect AFTER final -> no cancel (session already closed)
{
  const nCancel = coreReqs.filter(q => q.op === 'cancel').length
  await sleep(600)
  check(coreReqs.filter(q => q.op === 'cancel').length === nCancel,
    'no spurious cancel after a witnessed final')
}
// 5) disconnect MID-session (partials seen, no final) -> cancel sent
{
  const ac = new AbortController()
  const res = await fetch(`${base}/bivox/stream`, { signal: ac.signal })
  await sleep(150)
  fanout({ t: 'asr.partial', sid: 's2', text: 'диктую' })
  await sleep(150)
  ac.abort()
  await sleep(600)
  const cancel = coreReqs.find(q => q.op === 'cancel' && coreReqs.indexOf(q) > 0)
  check(!!cancel, 'browser vanished mid-session -> plugin cancelled the claim')
}
// 6) dead bus -> 503 before any SSE headers
{
  const dead = join(RT, 'dead.sock')
  const mod2 = { ...mod }
  const routes2 = new Map()
  const ctx2 = { webServer: { register(r) { routes2.set(r.path, r.handler); return () => {} } }, effect(fn) { fn() } }
  mod2.apply(ctx2, { route_prefix: '/b2', bus_sock: dead, core_sock: CORE })
  const http2 = createServer((req, res) => {
    const h = routes2.get('/b2/stream')
    if (h) return h(req, res)
    res.writeHead(404); res.end()
  })
  await new Promise(r => http2.listen(0, '127.0.0.1', r))
  const r2 = await fetch(`http://127.0.0.1:${http2.address().port}/b2/stream`)
  check(r2.status === 503, `dead bus -> 503 (got ${r2.status})`)
  const v2 = await r2.json()
  check(v2.ok === false && v2.err === 'bus-unreachable', '503 carries the reason')
  http2.close()
}

// ---- cleanup ----
coreReqs.length = 0
http.close(); busSrv.close(); coreSrv.close()
busClients.forEach(c => c.destroy())
rmSync(RT, { recursive: true, force: true })
console.log(`\n=== dsh plugin host test: ${total - fails}/${total} PASS ===`)
process.exit(fails ? 1 : 0)
