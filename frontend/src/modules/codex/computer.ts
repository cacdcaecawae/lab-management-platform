import { shallowReactive } from 'vue'
import { ElMessage } from 'element-plus'
import { ApiError } from '@/api/client'
import { devices } from './api'
import { command, reader, type Manage, type Operation, type Packet, type ProjectSpace, type Thread } from './handoff'

type Socket = { ws: WebSocket; key: string; viewer: string }
export type Computer = ReturnType<typeof connectComputer>

// disconnect's forget: the list and what was read must go (another account on the computer, an invalid or revoked
// device). Otherwise only the connection dropped, and the last list stays on screen until the computer answers again.
export function connectComputer(id: string, receive: (packet: Packet) => void,
  disconnect: (reason: string, forget: boolean) => void) {
  let stopped = false, broken = false, timer: number | undefined, listTimer: number | undefined
  let req: AbortController | undefined, socket: Socket | undefined, request = ''
  const retryMs = 4000
  // Failures in a row, whoever caused them. When the connection was last heard and since when it works.
  let failures = 0, heard = 0, readyAt = 0, probing: number | undefined, pulse: number | undefined
  let patient = 0 // until then the computer may still be working on what it was asked
  let localFailures = 0, nextAccountRetry = 0
  const guidance = () => localFailures >= 3 ? '请在电脑上打开 ChatGPT，检查 Codex 能否使用。网页会自动重连。' : ''
  let manageTimer: number | undefined
  let creating: { id: string; finish: (project?: string, message?: string) => void } | undefined
  // Projects opened on the page. The list holds the latest chats and a few of each project, so the rest is fetched, one
  // project after the other, and again when the list was replaced.
  let wanted: string[] = [], filling = ''
  const state = shallowReactive({
    ready: false, loading: true, problem: '', query: '', rows: [] as Thread[], recent: [] as Thread[], more: false,
    managing: undefined as { id: string; thread: string; kind: Manage } | undefined,
    manage: false, space: undefined as ProjectSpace | undefined, stuck: false,
    filled: new Map<string, boolean>() as ReadonlyMap<string, boolean>, // answered, or false: could not be read
  })

  function close(forget = false) {
    creating?.finish()
    clearTimeout(timer)
    timer = undefined
    clearTimeout(listTimer)
    clearInterval(pulse)
    clearTimeout(probing)
    probing = undefined
    patient = 0
    req?.abort()
    socket?.ws.close()
    socket = undefined
    state.ready = false
    if (forget) {
      state.rows = []
      state.recent = []
      state.space = undefined
    }
    state.more = false
    state.manage = false
    state.loading = false
    if (state.managing && !stopped) ElMessage.warning('电脑尚未确认操作，重连后请核对对话列表')
    finishManage()
  }

  function lost(invalid = false, reason = '') {
    // Returning to a phone's page often finds the connection gone: try at once, then space out.
    const soon = !reason && state.ready && performance.now() - readyAt > 10_000
    close(invalid)
    broken = invalid
    state.stuck = !invalid && ++failures >= 3
    state.problem = invalid ? '连接无效，请检查助手版本和设备授权' : reason || '连接中断，正在重连…'
    disconnect(state.problem, invalid)
    if (!invalid && !stopped) timer = window.setTimeout(connect, soon ? 0 : retryMs)
  }

  // A path can die without a close event. Ask a connection that has been quiet, and give up on silence.
  function check() {
    const asked = performance.now()
    if (!state.ready || document.hidden || probing !== undefined || asked - heard < 10_000 || asked < patient) return
    probing = window.setTimeout(() => {
      probing = undefined
      // A phone freezes a hidden page, and the answer with it. The next look at the page asks again.
      if (heard < asked && !document.hidden) lost()
    }, 8000)
    void send({ id: crypto.randomUUID(), kind: 'ping', selection: 'ping' }).catch(() => {})
  }

  async function send(op: Operation, valid = () => true) {
    const current = socket
    if (!current?.viewer) throw new Error('电脑还未连接')
    const encrypted = await command(current.key, id, current.viewer, op)
    if (current !== socket || current.ws.readyState !== WebSocket.OPEN || encrypted.length > 12288 || !valid())
      throw new Error('状态已变化')
    current.ws.send(JSON.stringify({ command: encrypted }))
    // Commands are answered in turn, and each has its own deadline of up to 24 s.
    if (op.kind !== 'ping' && op.kind !== 'leave') patient = performance.now() + 25_000
  }

  // again: after a failure, on a click.
  function fill(project: string, again = false) {
    if (!state.space?.fill || wanted.includes(project) || (state.filled.has(project) && !(again && !state.filled.get(project)))) return
    wanted.push(project)
    nextFill()
  }
  function nextFill() {
    if (!state.ready || state.loading || state.query || !wanted.length) return
    if (!state.more) wanted = [] // everything is here
    else list('', true, filling = wanted[0]!)
  }
  function filled(ok: boolean) {
    if (!filling) return
    state.filled = new Map(state.filled).set(filling, ok)
    wanted = wanted.filter(p => p !== filling)
    filling = ''
  }

  function list(query = state.query, more = false, project?: string) {
    if (!more && state.query !== query) {
      state.query = query
      state.rows = []
      state.more = false
    }
    if (!state.ready) return
    clearTimeout(listTimer)
    if (!project) filling = ''
    state.loading = true
    state.problem = guidance()
    const key = request = crypto.randomUUID()
    listTimer = window.setTimeout(() => lost(), 18000)
    void send({ id: key, kind: more ? 'more' : 'list', text: query, project, patches: true }).catch(() => {
      if (!stopped && request === key && state.ready) lost()
    })
  }

  // A filtered list only searches message text. Folder and device matches come from the recent list.
  async function reloadLists() {
    const current = socket
    try {
      if (state.query) await send({ id: crypto.randomUUID(), kind: 'list', text: '', patches: true })
      if (current === socket) list()
    } catch { if (current === socket) lost() }
  }

  function finishManage() {
    clearTimeout(manageTimer)
    state.managing = undefined
  }

  async function manage(kind: Manage, thread: string) {
    if (state.managing) return
    const id = crypto.randomUUID()
    state.managing = { id, kind, thread }
    manageTimer = window.setTimeout(() => {
      finishManage()
      ElMessage.warning('电脑尚未确认操作，请核对对话列表')
      void reloadLists()
    }, 21000)
    try { await send({ id, kind, thread }, () => state.managing?.id === id) }
    catch (err) {
      if (state.managing?.id === id) finishManage()
      throw err
    }
  }

  function confirmed(kind: Manage, thread: string) {
    const apply = (rows: Thread[]) => kind === 'pin' || kind === 'unpin'
      ? rows.map(row => row.id === thread ? { ...row, pinned: kind === 'pin' } : row)
      : rows.filter(row => row.id !== thread)
    state.rows = apply(state.rows)
    state.recent = apply(state.recent)
  }

  function createProject(id: string, text: string, folder?: string, thread?: string) {
    return new Promise<string>((resolve, reject) => {
      if (!state.ready || !state.space?.create || creating) return reject(new Error('请重新连接电脑'))
      const timer = window.setTimeout(() => finish(), 21000)
      function finish(project?: string, message?: string) {
        if (creating?.finish !== finish) return
        creating = undefined
        clearTimeout(timer)
        if (project) resolve(project)
        else reject(new Error(message || '电脑尚未确认，请核对项目列表后重试'))
      }
      creating = { id, finish }
      void send({ id, kind: 'createProject', text, folder, thread }).catch(() => finish())
    })
  }

  // A chat reached by paging has its neighbours around it, also when it is sent again for its project.
  function merge(list: Thread[], packet: Extract<Packet, { kind: 'catalog' }>) {
    const rows = new Map(list.map(row => [row.id, row]))
    for (const id of packet.removed ?? []) rows.delete(id)
    for (const id of packet.unpinned ?? []) if (rows.has(id)) rows.set(id, { ...rows.get(id)!, pinned: false, order: undefined })
    for (const row of packet.rows) rows.set(row.id, { ...row, older: !!row.older && (packet.whole === true || rows.get(row.id)?.older !== false) })
    return [...rows.values()]
  }

  function incoming(packet: Packet) {
    if (packet.kind === 'catalog') {
      // The site handshake can succeed while the local Codex is still unreachable.
      localFailures = failures = 0
      state.stuck = false
      const op = state.managing
      if (op && packet.managed === op.id) {
        confirmed(op.kind, op.thread)
        finishManage()
      } else if (op && packet.managed === undefined && packet.mode === 'replace') {
        // Older helpers only return the refreshed list, which may be filtered.
        finishManage()
        if (packet.query) void reloadLists()
      }
      state.manage = packet.manage === true
      if (packet.partial) {
        state.space = packet.space ?? state.space
        if (!packet.query) state.recent = merge(state.recent, packet)
        if (packet.query === state.query) {
          state.rows = packet.query ? merge(state.rows, packet) : state.recent
          state.more = packet.more
          nextFill()
        }
        return
      }
      state.space = packet.space
      if (packet.created && creating?.id === packet.created.request) creating.finish(packet.created.project)
      if (!packet.query && packet.mode === 'replace') state.recent = packet.rows
      if (packet.query !== state.query) return
      if (packet.mode !== 'update') {
        clearTimeout(listTimer)
        state.loading = false
        state.problem = ''
      }
      if (packet.mode === 'replace') state.filled = new Map()
      if (packet.mode === 'append') filled(true)
      // The first page always holds everything pinned: what it leaves out is no longer pinned.
      const known = packet.mode === 'replace' ? [] : packet.mode === 'append' || packet.query ? state.rows
        : state.rows.map(row => row.pinned ? { ...row, pinned: false, order: undefined } : row)
      state.rows = merge(known, packet)
      if (!packet.query) state.recent = state.rows
      state.more = packet.more
      nextFill()
    } else if (packet.kind === 'error' && packet.request === creating?.id) {
      creating.finish(undefined, packet.note)
    } else if (packet.kind === 'error' && packet.request === request) {
      clearTimeout(listTimer)
      state.loading = false
      // One project that cannot be read says so in its place.
      if (filling) filled(false)
      else state.problem = packet.note
      nextFill()
    } else if (packet.kind === 'error' && state.managing && packet.request === state.managing.id) {
      finishManage()
      ElMessage.warning(packet.note)
      list()
    } else receive(packet)
  }

  function reconnectAccount() {
    nextAccountRetry = performance.now() + retryMs
    return connect()
  }

  async function connect() {
    close()
    broken = false
    if (stopped) return
    state.problem = guidance()
    state.loading = true
    const current = req = new AbortController()
    timer = window.setTimeout(() => lost(), 15000)
    try {
      const { key, ticket } = await devices.connect(id, current.signal)
      if (current.signal.aborted) return
      const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
      const ws = new WebSocket(protocol + '//' + location.host + '/ws/codex/' + id + '/')
      const link = socket = { key, ws, viewer: '' }
      ws.onopen = () => { if (!current.signal.aborted) ws.send(JSON.stringify({ ticket })) }
      ws.onclose = e => { if (!current.signal.aborted) lost(e.code === 4403) }
      let decode: ReturnType<typeof reader> | undefined
      let queue = Promise.resolve()
      // Decrypt in wire order. Never let a late approval overwrite a newer decision.
      ws.onmessage = e => {
        heard = performance.now()
        patient = 0
        queue = queue.then(async () => {
          if (current.signal.aborted) return
          if (typeof e.data !== 'string' || e.data.length > 96 * 1024) throw new Error()
          const data = JSON.parse(e.data)
          if (!decode) {
            if (data.ready !== true) throw new Error()
            link.viewer = data.viewer
            decode = reader(key, id, link.viewer)
            clearTimeout(timer)
            state.ready = true
            readyAt = performance.now()
            pulse = window.setInterval(check, 30_000)
            await reloadLists()
            return
          }
          if (typeof data.snapshot !== 'string') throw new Error()
          const packet = await decode(data.snapshot)
          if (!packet || current.signal.aborted) return
          if (packet.kind === 'reconnect') {
            if (packet.retry) {
              localFailures++
              return lost(false, guidance() || '正在重新连接电脑上的 Codex…')
            }
            localFailures = 0
            close(true)
            disconnect('', true)
            // An old helper may report another account change on every new connection, even after a list.
            const wait = nextAccountRetry - performance.now()
            if (wait <= 0) return reconnectAccount()
            timer = window.setTimeout(reconnectAccount, Math.ceil(wait))
            return
          }
          incoming(packet)
        }).catch(() => { if (!current.signal.aborted) lost(true) })
      }
    } catch (err) {
      if (!current.signal.aborted) lost(err instanceof ApiError && [401, 403, 404].includes(err.status))
    }
  }
  void connect()
  return { state, send, list, fill, manage, createProject, connect, get viewer() { return socket?.viewer },
    check, retry: () => state.ready ? list() : connect(), stop() { stopped = true; close(true) },
    // A device-list refresh also calls wake. Only a suspended link has no retry scheduled.
    suspend: () => close(),
    wake() { if (!stopped && !broken && timer === undefined && !state.ready && !state.loading) void connect() } }
}
