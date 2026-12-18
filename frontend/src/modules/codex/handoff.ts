// Keep only the public challenge across the login redirect, outside the URL and tab history.
let invitation: { challenge: string; until: number } | undefined
export function acceptHandoff() {
  if (location.pathname !== '/codex' || !location.hash.startsWith('#authorize=')) return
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

export const sources = {
  existing: '已接续电脑任务，沿用本机权限', new: '网页发起的任务',
  waiting: '未连接桌面任务，发送将新建任务', multiple: '此目录有多项任务，请等到仅剩一项',
}
export const states = {
  waiting: '等待提问', running: '正在处理', command: '命令审批', file: '文件审批', attention: '等待确认',
  done: '已完成', stopped: '已中断', failed: '任务失败',
}
type Approval = { id: string; cwd: string; detail: string; reason: string; canAccept: boolean }
export type Task = {
  source: keyof typeof sources; state: keyof typeof states; cwd: string; turn?: string; revision: string; question: string; answer: string
  approvals: number; approval?: Approval; receipt: string; note: string; ok: boolean
  receipts?: { id: string; note: string; ok: boolean }[]
}
export type Action = 'start' | 'steer' | 'stop' | 'decline' | 'accept'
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
export async function readTask(key: string, id: string, encrypted: string): Promise<Task> {
  const bytes = decode(encrypted)
  const clear = await crypto.subtle.decrypt({
    name: 'AES-GCM', iv: bytes.slice(0, 12), additionalData: utf8.encode(id + '/snapshot'),
  }, await importKey(key), bytes.slice(12))
  const task: Task = JSON.parse(new TextDecoder().decode(clear))
  if (!Object.hasOwn(sources, task.source) || !Object.hasOwn(states, task.state) ||
    !task.revision || typeof task.revision !== 'string' ||
    !task.cwd || typeof task.cwd !== 'string') throw new Error('任务状态不完整')
  return task
}

export async function command(key: string, id: string, data: { id: string; revision: string; kind: Action; text: string; approval?: string }) {
  const iv = crypto.getRandomValues(new Uint8Array(12))
  const cipher = await crypto.subtle.encrypt({
    name: 'AES-GCM', iv, additionalData: utf8.encode(id + '/command'),
  }, await importKey(key), utf8.encode(JSON.stringify({ ...data, ts: Date.now() })))
  return encode(new Uint8Array([...iv, ...new Uint8Array(cipher)]))
}
