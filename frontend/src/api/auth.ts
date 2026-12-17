import { api } from './client'
import type { Me, MeUpdate, Registration } from './types'

export const authApi = {
  csrf: () => api.get<void>('/api/auth/csrf/'),
  login: (username: string, password: string) => api.post<Me>('/api/auth/login/', { username, password }),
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
}
