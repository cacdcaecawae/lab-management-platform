import type { GatewayModel } from '@/api/types'

// Keep only the public challenge across the login redirect, outside the URL and tab history.
let historyRequested = false
export function takeHistoryRequest() {
  const open = historyRequested
  historyRequested = false
  return open
}

let invitation: { challenge: string; until: number } | undefined
export function acceptHandoff() {
  if (location.pathname !== '/codex') return
  if (location.hash === '#history') {
    history.replaceState(history.state, '', location.pathname)
    historyRequested = true
    window.dispatchEvent(new Event('phase-history'))
    return
  }
  if (!location.hash.startsWith('#authorize=')) return
  const match = /^#authorize=([a-f0-9]{64})$/.exec(location.hash)
  history.replaceState(history.state, '', location.pathname)
  invitation = match ? { challenge: match[1]!, until: Date.now() + 120_000 } : undefined
  if (match) window.dispatchEvent(new Event('phase-handoff'))
}

export function takeHandoff() {
  const request = invitation
  invitation = undefined
  return request
}

export const states = {
  waiting: '等待提问', running: '正在处理', command: '命令审批', file: '文件审批', attention: '等待确认',
  done: '已完成', stopped: '已中断', failed: '任务失败', readonly: '只读', saved: '本机记录',
}
// project: the folder's name. group: the ChatGPT project holding it ('' none); pinned: pinned on that computer.
// An older helper sends neither.
export type Thread = {
  id: string; title: string; project: string; updated: number; state: 'idle' | 'running' | 'attention'
  group?: string; groupKey?: string; pinned?: boolean; folder?: string; parent?: string
  order?: number // among everything pinned, projects included
  older?: boolean // fetched for its project or pin, ahead of the pages in between
}
export type RemoteProject = { key: string; name: string; path?: string; pinned?: boolean; order?: number; hint?: string }
// fill: this helper fetches the older chats of one project on request.
export type ProjectSpace = { create: boolean; fill?: boolean; home: string; folder: string; projects: RemoteProject[] }
export type Manage = 'pin' | 'unpin' | 'archive' | 'delete'
export type ThreadFile = { id: string; name: string; refs?: string[]; change?: { id: string; added: number; removed: number } }
export type Turn = {
  id: string; at: number
  files?: ThreadFile[]
  ms?: number // how long it took
  error?: string // why it failed, in words chosen by the helper
  items: {
    role: 'assistant' | 'user' | 'step' | 'csv' | 'attachment'; text: string; name?: string
    omitted?: number // stands for this many items left out of a very long turn
    ref?: string; note?: string
    activity?: 'command' | 'file' | 'search' | 'image' | 'tool'; detail?: string
    status?: 'inProgress' | 'completed' | 'declined' | 'failed'; durationMs?: number; exitCode?: number
  }[]
}
// The latest turn, told from the one already on the page: items from the first changed one on, and the new end of a
// text that only grew. turn: its other fields, when they changed.
export type Patch = { id: string; from: number; items: Turn['items']; at?: number; grown?: string; turn?: Omit<Turn, 'items'> }
export function assemble(turn: Turn | null | undefined, patch: Patch): Turn | undefined {
  if (!turn || turn.id !== patch.id || patch.from > turn.items.length) return
  const items = turn.items.slice(0, patch.from)
  if (patch.grown !== undefined) {
    const item = turn.items[patch.from]
    if (item?.text.length !== patch.at) return
    items.push({ ...item!, text: item!.text + patch.grown })
  }
  return { ...(patch.turn ?? turn), items: [...items, ...patch.items] }
}
type Approval = { id: string; cwd: string; detail: string; reason: string; canAccept: boolean; child?: boolean }
// What Codex wants to know. No items: a request that can only be refused from here.
export type Question = { id: string; title: string; text: string; child?: boolean
  items: { id: string; header: string; text: string; options: { label: string; description: string }[] }[] }
export type RemoteModel = GatewayModel & { defaultEffort?: string; fast: boolean }
type Settings = { model: string; effort: string; serviceTier?: 'priority' | null }
export type Access = 'read' | 'ask' | 'review' | 'full'
export type AccessMenu = { current: Access | 'unknown' | 'custom'; options: Access[]; reason: '' | 'sandbox' | 'consent' | 'unavailable' }
export type Task = {
  access?: AccessMenu
  settings?: Settings
  project?: string
  thread: string; source: 'existing' | 'new' | 'waiting'; state: keyof typeof states; cwd: string
  turn: string; revision: string; latest: Turn | null
  retrying?: 'network' | 'service' // still running, but Codex cannot reach the model
  occupied?: boolean // open in another Codex process, so sending would fail
  maxText?: number // the longest question this helper takes
  approvals: number; approval?: Approval; question?: Question; receipt: string; note: string; ok: boolean
  receipts?: { id: string; note: string; ok: boolean }[]
}
export type Action = 'start' | 'settings' | 'access' | 'steer' | 'stop' | 'decline' | 'accept' | 'answer'
export type Operation = {
  id: string; kind: Action | Manage | 'list' | 'more' | 'open' | 'new' | 'earlier' | 'leave' | 'createProject' | 'file' | 'ping'
  file?: string; change?: string; offset?: number; version?: string
  project?: string; folder?: string
  access?: Access; confirmed?: boolean
  model?: string; effort?: string; serviceTier?: Settings['serviceTier']; tierChosen?: boolean
  selection?: string; thread?: string; text?: string; revision?: string; approval?: string
  answers?: Record<string, string>
  patches?: boolean // this page can put a turn and a list together from what changed
}
export type Packet =
  | { kind: 'file'; selection: string; request: string; data: string; total: number; version: string; offset: number; more: boolean }
  | { kind: 'catalog'; mode: 'replace' | 'update' | 'append'; rows: Thread[]; query: string; more: boolean; manage?: boolean; managed?: string
      // Only the changed rows, and what became of others. whole: together they are the entire list again.
      partial?: boolean; whole?: boolean; removed?: string[]; unpinned?: string[]
      space?: ProjectSpace; created?: { request: string; project: string } }
  | { kind: 'view'; now?: number; patch?: Patch; selection: string; task: Task; models?: RemoteModel[]; history?: Turn[]; more: boolean }
  | { kind: 'earlier'; selection: string; history: Turn[]; more: boolean }
  | { kind: 'unavailable'; selection: string; note: string }
  | { kind: 'error'; selection?: string; request: string; note: string }
type Part = { kind: 'part'; stream: string; index: number; last: boolean; data: string }
type Reconnect = { kind: 'reconnect'; retry: boolean }
const utf8 = new TextEncoder()

function decode(data: string) {
  return Uint8Array.from(atob(data.replaceAll('-', '+').replaceAll('_', '/')), c => c.charCodeAt(0))
}
function encode(data: Uint8Array) {
  return btoa(String.fromCharCode(...data)).replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/, '')
}

function importKey(raw: string) {
  return crypto.subtle.importKey('raw', decode(raw), 'AES-GCM', false, ['encrypt', 'decrypt'])
}

// A decoder belongs to one authenticated browser socket. Discard partial pages on reconnect.
export function reader(key: string, id: string, viewer: string) {
  if (typeof viewer !== 'string' || !/^[\w-]{22}$/.test(viewer)) throw new Error('连接标识无效')
  const secret = importKey(key)
  const additionalData = utf8.encode(id + '/' + viewer + '/snapshot')
  let stream = '', index = 0, partial = ''
  return async (encrypted: string): Promise<Packet | Reconnect | undefined> => {
    const bytes = decode(encrypted)
    const clear = await crypto.subtle.decrypt({
      name: 'AES-GCM', iv: bytes.slice(0, 12), additionalData,
    }, await secret, bytes.slice(12))
    let data: Packet | Reconnect | Part = JSON.parse(new TextDecoder().decode(clear))
    if (data.kind === 'part') {
      if (data.index !== index++ || (stream && data.stream !== stream) || typeof data.data !== 'string' ||
        data.data.length > 64000 || (!data.last && data.data.length !== 64000) || index > 88) throw new Error('消息分段无效')
      stream = data.stream
      partial += data.data
      if (!data.last) return
      data = JSON.parse(new TextDecoder().decode(decode(partial))) as Packet
      index = 0
      partial = stream = ''
    }
    if (index || !['catalog', 'view', 'earlier', 'file', 'error', 'unavailable', 'reconnect'].includes(data.kind)) throw new Error('消息无效')
    if (data.kind === 'view') {
      const task = data.task
      if (!Object.hasOwn(states, task.state) || !task.revision || typeof task.revision !== 'string' ||
        !task.cwd || typeof task.cwd !== 'string' || typeof task.thread !== 'string' ||
        (task.source === 'waiting' ? task.thread !== '' : !task.thread)) throw new Error('任务状态不完整')
    }
    return data
  }
}

export async function command(key: string, id: string, viewer: string, data: Operation) {
  const iv = crypto.getRandomValues(new Uint8Array(12))
  const cipher = await crypto.subtle.encrypt({
    name: 'AES-GCM', iv, additionalData: utf8.encode(id + '/' + viewer + '/command'),
  }, await importKey(key), utf8.encode(JSON.stringify({ ...data, ts: Date.now() })))
  return encode(new Uint8Array([...iv, ...new Uint8Array(cipher)]))
}
