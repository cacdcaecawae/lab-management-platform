type State = 'waiting' | 'running' | 'command' | 'file' | 'attention' | 'done' | 'stopped' | 'failed'
export type Task = {
  state: State; turn?: string; revision: string; receipt: string; note: string; question: string; answer: string; approvals: number
  receipts?: { id: string; note: string }[]
}
export type Action = 'steer' | 'stop' | 'decline'
const utf8 = new TextEncoder()

function decode(data: string) {
  return Uint8Array.from(atob(data.replaceAll('-', '+').replaceAll('_', '/')), c => c.charCodeAt(0))
}
function encode(data: Uint8Array) {
  return btoa(String.fromCharCode(...data)).replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/, '')
}
export function secret() {
  return encode(crypto.getRandomValues(new Uint8Array(32)))
}

let link: { id: string; secret: string } | undefined
export function acceptHandoff() {
  if (location.pathname !== '/codex' || !location.hash.startsWith('#phase=')) return
  const match = /^#phase=([a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12})\.([\w-]{43})$/.exec(location.hash)
  history.replaceState(history.state, '', location.pathname)
  if (match) {
    link = { id: match[1]!, secret: match[2]! }
    window.dispatchEvent(new Event('phase-handoff'))
  }
}
export function takeHandoff() {
  const incoming = link
  link = undefined
  return incoming
}

function importKey(raw: string) {
  return crypto.subtle.importKey('raw', decode(raw), 'AES-GCM', false, ['encrypt', 'decrypt'])
}
export async function readTask(key: string, id: string, encrypted: string): Promise<Task> {
  const bytes = decode(encrypted)
  const clear = await crypto.subtle.decrypt({
    name: 'AES-GCM', iv: bytes.slice(0, 12), additionalData: utf8.encode(id + '/snapshot'),
  }, await importKey(key), bytes.slice(12))
  return JSON.parse(new TextDecoder().decode(clear))
}

export async function command(key: string, id: string, data: { id: string; revision: string; kind: Action; text: string }) {
  const iv = crypto.getRandomValues(new Uint8Array(12))
  const cipher = await crypto.subtle.encrypt({
    name: 'AES-GCM', iv, additionalData: utf8.encode(id + '/command'),
  }, await importKey(key), utf8.encode(JSON.stringify(data)))
  return encode(new Uint8Array([...iv, ...new Uint8Array(cipher)]))
}
