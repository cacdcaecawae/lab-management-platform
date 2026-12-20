import type { AIHealth } from '@/utils/aiStatus'
import type { UsagePeriod, UsagePoint } from '@/api/types'
import { api, ApiError, checkedFetch, csrfToken, downloadAttachment, type Page } from '@/api/client'

export interface Usage {
  requests: number
  completed: number
}
export type GatewayModel = { id: string; name: string; efforts: string[] }
export interface Attachment {
  id: number
  name: string
  size: number
  pages: number
  truncated: boolean
}
export interface Overview {
  configured: boolean
  enabled: boolean
  first_use?: 'retry' | 'review' | ''
  usage: Usage | null
  models: GatewayModel[]
  catalogError?: boolean
  documents: boolean
  search: boolean
  history_days: number
  drafts: Attachment[]
}
export type Chat = { id: number; title: string; updated_at: string }
export type Source = { title: string; url: string }
export type State = 'running' | 'stopping' | 'done' | 'failed' | 'interrupted'
export type Turn = {
  id: number
  model: string
  question: string
  effort: string
  answer: string
  files: Attachment[]
  state: State
  sources: Source[]
}
export type Question = {
  request_id: string
  conversation_id?: number
  last_turn_id?: number
  model: string
  effort: string
  files: number[]
  question: string
}
type Frame = { conversation: Chat; turn: Turn } | { delta: string } | {
  state: State; error: string; sources: Source[]
}

const base = '/api/ai/'
export type Reading = { used: number; reset: string | null; elapsed: number | null; blocked: boolean }
export type PoolAccount = {
  plan: string; state: 'ready' | 'unknown' | 'stale' | 'off' | 'spent'
  short: Reading | null; week: Reading | null; read_at: string | null
}
export type Dashboard = {
  as_of: string
  incomplete: boolean
  spend: Record<'today' | 'month' | 'total', { calls: number; cost: number | null; unpriced: number } | null>
  trend: {
    labels: string[]
    members: (UsagePoint & { id: number; name: string; unpriced: number; points: UsagePoint[] | null })[]
    models: (UsagePoint & { model: string })[] | null
  } | null
  accounts: PoolAccount[] | null
}
export const fileUrl = (id: number) => base + 'files/' + id + '/'
export const previewUrl = (file: Attachment, page = 1) =>
  file.pages ? fileUrl(file.id) + 'pages/' + page + '/' : fileUrl(file.id)
export const isImage = (file: Attachment) => /\.(jpe?g|png)$/i.test(file.name)
// Usage pages name a model as the chat does: its name in the reader's own catalog, else the id without the
// provider, and the full id where two models would read the same.
// Reasoning effort as the chat's model picker names it; Codex's own levels (persistent) included.
export const effortNames: Record<string, string> = {
  none: 'None', minimal: 'Minimal', low: 'Low', medium: 'Medium', high: 'High', xhigh: 'Extra High', max: 'Max',
  persistent: 'Persistent',
}
export const modelNames = () => assistant.catalog({ existing_only: true }).then(
  list => new Map(list.map(m => [m.id, m.name])), () => new Map<string, string>())
export function modelLabel(id: string, names: Map<string, string>, shown: string[]) {
  const label = (m: string) => names.get(m) ?? m.slice(m.indexOf('/') + 1)
  return shown.some(m => m !== id && label(m) === label(id)) ? id : label(id)
}

// The two usage pages can see different catalogs. Neither display name nor rank identifies a series.
export function modelColor(id: string) {
  let index = 0
  for (const ch of id) index = (31 * index + ch.charCodeAt(0)) % 8
  return 'var(--lab-chart-' + (index + 1) + ')'
}

export const assistant = {
  health: () => api.get<AIHealth>(base + 'management/health/'),
  catalog: (options: { existing_only?: true } = {}) => api.post<GatewayModel[]>(base + 'catalog/', options),
  dashboard: (period: UsagePeriod, signal: AbortSignal) =>
    api.get<Dashboard>('/api/codex/dashboard/', { period }, signal),
  word: (id: number) => downloadAttachment(base + 'turns/' + id + '/word/', '回答.docx'),
  download: (file: Attachment) => downloadAttachment(fileUrl(file.id) + '?download=1', file.name),
  async overview(cached?: GatewayModel[]): Promise<Overview> {
    const info = await api.get<Omit<Overview, 'models'>>(base + 'overview/')
    const retry = info.first_use === 'retry'
    if ((!info.enabled && !retry) || !info.configured) return { ...info, models: [] }
    try {
      const models = !retry && cached ? cached : await assistant.catalog()
      return { ...info, models, enabled: true, first_use: '' }
    } catch (e) {
      if (e instanceof ApiError && ['first_use_pending', 'first_use_review'].includes(e.body.code))
        return { ...info, models: [], enabled: false, first_use: e.body.code === 'first_use_review' ? 'review' : 'retry' }
      // Reading conversations and drafts does not depend on the gateway.
      return { ...info, models: [], catalogError: true }
    }
  },
  history: (page: number, search = '') => api.get<Page<Chat>>(base + 'conversations/', { page, search }),
  open: (id: number) => api.get<Chat & { turns: Turn[] }>(base + 'conversations/' + id + '/'),
  remove: (id: number) => api.delete(base + 'conversations/' + id + '/'),
  upload: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return api.post<Attachment>(base + 'files/', form)
  },
  discard: (id: number) => api.delete(fileUrl(id)),
  stop: (id: number) => api.post<{ stopped: boolean }>(base + 'turns/' + id + '/stop/', {}),
  text: (id: number) => api.get<{ text: string }>(fileUrl(id), { text: 1 }),
  async send(body: Question, signal: AbortSignal, receive: (part: Frame) => void) {
    const result = await checkedFetch(base + 'send/', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() },
      body: JSON.stringify(body),
      signal,
    })
    if (!result.body) throw new Error('未收到回答')
    const reader = result.body.pipeThrough(new TextDecoderStream()).getReader()
    let buffer = ''
    let finished = false
    try {
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        const lines = (buffer + value).split('\n')
        buffer = lines.pop()!
        for (const line of lines) {
          if (!line) continue
          const frame: Frame = JSON.parse(line)
          if ('state' in frame) finished = true
          receive(frame)
        }
      }
      if (!finished) throw new Error('连接中断，请查看历史对话')
    } finally {
      reader.releaseLock()
    }
  },
}
