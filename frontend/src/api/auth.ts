import { api } from './client'
import type { Me, MeUpdate, Registration } from './types'

export interface WebDevice {
  id: string
  name: string
  signed_in_at: string | null
  current: boolean
  active: boolean
  trusted_until: string | null
}

export interface AccountSecurity {
  email: string
  verified: boolean
  mail_enabled: boolean
  device_verification: boolean
  alerts: boolean
  devices: WebDevice[]
  audit_enabled: boolean
  history: { at: string; ip: string | null; outcome: 'success' | 'failed' }[]
}

export type EmailStep = 'start' | 'old' | 'new'

export const authApi = {
  csrf: () => api.get<void>('/api/auth/csrf/'),
  login: (username: string, password: string, captcha?: string) => api.post<Me>('/api/auth/login/', { username, password, captcha }),
  verifyBrowser: (code: string, remember: boolean) => api.post<Me>('/api/auth/login/verify/', { code, remember }),
  security: () => api.get<AccountSecurity>('/api/auth/security/'),
  revoke: (device?: string) => api.post<void>('/api/auth/security/logout/', device ? { device } : { all_others: true }),
  forgetBrowser: () => api.post<void>('/api/auth/security/logout/', { forget_current: true }),
  emailStep: (body: { step: EmailStep; email: string; password?: string; code?: string }) =>
    api.post<{ step: 'old' | 'new' } | void>('/api/auth/security/email/', body),
  recoverEmail: (body: { username: string; password: string; email: string; code: string }) =>
    api.post<void>('/api/auth/security/recover/', body),
  logout: () => api.post<void>('/api/auth/logout/'),
  me: (signal?: AbortSignal) => api.get<Me>('/api/auth/me/', undefined, signal),
  updateMe: (body: MeUpdate) => api.patch<Me>('/api/auth/me/', body),
  uploadAvatar: (picture: Blob) => {
    const form = new FormData()
    form.append('file', picture, 'avatar.jpg')
    return api.post<Me>('/api/auth/me/avatar/', form)
  },
  changePassword: (old_password: string, new_password: string) =>
    api.post<void>('/api/auth/password/', { old_password, new_password }),
  register: (body: Registration) => api.post<void>('/api/auth/register/', body),
  // What the registration page needs before its form: whether the address is checked with a mailed code.
  registration: () => api.get<{ verify_email: boolean; open?: boolean }>('/api/auth/register/'),
  emailCode: (body: { code: string; email: string }) => api.post<void>('/api/auth/register/email-code/', body),
  // A forgotten password, reset with a code mailed to the account's own address (only while the site's mail is on).
  forgotPassword: () => api.get<{ available: boolean }>('/api/auth/password/forgot/'),
  resetCode: (body: { username: string; email: string }) => api.post<void>('/api/auth/password/forgot/', body),
  resetPassword: (body: { username: string; email: string; email_code: string; password: string }) =>
    api.post<void>('/api/auth/password/reset/', body),
}
