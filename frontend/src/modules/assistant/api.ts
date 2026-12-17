import type { AIHealth } from '@/utils/aiStatus'
import { api, checkedFetch, csrfToken, downloadAttachment, type Page } from '@/api/client'

export interface Usage {
  requests: number
  completed: number
}
export type WebUsage = { month: string; members: Member[]; daily: { day: number; requests: number }[] }
export interface Member {
  id: number | null
  name: string
  active: boolean
  enabled: boolean
  monthly_requests: number
  usage: Usage | null
}
export interface Attachment {
  id: number
  name: string
  size: number
  pages: number
  truncated: boolean
}
export interface Overview {
  unified?: boolean
  configured: boolean
  enabled: boolean
  monthly_requests: number
  usage: Usage | null
  models: string[]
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
const modelSettings = base + 'management/models/'
export type ModelSettings = { models: string[]; selected: string[]; revision: number }
export const fileUrl = (id: number) => base + 'files/' + id + '/'
export const previewUrl = (file: Attachment, page = 1) =>
  file.pages ? fileUrl(file.id) + 'pages/' + page + '/' : fileUrl(file.id)
export const isImage = (file: Attachment) => /\.(jpe?g|png)$/i.test(file.name)

export const assistant = {
  health: () => api.get<AIHealth>(base + 'management/health/'),
  models: () => api.get<ModelSettings>(modelSettings),
  saveModels: (revision: number, selected: string[]) => api.put<ModelSettings>(modelSettings, { revision, selected }),
  word: (id: number) => downloadAttachment(base + 'turns/' + id + '/word/', '回答.docx'),
  download: (file: Attachment) => downloadAttachment(fileUrl(file.id) + '?download=1', file.name),
  overview: () => api.get<Overview>(base + 'overview/'),
  usage: (month: string, signal?: AbortSignal) => api.get<WebUsage>(base + 'usage/', { month }, signal),
  change: (member: Member, enabled: boolean, monthly_requests: number) => {
    const fields: Partial<Member> = {}
    if (enabled !== member.enabled) fields.enabled = enabled
    if (monthly_requests !== member.monthly_requests) fields.monthly_requests = monthly_requests
    if (Object.keys(fields).length) return api.patch(base + 'members/' + member.id + '/', fields)
  },
  history: (page: number) => api.get<Page<Chat>>(base + 'conversations/', { page }),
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
