import { api } from './client'
import type { ModelUse, UsageDay, UsageHour } from '@/components/usageActivity'

type Spend = { calls: number; cost: number | null }
export type Budget = { period: 'month' | 'week'; amount: number }
export type Grant = {
  id: number
  name: string
  group_id?: string
  group_open?: boolean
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

export type Reading = { used: number; reset: string | null; elapsed: number | null; blocked: boolean }
export type PoolAccount = {
  plan: string; state: 'ready' | 'unknown' | 'stale' | 'off' | 'spent'
  short: Reading | null; week: Reading | null; read_at: string | null
}
export type Dashboard = {
  as_of: string
  incomplete: boolean
  to: string | null
  members: {
    group_id?: string
    id: number; name: string; quota: { period: 'month' | 'week'; amount: number; used: number | null } | null
    days: UsageDay[]; hours: UsageHour[]; models: ModelUse[] | null; unpriced: number
  }[] | null
  accounts: PoolAccount[] | null
}

const base = '/api/codex/'
const memberUrl = (member: Grant) =>
  (member.group_id ? '/api/system/ai/groups/' + member.group_id + '/' : base) + 'members/' + member.id + '/'

export const aiUsage = {
  dashboard: (signal: AbortSignal, siteWide = false) =>
    api.get<Dashboard>(siteWide ? '/api/system/ai/dashboard/' : '/api/codex/dashboard/', {}, signal),
  overview: (signal?: AbortSignal, siteWide = false) =>
    api.get<Overview>(siteWide ? '/api/system/ai/overview/' : base + 'overview/', {}, signal),
  resetBudget: (member: Grant, batch?: string) =>
    api.post<{ synced: boolean }>(memberUrl(member) + 'reset/', {
      revision: member.revision, window: member.reset_window, batch,
    }),
  change: (member: Grant, budget: Budget | null, recover: boolean, batch?: string) =>
    api.patch<{ synced: boolean }>(memberUrl(member), {
      revision: member.revision, batch, ...(budget ? { quota: budget, recover } : { enabled: false }),
    }),
}
