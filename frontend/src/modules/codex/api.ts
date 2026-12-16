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
export type Overview = { models: string[]; available: boolean; windows: boolean; members: Grant[] }
const base = '/api/codex/'

export const codex = {
  overview: () => api.get<Overview>(base + 'overview/'),
  change: (id: number, monthly_tokens: number, recover: boolean) =>
    api.patch<{ synced: boolean }>(base + 'members/' + id + '/', { monthly_tokens, recover }),
  issue: (replace: boolean, replace_setup: boolean) => api.post<{ key: string }>(base + 'key/', { replace, replace_setup }),
  setup: (replace: boolean, replace_setup: boolean) =>
    downloadAttachment(base + 'setup/', 'Phase-Codex.zip', undefined, { replace, replace_setup }),
  cancelSetup: () => api.delete<void>(base + 'setup/'),
  revoke: () => api.delete<{ synced: boolean }>(base + 'key/'),
}
