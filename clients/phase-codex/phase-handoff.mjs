// Embedded in the Windows helper. The browser never chooses a path, Codex RPC or thread id.
import { spawn } from 'node:child_process'
import { createCipheriv, createDecipheriv, createHash, randomBytes } from 'node:crypto'
import { once } from 'node:events'
import { lstatSync, realpathSync, statSync } from 'node:fs'
import { request } from 'node:http'
import { basename, dirname, isAbsolute, relative, sep } from 'node:path'
import { createInterface } from 'node:readline'
import { Duplex } from 'node:stream'
import { setTimeout as wait } from 'node:timers/promises'
import { pathToFileURL } from 'node:url'

const nonce = () => randomBytes(16).toString('base64url')
const clip = text => text.length > 2200 ? '…' + text.slice(-2200) : text
const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/
const validKey = value => typeof value === 'string' && /^[\w-]{43}$/.test(value)
const output = message => process.stdout.write(JSON.stringify(message) + '\n')
const status = (state, message) => output({ type: 'status', state, message })

export function channel({ id, key: secret }) {
  if (!uuid.test(id) || !validKey(secret)) throw Error('设备凭证无效')
  const key = Buffer.from(secret, 'base64url')
  return {
    encode(snapshot) {
      const iv = randomBytes(12)
      const cipher = createCipheriv('aes-256-gcm', key, iv)
      cipher.setAAD(Buffer.from(id + '/snapshot'))
      const packet = Buffer.concat([iv, cipher.update(JSON.stringify(snapshot)), cipher.final(), cipher.getAuthTag()])
      if (packet.length > 73_000) throw Error('任务详情过长')
      return packet.toString('base64url')
    },
    decode(command) {
      if (typeof command !== 'string' || command.length > 12288 || !/^[\w-]+$/.test(command)) throw Error('指令无效')
      const buf = Buffer.from(command, 'base64url')
      const cipher = createDecipheriv('aes-256-gcm', key, buf.subarray(0, 12))
      cipher.setAAD(Buffer.from(id + '/command'))
      cipher.setAuthTag(buf.subarray(-16))
      return JSON.parse(Buffer.concat([cipher.update(buf.subarray(12, -16)), cipher.final()]).toString())
    },
  }
}

// Check both the displayed path and the nearest existing parent of a new file.
function inside(cwd, path) {
  if (typeof path !== 'string' || !isAbsolute(path)) return false
  function under(dir) {
    const part = relative(cwd, dir)
    return !isAbsolute(part) && part !== '..' && !part.startsWith('..' + sep)
  }
  if (!under(path)) return false
  try {
    while (!lstatSync(path, { throwIfNoEntry: false })) {
      const parent = dirname(path)
      if (parent === path) return false
      path = parent
    }
    return under(realpathSync.native(path))
  } catch { return false }
}

function review(cwd, kind, p, changes) {
  const pending = { id: nonce(), cwd, detail: '', reason: '请在电脑上核对这项请求', canAccept: false }
  const reason = p.reason ?? ''
  let detail
  if (kind === 'command') {
    if (p.kind !== 'command' || p.environmentId !== 'local' || !inside(cwd, p.cwd) ||
      !p.command?.trim() || p.networkApprovalContext || p.additionalPermissions ||
      (p.availableDecisions && !p.availableDecisions.includes('accept'))) return pending
    pending.cwd = p.cwd
    detail = p.command
  } else {
    if (p.grantRoot || !changes?.length) return pending
    const lines = []
    for (const file of changes) {
      const verb = { add: '添加', delete: '删除', update: '修改' }[file.kind.type]
      const moved = file.kind.move_path
      if (!verb || !inside(cwd, file.path) || (moved != null && !inside(cwd, moved)) || typeof file.diff !== 'string') return pending
      lines.push(verb + ' ' + file.path + (moved ? ' → ' + moved : ''), file.diff)
    }
    detail = lines.join('\n')
  }
  // Never authorize a shortened, misleading or partially shown request.
  if (Buffer.byteLength(JSON.stringify([pending.cwd, reason, detail])) > 40000 ||
    /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F\u202A-\u202E\u2066-\u2069]/u.test(detail + reason)) return pending
  return { ...pending, detail, reason, canAccept: true }
}

const finished = { completed: 'done', interrupted: 'stopped', failed: 'failed' }
const idle = state => ['waiting', 'done', 'stopped', 'failed'].includes(state)

export function task(cwd, rpc, reply, shared) {
  const view = { cwd, source: 'waiting', state: 'waiting', question: '', answer: '', turn: '', revision: nonce(),
    receipt: '', note: '', ok: false, receipts: [], approvals: 0 }
  const requests = new Map()
  const patches = new Map()
  let threadId, turnId, approval, partial, needsInput = false
  function invalidate() { view.revision = nonce() }
  function change(state) {
    if (state !== view.state) invalidate()
    view.state = state
  }
  function clear() {
    requests.clear()
    patches.clear()
    approval = partial = view.approval = undefined
    needsInput = false
    view.approvals = 0
  }
  function reset() {
    clear()
    turnId = undefined
    view.question = view.answer = view.turn = ''
    if (!threadId) view.source = 'waiting'
    change('waiting')
    invalidate()
  }
  function running() {
    const pending = [...requests.values()].filter(r => r.turnId === turnId)
    if (approval !== pending[0]) invalidate()
    approval = pending[0]
    view.approval = approval?.review
    view.approvals = pending.length
    change(approval?.kind ?? (needsInput ? 'attention' : 'running'))
  }
  function observe({ method, params: p, id }) {
    if (method === 'account/updated' && threadId) {
      threadId = undefined
      return reset()
    }
    if (!threadId || p?.threadId !== threadId) return
    if (method === 'thread/closed') {
      threadId = undefined
      return reset()
    }
    if (method === 'turn/started' || method === 'turn/completed') invalidate()
    if (method === 'thread/status/changed') {
      needsInput = !!p.status.activeFlags?.some(f => f === 'waitingOnApproval' || f === 'waitingOnUserInput')
      if (turnId && !idle(view.state)) running()
    }
    if (method === 'item/started' && p.item.type === 'agentMessage') {
      partial = { id: p.item.id, turnId: p.turnId, text: clip(p.item.text ?? '') }
    }
    if (method === 'item/agentMessage/delta') {
      if (partial?.id !== p.itemId || partial?.turnId !== p.turnId) partial = { id: p.itemId, turnId: p.turnId, text: '' }
      partial.text = clip(partial.text + p.delta)
    }
    if (method === 'item/started' && p.item.type === 'fileChange') {
      patches.set(p.item.id, { turnId: p.turnId, changes: p.item.changes })
    }
    if (method === 'item/completed') {
      if (partial?.id === p.item.id) partial = undefined
      patches.delete(p.item.id)
      for (const [key, r] of requests) if (r.itemId === p.item.id && r.turnId === p.turnId) requests.delete(key)
      if (approval && !requests.has(approval.id)) running()
    }
    if (method === 'serverRequest/resolved' && requests.delete(p.requestId) && turnId && approval) running()
    if (id != null && ['item/commandExecution/requestApproval', 'item/fileChange/requestApproval'].includes(method)) {
      const kind = method.includes('fileChange') ? 'file' : 'command'
      const patch = patches.get(p.itemId)
      const item = review(cwd, kind, p, patch?.turnId === p.turnId ? patch?.changes : undefined)
      requests.set(id, { id, turnId: p.turnId, itemId: p.itemId, kind, params: p, review: item })
      if (turnId === p.turnId && !idle(view.state)) running()
    }
  }
  function inScope(thread) {
    return thread?.cwd === cwd && !thread.parentThreadId && !thread.agentRole && !thread.ephemeral
  }
  async function discover() {
    // Only this daemon's active, top-level threads in the locally confirmed directory.
    const loaded = await rpc('thread/loaded/list', { limit: 100 })
    const list = loaded.data.length && !loaded.nextCursor
      ? await rpc('thread/list', { cwd, currentAccountOnly: true, includedThreadIds: loaded.data, limit: 100 })
      : { data: [] }
    const active = list.data.filter(t => loaded.data.includes(t.id) && inScope(t) && t.status.type === 'active')
    if (threadId && !loaded.nextCursor && (!active.length || active.some(t => t.id === threadId))) return
    if (threadId) {
      const previous = threadId
      threadId = undefined
      reset()
      if (loaded.data.includes(previous)) await rpc('thread/unsubscribe', { threadId: previous })
    }
    if (loaded.nextCursor || active.length > 1) {
      view.source = 'multiple'
      return change('attention')
    }
    if (!active.length) {
      view.source = 'waiting'
      return change('waiting')
    }
    threadId = active[0].id
    try {
      const session = await rpc('thread/resume', { threadId, excludeTurns: true })
      if (session.cwd !== cwd || !inScope(session.thread) || session.thread.id !== threadId) throw Error('任务已变化')
      view.source = 'existing'
      needsInput = session.thread.status.activeFlags?.length > 0
    } catch (error) {
      threadId = undefined
      reset()
      throw error
    }
  }
  async function refresh() {
    if (shared && (!threadId || (turnId && idle(view.state)))) await discover()
    if (!threadId) return
    const { thread } = await rpc('thread/read', { threadId })
    if (!inScope(thread) || thread.id !== threadId || thread.status.type === 'notLoaded') {
      threadId = undefined
      return reset()
    }
    const list = itemsView => rpc('thread/turns/list', { threadId, limit: 1, itemsView, sortDirection: 'desc' })
    if (turnId && idle(view.state)) {
      const { data } = await list('notLoaded')
      if (data[0]?.id === turnId && finished[data[0].status] === view.state) return
    }
    const { data } = await list('full')
    if (!threadId) return
    if (!data.length) return turnId ? reset() : undefined
    const turn = data[0]
    if (turn.id !== turnId) {
      view.turn = nonce()
      invalidate()
      turnId = turn.id
      for (const [key, r] of requests) if (r.turnId !== turnId) requests.delete(key)
    }
    if (turn.status === 'inProgress') running()
    else {
      change(finished[turn.status] ?? 'failed')
      clear()
    }
    view.question = clip(turn.items.filter(i => i.type === 'userMessage')
      .flatMap(i => i.content.filter(c => c.type === 'text').map(c => c.text)).join('\n'))
    const answers = turn.items.filter(i => i.type === 'agentMessage')
    if (partial?.turnId === turn.id && turn.status === 'inProgress' && !answers.some(i => i.id === partial.id)) {
      answers.push(partial)
    }
    view.answer = clip(answers.map(i => i.text).join('\n'))
  }
  async function apply(action, connection) {
    if (!action || typeof action.id !== 'string' || !/^[\w-]{16,50}$/.test(action.id)) return
    if (view.receipt === action.id || view.receipts.some(r => r.id === action.id)) return
    if (view.receipt) {
      view.receipts.unshift({ id: view.receipt, note: view.note, ok: view.ok })
      if (view.receipts.length > 7) view.receipts.pop()
    }
    view.receipt = action.id
    view.ok = false
    view.note = '状态已变化，未执行'
    if (connection?.aborted || action.revision !== view.revision || !Number.isSafeInteger(action.ts) || Math.abs(Date.now() - action.ts) > 20000) return
    invalidate() // Consume before I/O. A lost acknowledgement never triggers a replay.
    const text = typeof action.text === 'string' && action.text.length <= 800 ? action.text.trim() : ''
    const input = [{ type: 'text', text }]
    view.note = '操作未确认，请核对电脑'
    if (action.kind === 'start' && idle(view.state) && text) {
      if (!threadId) {
        const session = await rpc('thread/start', { cwd, approvalPolicy: 'on-request', approvalsReviewer: 'user', sandbox: 'read-only' })
        if (connection?.aborted || session.cwd !== cwd || !inScope(session.thread) || session.sandbox.type !== 'readOnly') return
        threadId = session.thread.id
        view.source = 'new'
      }
      await rpc('turn/start', { threadId, input })
      view.note = '已发送到电脑'
    } else if (action.kind === 'steer' && view.state === 'running' && !needsInput && text) {
      await rpc('turn/steer', { threadId, expectedTurnId: turnId, input })
      view.note = '已补充到当前任务'
    } else if (action.kind === 'stop' && threadId && turnId && !idle(view.state)) {
      await rpc('turn/interrupt', { threadId, turnId })
      view.note = '已请求停止'
    } else if (approval && approval.turnId === turnId && approval.kind === view.state &&
        action.approval === approval.review.id && (action.kind === 'decline' || (action.kind === 'accept' && approval.review.canAccept))) {
      if (action.kind === 'accept') {
        const patch = patches.get(approval.itemId)
        const now = review(cwd, approval.kind, approval.params, patch?.turnId === turnId ? patch.changes : undefined)
        if (!now.canAccept || now.detail !== approval.review.detail) {
          approval.review = now
          running()
          return
        }
      }
      reply({ id: approval.id, result: { decision: action.kind } })
      requests.delete(approval.id)
      running()
      view.note = action.kind === 'accept' ? '已发送本次同意' : '已发送拒绝请求'
    } else return
    view.ok = true
  }
  return { view, observe, refresh, apply, invalidate }
}

// Codex's proxy passes raw WebSocket bytes over stdin/stdout. The dispatcher's
// stream is the CLI pipe for the whole handshake. No local TCP port is opened.
function controlSocket({ stdin, stdout }) {
  const stream = Duplex.from({ readable: stdout, writable: stdin })
  stream.on('error', () => {}) // The child and WebSocket close handlers end the connection.
  return new WebSocket('ws://localhost/', { dispatcher: {
    dispatch({ headers }, handler) {
      const req = request({
        host: 'localhost', headers: { ...headers, Connection: 'Upgrade', Upgrade: 'websocket' },
        createConnection: () => stream,
      })
      req.once('upgrade', (res, socket, head) => {
        if (head.length) socket.unshift(head)
        handler.onUpgrade(res.statusCode, res.rawHeaders, socket)
      })
      let failed = false
      req.on('error', e => {
        if (!failed) handler.onError(e)
        failed = true
      })
      req.end()
    },
  } })
}

export async function local(codex, cwd, shared, signal) {
  const child = spawn(codex, ['app-server', shared ? 'proxy' : '--stdio'], {
    cwd, windowsHide: true, stdio: ['pipe', 'pipe', 'ignore'],
  })
  const ended = new AbortController()
  const pending = new Map()
  function close() {
    if (ended.signal.aborted) return
    ended.abort()
    signal.removeEventListener('abort', close)
    child.kill() // Only our proxy or private stdio child. Never terminate a shared daemon.
    for (const receive of pending.values()) receive({})
  }
  child.once('error', close).once('exit', close)
  child.stdin.on('error', close)
  signal.addEventListener('abort', close, { once: true })
  let ws
  function reply(packet) {
    if (ended.signal.aborted || signal.aborted || (ws && ws.readyState !== WebSocket.OPEN)) throw Error('本机已断开')
    const line = JSON.stringify(packet)
    if (ws) ws.send(line)
    else child.stdin.write(line + '\n')
  }
  function rpc(method, params) {
    const id = nonce()
    return new Promise((ok, fail) => {
      const timer = setTimeout(() => pending.get(id)?.({}), 12000)
      pending.set(id, packet => {
        pending.delete(id)
        clearTimeout(timer)
        if (packet.result == null) fail(Error('本机未接受操作'))
        else ok(packet.result)
      })
      reply({ method, params, id })
    })
  }
  const work = task(cwd, rpc, reply, shared)
  function receive(line) {
    try {
      const packet = JSON.parse(line)
      if (packet.method) work.observe(packet)
      else pending.get(packet.id)?.(packet)
    } catch { close() }
  }
  try {
    signal.throwIfAborted()
    if (shared) {
      ws = controlSocket(child)
      ws.onmessage = e => receive(e.data)
      ws.onclose = ws.onerror = close
      await once(ws, 'open', { signal: AbortSignal.any([ended.signal, AbortSignal.timeout(5000)]) })
    } else createInterface({ input: child.stdout }).on('line', receive)
    await rpc('initialize', {
      clientInfo: { name: 'phase_handoff', title: 'Phase', version: '1.0' },
      capabilities: { experimentalApi: true }, // Include additional permission scopes on approvals.
    })
    reply({ method: 'initialized' })
    return { ...work, closed: ended.signal, close, shared }
  } catch (error) {
    close()
    throw error
  }
}

export function checkDevice(device, site, cwd) {
  if (!device || device.site !== site || device.cwd !== cwd || !uuid.test(device.id) ||
      !validKey(device.token) || !validKey(device.key)) throw Error('请重新授权设备')
  return device
}

async function bind(site, cwd, read, signal) {
  const secret = randomBytes(32).toString('base64url')
  const hash = createHash('sha256').update(secret).digest('hex')
  output({ type: 'authorize', url: site + '/codex#authorize=' + hash })
  const url = site + '/api/codex/handoffs/claim/'
  const deadline = AbortSignal.any([signal, AbortSignal.timeout(120000)])
  let device
  while (!device) {
    await wait(2000, null, { signal: deadline })
    const response = await fetch(url, {
      method: 'POST', redirect: 'error', body: '{}',
      signal: AbortSignal.any([deadline, AbortSignal.timeout(6000)]),
      headers: { Authorization: 'Bearer ' + secret, 'Content-Type': 'application/json' },
    })
    if (response.status === 202) { await response.body?.cancel(); continue }
    if (response.status !== 200) throw Error('设备授权失败')
    const { id, token, key, member, label } = await response.json()
    device = checkDevice({ site, cwd, id, token, key, member, label }, site, cwd)
  }
  try {
    output({ type: 'confirm', cwd, member: device.member, label: device.label })
    if ((await read()).confirm !== true) throw Error('用户取消')
    output({ type: 'bound', device })
    if ((await read()).saved !== true) throw Error('设备信息未保存')
    return device
  } catch (error) {
    await fetch(url, {
      method: 'DELETE', redirect: 'error', signal: AbortSignal.timeout(2500),
      headers: { Authorization: 'Bearer ' + device.token },
    }).catch(() => {})
    throw error
  }
}

async function run(device, codex, signal) {
  const { site, cwd, id, token } = device
  const link = channel(device)
  let work, retry = 1000, retryProxy = 0, localErrors = 0
  while (!signal.aborted) {
    status('connecting')
    const ws = new WebSocket('wss://' + site.slice(8) + '/ws/codex/' + id + '/')
    const gone = new AbortController()
    const active = AbortSignal.any([gone.signal, signal])
    const commands = []
    let revoked = false
    const close = () => ws.close()
    signal.addEventListener('abort', close, { once: true })
    ws.onopen = () => {
      if (!active.aborted && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ token }))
    }
    ws.onclose = e => {
      revoked = e.code === 4403
      gone.abort()
    }
    ws.onerror = close
    try {
      const [event] = await once(ws, 'message', { signal: AbortSignal.any([active, AbortSignal.timeout(10000)]) })
      if (event.data.length > 128 || JSON.parse(event.data).ready !== true) throw Error('未授权')
      ws.onmessage = e => {
        try {
          if (e.data.length > 13312 || commands.length >= 8) return close()
          commands.push(link.decode(JSON.parse(e.data).command))
        } catch { close() }
      }
      work?.invalidate()
      let last = ''
      while (!active.aborted && ws.readyState === WebSocket.OPEN) {
        try {
          if (realpathSync.native(cwd) !== cwd) throw Error('目录已变化')
          if (!work || work.closed.aborted) {
            work = await local(codex, cwd, true, signal).catch(() => local(codex, cwd, false, signal))
            retryProxy = Date.now() + 30000
          } else if (!work.shared && work.view.state === 'waiting' && Date.now() >= retryProxy) {
            // The user may have launched the shared daemon since opening the helper.
            retryProxy = Date.now() + 30000
            const next = await local(codex, cwd, true, signal).catch(() => null)
            if (next) { work.close(); work = next }
          }
          await work.refresh()
          localErrors = 0
        } catch {
          localErrors++
          break
        }
        if (active.aborted || ws.readyState !== WebSocket.OPEN) break
        if (commands.length) await work.apply(commands.shift(), active).catch(() => {})
        if (!last) { status('online'); retry = 1000 }
        const current = JSON.stringify(work.view)
        if (last !== current && !active.aborted && ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ snapshot: link.encode(work.view) }))
          last = current
        }
        if (!commands.length) await wait(900, null, { signal: active })
      }
    } catch {
      // Disconnects only trigger a fresh snapshot. Never queue an action for the next connection.
    } finally {
      signal.removeEventListener('abort', close)
      close()
    }
    if (revoked) { work?.close(); return status('revoked') }
    if (localErrors >= 3) { work?.close(); throw Error('请检查本机 Codex 和工作目录') }
    if (!signal.aborted) status('offline')
    await wait(retry, null, { signal })
    retry = Math.min(30000, retry * 2)
  }
}

async function main() {
  const input = createInterface({ input: process.stdin })
  const stop = new AbortController()
  input.once('close', () => stop.abort())
  const lines = input[Symbol.asyncIterator]()
  const read = async () => JSON.parse((await lines.next()).value)
  try {
    const { site, codex, cwd: folder, device: saved } = await read()
    if (new URL(site).origin !== site || !site.startsWith('https://') || !isAbsolute(codex) ||
        !isAbsolute(folder) || basename(codex).toLowerCase() !== 'codex.exe') throw Error('配置有误')
    const cwd = realpathSync.native(folder)
    if (!statSync(cwd).isDirectory() || Buffer.byteLength(cwd) > 2048) throw Error('目录无效')
    const device = saved ? checkDevice(saved, site, cwd) : await bind(site, cwd, read, stop.signal)
    await run(device, codex, stop.signal)
  } catch {
    if (!stop.signal.aborted) status('error', '无法连接，请核对站点、工作目录和 ChatGPT 版本后重试')
  } finally {
    stop.abort()
    input.close()
    process.stdin.unref?.()
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  await main()
}
