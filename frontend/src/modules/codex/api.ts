import { api, downloadAttachment } from '@/api/client'

type Spend = { calls: number; tokens: number }
export type Grant = {
  id: number
  name: string
  active: boolean
  monthly_tokens: number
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
export type Overview = { models: string[]; available: boolean; windows: boolean; handoff: boolean; members: Grant[] }
export type Device = {
  id: string; label: string; paired: boolean; online: boolean; expires_at: string; snapshot: string; version: string
}
const base = '/api/codex/'
export const handoffs = base + 'handoffs/'

export const codex = {
  overview: () => api.get<Overview>(base + 'overview/'),
  change: (id: number, monthly_tokens: number, recover: boolean) =>
    api.patch<{ synced: boolean }>(base + 'members/' + id + '/', { monthly_tokens, recover }),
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
