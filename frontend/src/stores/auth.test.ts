import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { authApi } from '@/api/auth'
import type { Me } from '@/api/types'
import { CODEX_DRAFTS, useAuthStore } from './auth'

beforeEach(() => setActivePinia(createPinia()))
afterEach(() => {
  vi.restoreAllMocks()
  sessionStorage.clear()
})

it('removes unsent Codex text on logout and for another member, not when the same one signs in again', async () => {
  const store = (owner: number) => sessionStorage.setItem(CODEX_DRAFTS, JSON.stringify({ owner, drafts: [['pc/t', '未发送', '']] }))
  const kept = () => sessionStorage.getItem(CODEX_DRAFTS) !== null
  vi.spyOn(authApi, 'csrf').mockResolvedValue(undefined as never)
  vi.spyOn(authApi, 'logout').mockResolvedValue(undefined as never)
  const login = vi.spyOn(authApi, 'login').mockResolvedValue({ id: 9 } as Me)
  const auth = useAuthStore()
  store(9)
  auth.user = null // the session expired
  await auth.login('a', 'b')
  expect(kept()).toBe(true)
  await auth.logout()
  expect(kept()).toBe(false)
  store(9)
  login.mockResolvedValue({ id: 10 } as Me)
  await auth.login('c', 'd')
  expect(kept()).toBe(false)
  sessionStorage.setItem(CODEX_DRAFTS, 'broken')
  await auth.login('c', 'd')
  expect(kept()).toBe(false)
})
