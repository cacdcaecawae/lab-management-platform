import { api, downloadAttachment } from '@/api/client'

type Spend = { calls: number; cost: number | null }
export type Budget = { period: 'month' | 'week'; amount: number }
export type Grant = {
  id: number
  name: string
  active: boolean
  enabled: boolean
  legacy?: boolean
  quota: (Budget & { used: number | null; reset: string | null }) | null
  revision: string | null
  issued: boolean
  needs_refresh: boolean
  sync_pending: boolean
  operator_required: boolean
  missing: boolean
  reset_at: string | null
  suffix?: string
  setup_pending?: boolean
  issued_at?: string | null
  usage: { today: Spend; month: Spend; total: Spend } | null
}
export type Overview = { models: string[]; available: boolean; windows: boolean; handoff: boolean; members: Grant[]; unified?: boolean }
export type Device = {
  id: string; label: string; paired: boolean; online: boolean; expires_at: string; snapshot: string; version: string
}
const base = '/api/codex/'
export const handoffs = base + 'handoffs/'

export const codex = {
  overview: (signal?: AbortSignal) => api.get<Overview>(base + 'overview/', {}, signal),
  change: (member: Grant, budget: Budget | null, recover: boolean, unified: boolean, batch?: string) =>
    api.patch<{ synced: boolean }>(base + 'members/' + member.id + '/', {
      revision: member.revision, unified, batch, ...(budget ? { quota: budget, recover } : { enabled: false }),
    }),
  issue: (replace: boolean, replace_setup: boolean) => api.post<{ key: string }>(base + 'key/', { replace, replace_setup }),
  setup: (replace: boolean, replace_setup: boolean) =>
    downloadAttachment(base + 'setup/', 'Phase-Codex.zip', undefined, { replace, replace_setup }),
  cancelSetup: () => api.delete<void>(base + 'setup/'),
  revoke: () => api.delete<{ synced: boolean }>(base + 'key/'),
  devices: (device: string, since: string, signal: AbortSignal) => api.get<Device[]>(handoffs, { device, since }, signal),
  pair: (label: string) => api.post<{ id: string; ticket: string; expires_at: string }>(handoffs, { label }),
  send: (id: string, command: string, signal: AbortSignal) => api.post(handoffs + id + '/', { command }, signal),
  disconnect: (id: string) => api.delete(handoffs + id + '/'),
}
