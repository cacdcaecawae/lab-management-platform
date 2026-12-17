// Phase · foreground connection for a single, locally started Codex task. Node 24+, no npm install.
import { execFileSync, spawn } from 'node:child_process'
import { createCipheriv, createDecipheriv, createHash, randomBytes } from 'node:crypto'
import { realpathSync } from 'node:fs'
import { createInterface } from 'node:readline/promises'
import { Writable } from 'node:stream'
import { setTimeout as wait } from 'node:timers/promises'
import { pathToFileURL } from 'node:url'

const nonce = () => randomBytes(16).toString('base64url')
const clean = text => String(text).replace(/[\p{C}]/gu, '').slice(0, 100)
const clip = text => text.length > 2200 ? '…' + text.slice(-2200) : text

export function pairing(text) {
  const url = new URL(text.trim())
  const path = /^\/api\/codex\/handoffs\/([\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12})\/agent\/$/.exec(url.pathname)
  const parts = /^#([\w-]{43})\.([\w-]{43})$/.exec(url.hash)
  if (!path || !parts || url.username || url.password || url.search ||
    (url.protocol !== 'https:' && !(url.protocol === 'http:' && url.hostname === '127.0.0.1'))) {
    throw Error('配对码无效')
  }
  url.hash = ''
  const id = path[1]
  const key = Buffer.from(parts[2], 'base64url')
  return {
    url, ticket: parts[1],
    encode(snapshot) {
      const iv = randomBytes(12)
      const cipher = createCipheriv('aes-256-gcm', key, iv)
      cipher.setAAD(Buffer.from(id + '/snapshot'))
      return Buffer.concat([iv, cipher.update(JSON.stringify(snapshot)), cipher.final(), cipher.getAuthTag()]).toString('base64url')
    },
    decode(command) {
      const buf = Buffer.from(command, 'base64url')
      const cipher = createDecipheriv('aes-256-gcm', key, buf.subarray(0, 12))
      cipher.setAAD(Buffer.from(id + '/command'))
      cipher.setAuthTag(buf.subarray(-16))
      return JSON.parse(Buffer.concat([cipher.update(buf.subarray(12, -16)), cipher.final()]).toString())
    },
  }
}

// Bind to the first local, top-level Phase thread. Never accept an RPC method, directory or target from the relay.
export function task(cwd, rpc, reply) {
  let threadId, turnId, approval, partial, subscribed = false, needsInput = false
  const approvals = new Map()
  const children = new Set()
  const view = { state: 'waiting', question: '', answer: '', turn: '', revision: nonce(),
    receipt: '', note: '', receipts: [], approvals: 0 }
  function change(state) {
    Object.assign(view, { state, revision: nonce() })
  }
  function clearRequests() {
    for (const [id, item] of approvals) if (item.turnId === turnId) approvals.delete(id)
    approval = undefined
    view.approvals = 0
    needsInput = false
  }
  function running(id) {
    const requests = [...approvals.values()].filter(request => request.turnId === id)
    const first = requests[0]
    const state = first?.kind ?? (needsInput ? 'attention' : 'running')
    if (id !== turnId || state !== view.state || first !== approval) change(state)
    turnId = id
    approval = first
    view.approvals = requests.length
  }
  function observe(message) {
    const { method, params: p, id } = message
    if (method === 'thread/started') {
      const t = p.thread
      if (t.parentThreadId || t.agentRole || t.ephemeral) {
        children.add(t.id)
        return
      }
      if (threadId && threadId !== t.id) return change('detached')
      if (t.modelProvider !== 'phase' || t.cwd !== cwd || t.forkedFromId) return change('detached')
      threadId = t.id
    }
    if (view.state === 'detached' || !threadId || p?.threadId !== threadId) return
    if (method === 'thread/closed') return change('detached')
    if (method === 'thread/status/changed') {
      needsInput = !!p.status.activeFlags?.some(f => f === 'waitingOnApproval' || f === 'waitingOnUserInput')
    }
    if (method === 'item/started' && p.item.type === 'agentMessage') {
      partial = { id: p.item.id, turnId: p.turnId, text: clip(p.item.text ?? '') }
    }
    if (method === 'item/agentMessage/delta') {
      if (partial?.id !== p.itemId || partial?.turnId !== p.turnId) partial = { id: p.itemId, turnId: p.turnId, text: '' }
      partial.text = clip(partial.text + p.delta)
    }
    if (method === 'item/completed' && partial?.id === p.item.id) partial = undefined
    if (method === 'serverRequest/resolved' && approvals.delete(p.requestId)) {
      if (turnId && approval) running(turnId)
    }
    if (id != null && ['item/commandExecution/requestApproval', 'item/fileChange/requestApproval'].includes(method)) {
      approvals.set(id, { id, turnId: p.turnId, kind: method.includes('fileChange') ? 'file' : 'command' })
      if (turnId === p.turnId && ['running', 'file', 'command', 'attention'].includes(view.state)) running(turnId)
    }
  }
  async function refresh() {
    if (!threadId || view.state === 'detached') return
    if (!subscribed) {
      // A new TUI thread has no rollout before the first message.
      const { thread } = await rpc('thread/read', { threadId })
      if (thread.modelProvider !== 'phase' || thread.cwd !== cwd) return change('detached')
      if (!thread.path || (!thread.preview && thread.status.type !== 'active')) return
      const session = await rpc('thread/resume', { threadId, excludeTurns: true })
      if (session.modelProvider !== 'phase' || session.cwd !== cwd) return change('detached')
      subscribed = true
    }
    // The CLI can load a saved thread via /resume without a thread/started notification.
    const loaded = await rpc('thread/loaded/list', {})
    if (loaded.nextCursor || !loaded.data.includes(threadId) ||
        loaded.data.some(id => id !== threadId && !children.has(id))) return change('detached')
    const list = itemsView => rpc('thread/turns/list', { threadId, limit: 1, itemsView, sortDirection: 'desc' })
    const finished = { completed: 'done', interrupted: 'stopped', failed: 'failed' }
    if (Object.values(finished).includes(view.state)) {
      const { data } = await list('notLoaded')
      if (data[0]?.id === turnId && finished[data[0].status] === view.state) return
    }
    const { data } = await list('full')
    if (view.state === 'detached') return
    if (!data.length) {
      if (!turnId) return
      // A revert can remove every turn without closing the shared thread.
      clearRequests()
      turnId = partial = undefined
      Object.assign(view, { turn: '', question: '', answer: '' })
      return change('waiting')
    }
    const turn = data[0]
    if (turn.id !== turnId) view.turn = nonce()
    if (turn.status === 'inProgress') running(turn.id)
    else {
      const status = finished[turn.status] ?? 'failed'
      if (turn.id !== turnId || view.state !== status) change(status)
      turnId = turn.id
      clearRequests()
    }
    view.question = clip(turn.items.filter(i => i.type === 'userMessage')
      .flatMap(i => i.content.filter(c => c.type === 'text').map(c => c.text)).join('\n'))
    const answers = turn.items.filter(i => i.type === 'agentMessage')
    if (partial?.turnId === turn.id && turn.status === 'inProgress' && !answers.some(i => i.id === partial.id)) {
      answers.push(partial)
    }
    view.answer = clip(answers.map(i => i.text).join('\n'))
  }
  async function apply(action) {
    if (!action || typeof action.id !== 'string' || !/^[\w-]{16,50}$/.test(action.id)) return
    if (view.receipt === action.id || view.receipts.some(r => r.id === action.id)) return
    if (view.receipt) {
      view.receipts.unshift({ id: view.receipt, note: view.note })
      if (view.receipts.length > 7) view.receipts.pop()
    }
    view.receipt = action.id
    view.note = '状态已变化，未执行'
    if (action.revision !== view.revision || !turnId || !['running', 'file', 'command', 'attention'].includes(view.state)) return
    // Consume the revision before I/O. An old packet must never apply to a later turn or approval.
    view.revision = nonce()
    view.note = '操作未确认，请核对电脑'
    if (action.kind === 'steer' && view.state === 'running' && !needsInput &&
        typeof action.text === 'string' && action.text.trim() && action.text.length <= 800) {
      await rpc('turn/steer', { threadId, expectedTurnId: turnId, input: [{ type: 'text', text: action.text.trim() }] })
      view.note = '已补充到当前任务'
    } else if (action.kind === 'stop') {
      await rpc('turn/interrupt', { threadId, turnId })
      view.note = '已请求停止'
    } else if (action.kind === 'decline' && approval?.turnId === turnId && approval.kind === view.state) {
      reply({ id: approval.id, result: { decision: 'decline' } })
      approvals.delete(approval.id)
      running(turnId)
      view.note = '已发送拒绝请求'
    }
  }
  return { view, observe, refresh, apply }
}

async function connect(server, secret) {
  const url = await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(Error('App Server 启动超时')), 12000)
    const finish = error => { clearTimeout(timer); reject(error) }
    server.once('error', finish)
    server.once('exit', () => finish(Error('无法启动 App Server')))
    let log = ''
    function read(bytes) {
      log = (log + bytes).slice(-4096)
      const found = log.match(/ws:\/\/127\.0\.0\.1:[1-9]\d*(?=\s|\/|\x1b)/)
      if (found) { clearTimeout(timer); resolve(found[0]) }
    }
    server.stdout.on('data', read)
    server.stderr.on('data', read)
  })
  const ws = new WebSocket(url, { headers: { Authorization: 'Bearer ' + secret } })
  const pending = new Map()
  const reply = packet => ws.send(JSON.stringify(packet))
  function rpc(method, params) {
    const id = nonce()
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => { pending.delete(id); reject(Error('本机响应超时')) }, 7000)
      pending.set(id, packet => {
        pending.delete(id)
        clearTimeout(timer)
        if (packet.error) reject(Error('本机未接受操作'))
        else resolve(packet.result)
      })
      reply({ method, params, id })
    })
  }
  const work = task(realpathSync(process.cwd()), rpc, reply)
  ws.onmessage = e => {
    const packet = JSON.parse(e.data)
    if (packet.method) work.observe(packet)
    else pending.get(packet.id)?.(packet)
  }
  await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject })
  await rpc('initialize', {
    clientInfo: { name: 'phase_handoff', title: 'Phase', version: '1.0' },
    capabilities: { experimentalApi: true }, // Codex 0.134 gates excludeTurns and thread/turns/list.
  })
  reply({ method: 'initialized' })
  const { config } = await rpc('config/read', { cwd: process.cwd() })
  return { ws, work, url, config }
}

async function exchange(url, token, data) {
  const r = await fetch(url, {
    method: 'POST', redirect: 'error', signal: AbortSignal.timeout(6000),
    headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
  if (!r.ok) throw Error('未能连接本人设备')
  return r.status === 204 ? {} : r.json()
}

async function sync(link, token, { ws, work }) {
  let last = '', failures = 0
  while (ws.readyState === WebSocket.OPEN && work.view.state !== 'detached') {
    try {
      await work.refresh()
      if (work.view.state === 'detached') break
      const next = JSON.stringify(work.view)
      const update = next === last ? {} : { snapshot: link.encode(work.view) }
      const result = await exchange(link.url, token, update)
      last = next
      if (result.command) {
        const command = link.decode(result.command)
        await work.refresh()
        await work.apply(command)
      }
      failures = 0
    } catch {
      if (++failures >= 4) break
    }
    await wait(1500)
  }
}

function binary() {
  if (process.platform !== 'win32') return 'codex'
  const shell = process.env.SystemRoot + '\\System32\\WindowsPowerShell\\v1.0\\powershell.exe'
  const dir = execFileSync(shell, ['-NoProfile', '-NonInteractive', '-Command',
    '(Get-AppxPackage -Name OpenAI.Codex | Select-Object -First 1).InstallLocation'],
  { encoding: 'utf8', windowsHide: true }).trim()
  if (!dir) throw Error('未找到 Windows 版 Codex')
  return dir + '\\app\\resources\\codex.exe'
}

async function ask(label, hidden = false) {
  process.stdout.write(label)
  const rl = createInterface({
    input: process.stdin, terminal: true,
    output: hidden ? new Writable({ write(_chunk, _encoding, done) { done() } }) : process.stdout,
  })
  try {
    return (await rl.question('')).trim()
  } finally {
    rl.close()
    if (hidden) console.log()
  }
}

async function main() {
  if (parseInt(process.versions.node) < 24 || !process.stdin.isTTY || !process.stdout.isTTY) {
    console.error('请使用 Node.js 24 或以上版本，在电脑终端中手动运行。')
    return
  }
  const exe = binary()
  console.log('Phase · 手机接续\n只在本人信任的工作目录使用，仅粘贴自己在 Phase 刚生成的配对码。')
  const link = pairing(await ask('粘贴配对码并按回车（不显示） ', true))
  console.log('站点', link.url.origin, '\n工作目录', process.cwd())
  const { member, label, token, model } = await exchange(link.url, link.ticket, { claim: true })
  const keep = setInterval(() => {
    void exchange(link.url, token, {}).catch(() => clearInterval(keep))
  }, 7500).unref()
  let server
  const close = () => exchange(link.url, token, { close: true }).catch(() => {})
  try {
    if (!/^[\w.-]+$/.test(model)) throw Error('模型无效')
    console.log('账号', clean(member), '\n设备', clean(label))
    console.log('本次命令行中的第一条 Phase 任务将共享最近一轮文字。手机可补充、停止或拒绝请求。')
    console.log('审批请留在电脑。切换任务、退出或超过 4 小时即结束共享。')
    if (await ask('确认是本人账号和授权目录后输入 YES 开始 ') !== 'YES') return
    const secret = randomBytes(32).toString('base64url')
    // The 0.134 terminal reads its own provider and model even when using --remote.
    const config = ['-c', 'model_provider="phase"', '-c', 'model=' + JSON.stringify(model),
      '-c', 'approval_policy="on-request"', '-c', 'sandbox_mode="read-only"']
    server = spawn(exe, [...config,
      'app-server', '--listen', 'ws://127.0.0.1:0', '--ws-auth', 'capability-token',
      '--ws-token-sha256', createHash('sha256').update(secret).digest('hex')],
    { windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
    const local = await connect(server, secret)
    if (local.config.model_provider !== 'phase' ||
      local.config.model_providers?.phase?.base_url?.replace(/\/$/, '') !== link.url.origin + '/codex/v1') {
      throw Error('请先配置同站点的 Phase 提供商')
    }
    clearInterval(keep)
    await exchange(link.url, token, {})
    const tui = spawn(exe, [...config, '--remote', local.url, '--remote-auth-token-env', 'PHASE_LOCAL_SOCKET'],
      { stdio: 'inherit', env: { ...process.env, PHASE_LOCAL_SOCKET: secret } })
    const completed = new Promise((resolve, reject) => { tui.once('exit', resolve); tui.once('error', reject) })
    // A phone disconnect only ends sharing. The local task stays in this terminal.
    void sync(link, token, local).finally(() => { local.ws.close(); return close() })
    await completed
  } finally {
    clearInterval(keep)
    server?.kill()
    await close()
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch(() => {
    console.error('未能接续。请检查 Node.js 和 Codex 版本、Phase 提供商与配对有效期，重新生成配对码。')
    process.exitCode = 1
  })
}
