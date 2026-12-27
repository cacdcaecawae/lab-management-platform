import { api, downloadAttachment } from '@/api/client'
import type { UsagePoint } from '@/api/types'
import type { ModelUse, UsageDay, UsageHour } from '@/components/usageActivity'

type Spend = { calls: number; cost: number | null }
export type Budget = { period: 'month' | 'week'; amount: number }
export type Grant = {
  id: number
  name: string
  active: boolean
  enabled: boolean
  quota: (Budget & { used: number | null; reset: string | null; since?: string }) | null
  reset_window?: { start: string; end: string; used: number }
  reset_pending?: boolean
  revision: string | null
  issued: boolean
  needs_refresh: boolean
  sync_pending: boolean
  first_use?: 'retry' | 'review' | ''
  operator_required: boolean
  missing: boolean
  reset_at: string | null
  suffix?: string
  issued_at?: string | null
  usage: { today: Spend; month: Spend; total: Spend } | null
}
export type Overview = { available: boolean; windows: boolean; mac?: boolean; handoff: boolean; members: Grant[] }
export type MyUsage = {
  models: string[]
  quota: NonNullable<Grant['quota']>
  count: number
  tokens: number
  cost: number | null
  unpriced: number
  trend: { labels: string[]; points: UsagePoint[] } | null
  results: {
    time: string; model: string; ok: boolean
    first: number | null; text: number | null; duration: number
    input: number; output: number; cache_read: number | null; cache_write: number | null; cost: number | null
    effort: string | null; web: boolean; fast: boolean
  }[]
}
export type MyActivity = { to: string; days: UsageDay[]; hours: UsageHour[]; models: ModelUse[] | null; unpriced: number }
const base = '/api/codex/'

export const codex = {
  // Without a day: the last 30.
  usage: (day: string, model: string, page: number, signal: AbortSignal) =>
    api.get<MyUsage>(base + 'usage/', { day, model, page }, signal),
  activity: (signal: AbortSignal) => api.get<MyActivity>(base + 'activity/', {}, signal),
  overview: (signal?: AbortSignal) => api.get<Overview>(base + 'overview/', {}, signal),
  resetBudget: (member: Grant, batch?: string) =>
    api.post<{ synced: boolean }>(base + 'members/' + member.id + '/reset/', {
      revision: member.revision, window: member.reset_window, batch,
    }),
  change: (member: Grant, budget: Budget | null, recover: boolean, batch?: string) =>
    api.patch<{ synced: boolean }>(base + 'members/' + member.id + '/', {
      revision: member.revision, batch, ...(budget ? { quota: budget, recover } : { enabled: false }),
    }),
  issue: (replace: boolean) => api.post<{ key: string }>(base + 'key/', { replace }),
  assistant: (platform: 'mac' | 'windows') => {
    if (platform === 'mac') return downloadAttachment(base + 'assistant/mac/', 'PhaseCodex.zip')
    // Windows filenames cannot contain a colon. Only the public host is a setup hint.
    const { protocol, host } = location
    const hint = protocol === 'https:' && /^[a-z0-9.:\[\]-]{1,190}$/.test(host) ? ` (${host.replaceAll(':', '_')})` : ''
    return downloadAttachment(base + 'assistant/', `PhaseCodex${hint}.exe`)
  },
  revoke: () => api.delete<{ synced: boolean }>(base + 'key/'),
}

export type Device = { id: string; label: string; seen_at: string | null; online: boolean }
const handoffs = base + 'handoffs/'
export const devices = {
  list: (signal: AbortSignal) => api.get<Device[]>(handoffs, {}, signal),
  authorize: (challenge: string, label: string, owner: number) => api.post<{ id: string }>(handoffs, { challenge, label, owner }),
  rename: (id: string, label: string) => api.patch<Device>(handoffs + id + '/', { label }),
  revoke: (id: string) => api.delete(handoffs + id + '/'),
  connect: (id: string, signal: AbortSignal) => api.post<{ ticket: string; key: string }>(handoffs + id + '/connect/', {}, signal),
}
