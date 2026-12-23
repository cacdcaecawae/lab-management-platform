import type { TwoFactorProof } from '@/api/auth'
import { api, type Page } from '@/api/client'
import type { AIHealth, Probe } from '@/utils/aiStatus'
import { opsStatusApi } from '@/api/opsStatus'
import type {
  Account,
  AccountCreate,
  AccountUpdate,
  HistoryEntry,
  ListQuery,
  MailSettings,
  MailSettingsWrite,
  SiteNotice,
  SystemGroup,
  SystemGroupWrite,
} from '@/api/types'

export type ModuleSelection = { revision: number; enabled: string[] | null }
export type ModulePanel = ModuleSelection & {
  compact_default: boolean
  defaults: string[]
  modules: { key: string; label: string; configured: boolean }[]
}

export type GatewayOptions = {
  url: string
  groups: string[]
  search: boolean
  handoff_groups: string[]
  pool: string
}
export type FirstUseHold = {
  id: number
  member: string
  group: string
  label: string
  stage: 'create' | 'limit' | 'key'
  revision: string
}
export type AIService = ModuleSelection & {
  options: GatewayOptions & { models: string[]; monitor_model: string; interval: number }
  managed: boolean
  local_url: string
  has_web_key: boolean
  has_admin_key: boolean
  groups: { id: string; name: string }[]
  documents: boolean
  intervals: number[]
}
export type GatewayWrite = GatewayOptions & { sync_catalog?: boolean; revision: number; web_key: string | null; admin_key: string | null }
type Catalog = {
  models: string[]
  pools: { id: string; name: string }[]
  status: string
  latency_ms: number | null
}
export type GatewayChecks = { web: Catalog; admin: Catalog }
type ProbeRequest = { revision: number; model: string; confirm: boolean }
export type ModelCheck = {
  id: number; account: string; model: string; started_at: string; answered: number
  status: 'running' | 'done' | 'failed'; error: string; verdict: '' | 'same' | 'diff' | 'unsure'; top: [string, number][]
}
export type CheckAccount = { id: string; name: string; on: boolean; models: string[] }
// library is the date of the ModelTrace version in use, null until one is ready. accounts is null when the gateway gives none.
export type ModelCheckPanel = {
  configured: boolean; revision?: number; library?: string | null; accounts?: CheckAccount[] | null; checks?: ModelCheck[]
}
const ai = '/api/system/ai/'
const probes = ai + 'probes/'
const modelChecks = ai + 'model-checks/'

export type EventResult = 'applied' | 'pending' | 'conflict' | 'failed'
export type AdminEvent = {
  id: number; at: string; actor: string; actor_id: number; target: string; target_id: number | null
  group: string; group_id: number | null; action: string; outcome: EventResult; batch: string
  changes: { field: string; old: string | number | null; new: string | number | null }[]
  totals?: Partial<Record<EventResult, number>>
  batch_label?: string
}
export type EventPage = Page<AdminEvent> & {
  groups: { id: number; name: string }[]; actions: Record<string, string>; outcomes: Record<EventResult, string>
}

export const systemApi = {
  events: (q: ListQuery) => api.get<EventPage>('/api/system/events/', q),
  ai: () => api.get<AIService>(ai),
  firstUseHolds: () => api.get<FirstUseHold[]>(ai + 'first-use/'),
  confirmFirstUse: ({ id, revision }: FirstUseHold) =>
    api.post<{ ok: true }>(ai + `first-use/${id}/`, { revision, confirmed: true }),
  checkAI: (body: GatewayWrite) => api.post<GatewayChecks>(ai + 'check/', body),
  saveAI: (body: GatewayWrite) => api.put<AIService>(ai, body),
  health: () => api.get<AIHealth>(probes),
  probe: (body: ProbeRequest) => api.post<Probe>(probes, body),
  schedule: (body: ProbeRequest & { interval: number }) => api.put<AIService>(probes, body),
  modelChecks: () => api.get<ModelCheckPanel>(modelChecks),
  modelCheckProgress: () => api.get<{ checks: ModelCheck[] }>(modelChecks, { checks: 1 }),
  startModelCheck: (body: ProbeRequest & { account: string }) => api.post<{ checks: ModelCheck[] }>(modelChecks, body),
  modules: () => api.get<ModulePanel>('/api/system/modules/'),
  saveModules: (body: ModuleSelection) => api.put<ModulePanel>('/api/system/modules/', body),
  ...opsStatusApi, // storage, version: the sidebar asks for them too
  mail: () => api.get<MailSettings>('/api/system/mail/'),
  saveMail: (body: MailSettingsWrite) => api.put<MailSettings>('/api/system/mail/', body),
  mailHistory: () => api.get<HistoryEntry[]>('/api/system/mail/history/'),
  testMail: (to: string) => api.post<{ to: string }>('/api/system/mail/test/', { to }),
  notice: () => api.get<SiteNotice>('/api/system/notice/'),
  saveNotice: (body: { text: string; detail: string }) => api.put<SiteNotice>('/api/system/notice/', body),
  update: (target: string) => api.post<{ target: string; requested_at: number }>('/api/system/update/', { target }),
  groups: (q?: ListQuery) => api.get<Page<SystemGroup>>('/api/system/groups/', q),
  createGroup: (body: SystemGroupWrite) => api.post<SystemGroup>('/api/system/groups/', body),
  updateGroup: (id: number, body: SystemGroupWrite) => api.patch<SystemGroup>(`/api/system/groups/${id}/`, body),
  accounts: (q?: ListQuery) => api.get<Page<Account>>('/api/system/accounts/', q),
  createAccount: (body: AccountCreate) => api.post<Account>('/api/system/accounts/', body),
  updateAccount: (id: number, body: AccountUpdate) => api.patch<Account>(`/api/system/accounts/${id}/`, body),
  resetPassword: (id: number, password: string) => api.post<void>(`/api/system/accounts/${id}/reset-password/`, { password }),
  disableTwoFactor: (id: number, body: TwoFactorProof) =>
    api.post<void>(`/api/system/accounts/${id}/disable-two-factor/`, body),
}
