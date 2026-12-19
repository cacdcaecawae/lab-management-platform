// Embedded in the Windows helper. Only user-visible conversations resolved locally can be continued.
import { spawn } from 'node:child_process'
import { createCipheriv, createDecipheriv, createHash, randomBytes } from 'node:crypto'
import { once } from 'node:events'
import { lstatSync, mkdirSync, readFileSync, realpathSync, statSync, writeFileSync } from 'node:fs'
import { request } from 'node:http'
import { homedir } from 'node:os'
import { basename, dirname, isAbsolute, join, relative, sep } from 'node:path'
import { createInterface } from 'node:readline'
import { Duplex } from 'node:stream'
import { setTimeout as wait } from 'node:timers/promises'
import { pathToFileURL } from 'node:url'

const nonce = () => randomBytes(16).toString('base64url')
const clip = text => text.length > 64000 ? text.slice(0, 64000) + '…' : text
const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/
const validKey = value => typeof value === 'string' && /^[\w-]{43}$/.test(value)
const output = message => process.stdout.write(JSON.stringify(message) + '\n')
const status = (state, message) => output({ type: 'status', state, message })

export function channel({ id, key: secret }, viewer) {
  if (!uuid.test(id) || !validKey(secret) || typeof viewer !== 'string' || !/^[\w-]{22}$/.test(viewer)) throw Error('设备凭证无效')
  const key = Buffer.from(secret, 'base64url')
  return {
    encode(snapshot) {
      const iv = randomBytes(12)
      const cipher = createCipheriv('aes-256-gcm', key, iv)
      cipher.setAAD(Buffer.from(id + '/' + viewer + '/snapshot'))
      const packet = Buffer.concat([iv, cipher.update(JSON.stringify(snapshot)), cipher.final(), cipher.getAuthTag()])
      if (packet.length > 73_000) throw Error('任务详情过长')
      return packet.toString('base64url')
    },
    decode(command) {
      if (typeof command !== 'string' || command.length > 12288 || !/^[\w-]+$/.test(command)) throw Error('指令无效')
      const buf = Buffer.from(command, 'base64url')
      const cipher = createDecipheriv('aes-256-gcm', key, buf.subarray(0, 12))
      cipher.setAAD(Buffer.from(id + '/' + viewer + '/command'))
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

// Only current-account, interactive parent threads. An empty provider filter includes
// Phase and the user's other providers. Never accept a path, a model or an RPC from the web.
const scope = { currentAccountOnly: true, modelProviders: [], archived: false, sortKey: 'updated_at' }
function visible(t) {
  return !!t?.id && typeof t.cwd === 'string' && isAbsolute(t.cwd) && !t.parentThreadId && !t.attachedToThreadId &&
    !t.agentRole && !t.agentNickname && !t.ephemeral && !t.archived && !t.source?.subAgent
}
async function lookup(rpc, id) {
  if (typeof id !== 'string' || !id || id.length > 128) throw Error('无效的对话')
  const list = await rpc('thread/list', { ...scope, includedThreadIds: [id], limit: 1 })
  const row = list.data.find(t => t.id === id && visible(t))
  if (!row) throw Error('对话已不可用')
  return row
}

// ChatGPT puts a chat in the project whose folder holds it (the innermost one). Chats begun from 新聊天 have none.
function projectOf(cwd, projects) {
  let best = '', depth = -1
  for (const { name, roots } of projects) {
    for (const root of roots) {
      const part = relative(root, cwd)
      if (isAbsolute(part) || part === '..' || part.startsWith('..' + sep) || root.length <= depth) continue
      best = name
      depth = root.length
    }
  }
  return best
}

function summary(t, projects = [], pins = []) {
  const name = t.name?.trim() || t.preview?.trim() || '未命名对话'
  const active = t.status?.type === 'active'
  return {
    id: t.id, title: name.slice(0, 160).replace(/\s+/gu, ' '), project: (basename(t.cwd) || t.cwd).slice(0, 180),
    group: projectOf(t.cwd, projects).slice(0, 180), pinned: pins.includes(t.id),
    updated: t.updatedAt || t.createdAt || 0,
    state: active ? (t.status.activeFlags?.length ? 'attention' : 'running') : 'idle',
  }
}

// Pins are this computer's, kept by the helper. ChatGPT's own pins live in its window state, which we never write.
const pinId = /^[\w-]{1,128}$/
const cleanPins = ids => Array.isArray(ids) ? [...new Set(ids.filter(id => typeof id === 'string' && pinId.test(id)))].slice(0, 50) : []
export function memoryFiles(projects = []) {
  let pins = []
  return { projects: async () => projects, pins: () => pins, savePins: ids => { pins = cleanPins(ids) } }
}
export function desktopFiles(env = process.env) {
  const state = join(env.CODEX_HOME || join(homedir(), '.codex'), '.codex-global-state.sqlite')
  const file = join(env.LOCALAPPDATA || homedir(), 'Phase', 'Remote', 'pins.json')
  let known = []
  return {
    // ChatGPT's sidebar projects, opened read-only. Unreadable (busy, or a ChatGPT that stores them elsewhere): the last list.
    async projects() {
      try {
        const { DatabaseSync } = await import('node:sqlite')
        const db = new DatabaseSync(state, { readOnly: true })
        try {
          const get = key => JSON.parse(db.prepare("select value from settings where scope = 'global' and key = ?").get(key)?.value ?? 'null')
          const all = get('local-projects') ?? {}, order = get('project-order') ?? []
          known = [...new Set([...order, ...Object.keys(all)])].map(id => all[id])
            .filter(p => typeof p?.name === 'string' && p.name.trim() && Array.isArray(p.rootPaths))
            .map(p => ({ name: p.name.trim(), roots: p.rootPaths.filter(root => typeof root === 'string' && isAbsolute(root)) }))
        } finally { db.close() }
      } catch {}
      return known
    },
    pins() {
      try { return cleanPins(JSON.parse(readFileSync(file, 'utf8'))) } catch { return [] }
    },
    savePins(ids) {
      mkdirSync(dirname(file), { recursive: true })
      writeFileSync(file, JSON.stringify(cleanPins(ids)))
    },
  }
}

// Whitelist visible messages, never include reasoning, environment, shell output or image bytes.
function transcript(turn, partial) {
  const items = []
  let left = 64000
  const push = (role, text, name) => {
    if (!text || !left) return
    if (text.length > left || items.length >= 256) {
      items.push({ role, text: text.slice(0, left) + '\n…内容过长，请在电脑上查看完整记录', name })
      left = 0
      return
    }
    left -= text.length
    items.push({ role, text, name })
  }
  for (const item of turn.items) {
    if (!left) break
    if (item.type === 'userMessage') {
      push('user', item.content.map(c => c.type === 'text' ? c.text : ['image', 'localImage'].includes(c.type) ? '[图片]' : '').filter(Boolean).join('\n'))
    }
    if (item.type === 'agentMessage') push('assistant', item.text)
    if (item.type === 'commandExecution') push('step', '执行命令')
    if (item.type === 'webSearch') push('step', '联网搜索')
    if (item.type === 'fileChange') {
      for (const f of item.changes || []) {
        const name = basename(f.path).slice(0, 180)
        push('step', '文件变更 · ' + name)
        // Preview the recorded addition, never read a path mentioned in a message.
        if (item.status === 'completed' && f.kind?.type === 'add' && /\.csv$/i.test(name) &&
            typeof f.diff === 'string' && f.diff.length <= 16000) push('csv', f.diff, name)
      }
    }
  }
  if (partial?.turnId === turn.id && turn.status === 'inProgress' && !turn.items.some(i => i.id === partial.id)) {
    push('assistant', partial.text)
  }
  return { id: turn.id, at: turn.startedAtMs ?? (turn.startedAt ? turn.startedAt * 1000 : 0), items }
}

function turns(rpc, threadId, cursor, limit, itemsView = 'full') {
  return rpc('thread/turns/list', { threadId, cursor, limit, itemsView, deferImages: true, sortDirection: 'desc' })
}

const finished = { completed: 'done', interrupted: 'stopped', failed: 'failed' }
const idle = state => ['waiting', 'done', 'stopped', 'failed', 'saved'].includes(state)

export function task(cwd, rpc, reply, shared, target = '') {
  const view = { cwd, thread: target, source: target ? 'existing' : 'waiting', state: 'waiting', latest: null,
    turn: '', revision: nonce(), receipt: '', note: '', ok: false, receipts: [], approvals: 0 }
  const requests = new Map()
  const patches = new Map()
  let startingUntil = 0, pollAfter = 0
  let threadId = target, turnId, approval, partial, needsInput = false, attached = false, invalid = false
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
    view.latest = null
    view.turn = ''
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
    if (method === 'account/updated') {
      invalid = true
      return reset()
    }
    if (invalid || !threadId || p?.threadId !== threadId) return
    pollAfter = 0
    if (method === 'thread/closed' || method === 'thread/archived' || method === 'thread/deleted') {
      invalid = true
      return reset()
    }
    if ((method === 'turn/started' && p.turn?.id !== turnId) || method === 'turn/completed') invalidate()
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
  async function check() {
    const thread = await lookup(rpc, threadId)
    if (invalid || thread.cwd !== cwd) throw Error('对话或目录已变化')
    return thread
  }

  async function attach() {
    if (attached) return
    const session = await rpc('thread/resume', { threadId, excludeTurns: true })
    if (invalid || session.cwd !== cwd || !visible(session.thread) || session.thread.cwd !== cwd ||
        session.thread.id !== threadId) throw Error('任务已变化')
    attached = true
    needsInput = !!session.thread.status?.activeFlags?.length
  }

  async function refresh(poll = false) {
    if (invalid) throw Error('对话已不可用')
    if (!threadId || (poll && Date.now() < pollAfter)) return
    // Newly started threads aren't indexed until after the first turn reaches disk.
    if (Date.now() < startingUntil) return
    const thread = await check()
    const live = thread.status?.type === 'active'
    // Reading unloaded history must never acquire the desktop client's writer lock.
    if (live && shared && !attached) await attach()
    pollAfter = live ? 0 : Date.now() + 4000
    if (turnId && idle(view.state) && !live) {
      const { data } = await turns(rpc, threadId, undefined, 1, 'notLoaded')
      if (data[0]?.id === turnId && finished[data[0].status] === view.state) return
    }
    const { data } = await turns(rpc, threadId, undefined, 1)
    if (invalid) throw Error('对话已变化')
    if (!data.length) return turnId ? reset() : undefined
    const turn = data[0]
    if (turn.id !== turnId) {
      view.turn = nonce()
      invalidate()
      turnId = turn.id
      for (const [key, r] of requests) if (r.turnId !== turnId) requests.delete(key)
    }
    if (turn.status === 'inProgress') {
      if (attached) running()
      else change('readonly')
    } else {
      // Another process may still be writing its rollout. Its disk snapshot alone can't prove a stop.
      change((view.state === 'saved' || (!attached && thread.status?.type === 'notLoaded')) && turn.status === 'interrupted'
        ? 'saved' : finished[turn.status] ?? 'failed')
      clear()
    }
    view.latest = transcript(turn, partial)
  }

  async function history(cursor) {
    await check()
    const page = await turns(rpc, threadId, cursor, 8)
    if (invalid) throw Error('对话已变化')
    return { history: page.data.map(t => transcript(t, partial)).reverse(), cursor: page.nextCursor }
  }

  async function release() {
    if (attached && shared && !invalid) await rpc('thread/unsubscribe', { threadId })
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
    if (action.kind !== 'stop' && action.kind !== 'decline' && !directory(cwd)) {
      view.note = '原工作目录不可用，请在电脑上核对'
      return
    }
    if (invalid || !validAction(action, connection) || action.revision !== view.revision) return
    invalidate() // Consume before I/O. A lost acknowledgement never triggers a replay.
    const text = typeof action.text === 'string' && action.text.length <= 800 ? action.text.trim() : ''
    const input = [{ type: 'text', text }]
    view.note = '操作未确认，请核对电脑'
    if (action.kind === 'start' && idle(view.state) && text) {
      if (!threadId) {
        const session = await rpc('thread/start', { cwd, approvalPolicy: 'on-request', approvalsReviewer: 'user', sandbox: 'read-only' })
        if (invalid || !validAction(action, connection) || session.cwd !== cwd || !visible(session.thread) ||
            session.thread.cwd !== cwd || session.sandbox.type !== 'readOnly') return
        view.thread = threadId = session.thread.id
        view.source = 'new'
        attached = true
      } else if (!attached) {
        const before = view.revision
        try {
          await attach()
        } catch {
          view.note = '无法接续，原对话可能正被其他 Codex 进程占用。请在电脑上核对后重试'
          return
        }
        // A desktop turn could have started while the writer was being acquired.
        await refresh()
        if (invalid || before !== view.revision || !idle(view.state) || !validAction(action, connection)) {
          view.note = '电脑上的对话已变化，请重新核对'
          return
        }
      }
      const result = await rpc('turn/start', { threadId, input })
      // An immediate interrupt or steer must target the new turn before it is indexed.
      turnId = result?.turn?.id
      view.turn = nonce()
      view.latest = turnId ? { id: turnId, at: Date.now(), items: [{ role: 'user', text }] } : null
      startingUntil = Date.now() + 500
      pollAfter = 0
      change('running')
      view.note = '已发送到电脑'
    } else if (action.kind === 'steer' && view.state === 'running' && !needsInput && text) {
      await rpc('turn/steer', { threadId, expectedTurnId: turnId, input })
      view.note = '已补充到当前任务'
    } else if (action.kind === 'stop' && attached && threadId && turnId && !idle(view.state)) {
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
  return { view, observe, refresh, apply, history, release, invalidate, get attached() { return attached } }
}

function validAction(action, connection) {
  return !connection?.aborted && Number.isSafeInteger(action.ts) && Math.abs(Date.now() - action.ts) <= 20000
}

function directory(cwd) {
  try {
    return !cwd.startsWith('\\\\') && realpathSync.native(cwd) === cwd && statSync(cwd).isDirectory()
  } catch { return false }
}

// The relay still limits each frame to 96 KiB. Split *bounded* pages, never approvals
// or commands at arbitrary character offsets. Each encrypted fragment carries its own index.
export function packets(payload) {
  const raw = Buffer.from(JSON.stringify(payload))
  if (raw.length <= 72000) return [payload]
  if (raw.length > 4 * 1024 * 1024) throw Error('对话过长')
  const stream = nonce()
  const result = []
  for (let i = 0; i < raw.length; i += 48000) {
    result.push({ kind: 'part', stream, index: result.length, last: i + 48000 >= raw.length,
      data: raw.subarray(i, i + 48000).toString('base64url') })
  }
  return result
}

// One local App Server client. Browsers have independent page cursors and selections,
// but observing the same thread shares its live approval and single-use revision.
export function workspace(cwd, rpc, reply, shared, releaseWriters, files = memoryFiles()) {
  const peers = new Map()
  const tasks = new Set()
  let listDue = 0, changedAccount = false, released = false
  function observe(packet) {
    if (packet.method === 'account/updated' && (peers.size || tasks.size)) changedAccount = true
    if (packet.method === 'thread/archived' || packet.method === 'thread/deleted') {
      for (const peer of peers.values()) {
        peer.paged = false
        peer.first = undefined
      }
    }
    if (['thread/started', 'thread/name/updated', 'thread/archived', 'thread/unarchived', 'thread/deleted',
      'thread/status/changed', 'turn/completed'].includes(packet.method)) listDue = 0
    for (const work of tasks) work.observe(packet)
  }
  async function catalog(cursor, query = '') {
    const projects = await files.projects(), pins = files.pins()
    const row = t => summary(t, projects, pins)
    if (query) {
      const page = await rpc('thread/search', { currentAccountOnly: true, archived: false, sortKey: 'updated_at',
        cursor, limit: 40, searchTerm: query })
      return { rows: page.data.map(item => item.thread).filter(visible).map(row), cursor: page.nextCursor }
    }
    const page = await rpc('thread/list', { ...scope, cursor, limit: 40 })
    const rows = page.data.filter(visible).map(row)
    // Pinned chats lead the first page even when older than it. A later page may repeat one: the page keeps one per id.
    const missing = cursor ? [] : pins.filter(id => !rows.some(r => r.id === id))
    if (missing.length) {
      const extra = await rpc('thread/list', { ...scope, includedThreadIds: missing, limit: missing.length })
      rows.unshift(...extra.data.filter(t => missing.includes(t.id) && visible(t)).map(row))
    }
    return { rows, cursor: page.nextCursor }
  }
  const verbs = { pin: '置顶', unpin: '取消置顶', archive: '归档', delete: '删除' }
  // Archive and delete are Codex's own (ChatGPT shows archived chats and can restore them). Never on a running chat.
  async function manage(peer, op) {
    const target = await lookup(rpc, op.thread)
    const pins = files.pins().filter(id => id !== target.id)
    if (op.kind === 'pin') {
      // shortcut: a pin whose chat was archived or deleted in ChatGPT stays (unshown) and counts here; prune if anyone hits 50.
      if (pins.length >= 50) return error(peer, op, '最多置顶 50 条对话')
      files.savePins([target.id, ...pins])
    } else {
      if (op.kind !== 'unpin') {
        const held = [...tasks].filter(work => work.view.thread === target.id)
        if (target.status?.type === 'active' || held.some(work => !idle(work.view.state))) {
          return error(peer, op, '对话正在运行，请先停止再' + verbs[op.kind])
        }
        for (const work of held) {
          for (const other of peers.values()) {
            if (other.work !== work) continue
            other.work = undefined
            other.send({ kind: 'unavailable', selection: other.selection, note: '对话已' + verbs[op.kind] })
          }
          await release(work)
        }
        await rpc(op.kind === 'archive' ? 'thread/archive' : 'thread/delete', { threadId: target.id })
      }
      files.savePins(pins)
    }
    listDue = 0
    publishList(peer, await catalog(undefined, peer.query), 'replace')
  }
  function publishList(peer, page, mode) {
    const rows = JSON.stringify(page.rows)
    if (mode === 'update' && rows === peer.first) return
    if (mode === 'update' && (!peer.paged || !page.cursor)) mode = 'replace'
    if (mode !== 'append') peer.first = rows
    if (mode !== 'update') {
      peer.next = page.cursor
      peer.paged = mode === 'append'
    }
    // manage: this helper takes pin, unpin, archive and delete (an older one ignores them, so the page offers none).
    peer.send({ kind: 'catalog', mode, query: peer.query, rows: page.rows, more: !!peer.next, manage: true })
  }
  async function publish(peer, page) {
    const view = peer.work.view
    const current = JSON.stringify(view)
    if (!page && peer.last === current) return
    // Another client may have finished several turns between polls. Replace the
    // previous partial turn too. A larger gap gets a fresh page and cursor.
    if (!page && peer.tail && view.latest && view.latest.id !== peer.tail) {
      page = await peer.work.history()
      const start = page.history.findIndex(turn => turn.id === peer.tail)
      if (start >= 0) page = { history: page.history.slice(start), cursor: peer.older }
    }
    if (page) peer.older = page.cursor
    peer.tail = view.latest?.id
    peer.last = current
    peer.send({ kind: 'view', selection: peer.selection, task: view,
      history: page?.history, more: !!peer.older })
  }
  function leave(viewer) {
    peers.delete(viewer)
  }
  function error(peer, op, note) {
    peer.send({ kind: 'error', request: op.id, selection: op.selection, note })
  }
  async function dispatch(viewer, op, send, signal) {
    if (changedAccount || signal?.aborted || typeof op?.id !== 'string' || !/^[\w-]{16,50}$/.test(op.id)) return
    if (!peers.has(viewer)) {
      peers.set(viewer, { send: message => {
        if (!signal?.aborted && !changedAccount) send(message)
      } })
    }
    const peer = peers.get(viewer)
    if (!validAction(op, signal)) return error(peer, op, '指令已过期，请核对电脑和手机的时间')
    try {
      if (op.kind === 'list' || op.kind === 'more') {
        const more = op.kind === 'more'
        if (more && !peer.next) return error(peer, op, '请刷新对话列表')
        if (!more) peer.query = typeof op.text === 'string' ? op.text.trim().slice(0, 120) : ''
        publishList(peer, await catalog(more ? peer.next : undefined, peer.query), more ? 'append' : 'replace')
        listDue = Date.now() + 15000
        return
      }
      if (op.kind === 'leave') {
        if (op.selection === peer.selection) peer.work = undefined
        return
      }
      if (Object.hasOwn(verbs, op.kind)) return await manage(peer, op)
      if (op.kind === 'open' || op.kind === 'new') {
        const fresh = op.kind === 'new'
        peer.work = undefined
        peer.selection = op.id
        peer.last = ''
        const original = fresh && !op.thread ? null : await lookup(rpc, op.thread)
        if (signal?.aborted || changedAccount) return
        let work = !fresh && [...tasks].find(item => item.view.thread === original.id)
        if (!work) {
          work = task(original?.cwd ?? cwd, rpc, reply, shared, fresh ? '' : original.id)
          tasks.add(work)
        }
        const page = fresh ? { history: [] } : await work.history()
        await work.refresh()
        if (changedAccount || signal?.aborted) return
        peer.work = work
        await publish(peer, page)
        return
      }
      const work = peer.work
      if (!work || op.selection !== peer.selection) return error(peer, op, '对话已切换，请重新核对')
      if (op.kind === 'earlier') {
        if (!peer.older) return error(peer, op, '已到最早一条消息')
        const page = await work.history(peer.older)
        peer.older = page.cursor
        peer.send({ kind: 'earlier', selection: peer.selection, history: page.history, more: !!peer.older })
        return
      }
      if (!['start', 'stop', 'steer', 'decline', 'accept'].includes(op.kind)) return
      await work.refresh()
      if (signal?.aborted || changedAccount) return
      try {
        await work.apply(op, signal)
      } finally {
        if (work.view.thread) listDue = 0
        await publish(peer)
      }
    } catch {
      error(peer, op, op.kind === 'list' || op.kind === 'more' ? '无法读取对话列表，请在电脑上检查 Codex'
        : Object.hasOwn(verbs, op.kind) ? '无法' + verbs[op.kind] + '这条对话，请在电脑上核对'
          : '无法访问原对话，请在电脑上核对账号、目录或占用状态')
    }
  }
  async function release(work) {
    released ||= work.attached
    tasks.delete(work)
    await work.release().catch(() => {})
  }
  async function refresh() {
    if (changedAccount) throw Error('本机账号已变化')
    if (peers.size && Date.now() >= listDue) {
      const live = [...peers.values()].filter(peer => peer.query === '')
      if (live.length) {
        const page = await catalog()
        for (const peer of live) publishList(peer, page, 'update')
      }
      listDue = Date.now() + 15000
    }
    for (const work of tasks) {
      const viewers = [...peers.values()].filter(peer => peer.work === work)
      if (!viewers.length && (!work.attached || shared || idle(work.view.state))) {
        await release(work)
        continue
      }
      try {
        await work.refresh(true)
        for (const peer of viewers) await publish(peer)
        work.retrying = false
      } catch {
        for (const peer of viewers) {
          peer.work = undefined
          peer.send({ kind: 'unavailable', selection: peer.selection, note: '无法读取原对话，请刷新后重试' })
        }
        // A transient read failure must not kill a private task owning its writer.
        if (!shared && work.attached && !idle(work.view.state) && !work.retrying) work.retrying = true
        else await release(work)
      }
    }
    // Unsubscribing does not release a private writer. Recycle our stdio child only
    // after all its writers have finished, preserving read-only windows and cursors.
    if (released && !shared && peers.size && ![...tasks].some(work => work.attached)) {
      await releaseWriters?.()
      released = false
    }
  }
  return { observe, dispatch, refresh, leave, disconnect: () => peers.clear(),
    get changedAccount() { return changedAccount },
    get idle() { return !peers.size && !tasks.size } }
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

async function runtime(codex, cwd, shared, signal, observe) {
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
  function receive(line) {
    if (ended.signal.aborted) return
    try {
      const packet = JSON.parse(line)
      if (packet.method) observe(packet)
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
    return { rpc, reply, closed: ended.signal, close }
  } catch (error) {
    close()
    throw error
  }
}

export async function local(codex, cwd, shared, signal) {
  let client
  async function reopen() {
    client?.close()
    client = await runtime(codex, cwd, shared, signal, work.observe)
  }
  const work = workspace(cwd, (...args) => client.rpc(...args), msg => client.reply(msg), shared, reopen, desktopFiles())
  await reopen()
  return Object.defineProperty(Object.assign(work, { close: () => client.close(), shared }), 'closed',
    { get: () => client.closed })
}

export function checkDevice(device, site, cwd) {
  if (!device || device.history !== true || device.site !== site || device.cwd !== cwd || !uuid.test(device.id) ||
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
    device = checkDevice({ site, cwd, id, token, key, member, label, history: true }, site, cwd)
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
  let work, retry = 1000, localErrors = 0
  while (!signal.aborted) {
    status('connecting')
    const ws = new WebSocket('wss://' + site.slice(8) + '/ws/codex/' + id + '/')
    const gone = new AbortController()
    const active = AbortSignal.any([gone.signal, signal])
    const commands = []
    const peers = new Map()
    let revoked = false
    const close = () => { gone.abort(); ws.close() }
    signal.addEventListener('abort', close, { once: true })
    ws.onopen = () => {
      if (!active.aborted && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ desktop: token }))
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
          if (e.data.length > 13312) return close()
          const { left, viewer, command } = JSON.parse(e.data)
          if (left) {
            peers.get(left)?.abort()
            peers.delete(left)
            work?.leave(left)
            return
          }
          if (commands.length >= 32) return close()
          const link = channel(device, viewer)
          if (!peers.has(viewer)) peers.set(viewer, new AbortController())
          const watch = AbortSignal.any([active, peers.get(viewer).signal])
          const send = message => {
            if (watch.aborted || ws.readyState !== WebSocket.OPEN) return
            for (const part of packets(message)) ws.send(JSON.stringify({ viewer, snapshot: link.encode(part) }))
          }
          commands.push([viewer, link.decode(command), send, watch])
        } catch { close() }
      }
      status('online')
      retry = 1000
      while (!active.aborted && ws.readyState === WebSocket.OPEN) {
        try {
          if (work?.closed.aborted || work?.changedAccount) {
            work.close()
            work = undefined
            throw Error('本机连接已变化')
          }
          if (!work && commands.length) {
            work = await local(codex, cwd, true, signal).catch(() => local(codex, cwd, false, signal))
          }
          if (commands.length) await work.dispatch(...commands.shift())
          if (!commands.length) {
            await work?.refresh()
            // Exiting our private process releases its writer locks. The daemon lives on.
            if (work?.idle) { work.close(); work = undefined }
          }
          localErrors = 0
        } catch {
          localErrors++
          break
        }
        if (!commands.length) await wait(700, null, { signal: active })
      }
    } catch {
      // Disconnects only trigger a fresh selection. Never queue a command for the next connection.
    } finally {
      signal.removeEventListener('abort', close)
      close()
      work?.disconnect()
    }
    if (revoked) { work?.close(); return status('revoked') }
    if (localErrors >= 3) { work?.close(); throw Error('请检查本机 Codex') }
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
