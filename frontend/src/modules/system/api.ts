import { api, type Page } from '@/api/client'
import { opsStatusApi } from '@/api/opsStatus'
import type {
  Account,
  AccountCreate,
  AccountUpdate,
  HistoryEntry,
  ListQuery,
  MailSettings,
  MailSettingsWrite,
  SystemGroup,
  SystemGroupWrite,
} from '@/api/types'

export type ModuleSelection = { revision: number; enabled: string[] | null }
export type ModulePanel = ModuleSelection & {
  compact_default: boolean
  defaults: string[]
  modules: { key: string; label: string; configured: boolean }[]
}

export const systemApi = {
  modules: () => api.get<ModulePanel>('/api/system/modules/'),
  saveModules: (body: ModuleSelection) => api.put<ModulePanel>('/api/system/modules/', body),
  ...opsStatusApi, // storage, version: the sidebar asks for them too
  mail: () => api.get<MailSettings>('/api/system/mail/'),
  saveMail: (body: MailSettingsWrite) => api.put<MailSettings>('/api/system/mail/', body),
  mailHistory: () => api.get<HistoryEntry[]>('/api/system/mail/history/'),
  testMail: (to: string) => api.post<{ to: string }>('/api/system/mail/test/', { to }),
  update: (target: string) => api.post<{ target: string; requested_at: number }>('/api/system/update/', { target }),
  groups: (q?: ListQuery) => api.get<Page<SystemGroup>>('/api/system/groups/', q),
  createGroup: (body: SystemGroupWrite) => api.post<SystemGroup>('/api/system/groups/', body),
  updateGroup: (id: number, body: SystemGroupWrite) => api.patch<SystemGroup>(`/api/system/groups/${id}/`, body),
  accounts: (q?: ListQuery) => api.get<Page<Account>>('/api/system/accounts/', q),
  createAccount: (body: AccountCreate) => api.post<Account>('/api/system/accounts/', body),
  updateAccount: (id: number, body: AccountUpdate) => api.patch<Account>(`/api/system/accounts/${id}/`, body),
  resetPassword: (id: number, password: string) => api.post<void>(`/api/system/accounts/${id}/reset-password/`, { password }),
}
