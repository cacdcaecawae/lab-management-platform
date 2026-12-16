import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { authApi } from '@/api/auth'
import { ApiError } from '@/api/client'
import type { Me } from '@/api/types'

export const useAuthStore = defineStore('auth', () => {
  const user = ref<Me | null>(null)
  const loaded = ref(false)
  const unavailable = ref(false)
  // What each may see and do (backend core/permissions.py): the base role and the two tags.
  const isAdvisor = computed(() => user.value?.role === 'advisor') // the group's research records and their review
  const isApprover = computed(() => user.value?.is_approver ?? false) // final purchase reviews, the 管理员 tag
  const isSupervisor = computed(() => user.value?.is_supervisor ?? false) // advisor or manager
  // Managers (not advisors) maintain equipment and consumables.
  const isManager = computed(() => user.value?.is_manager ?? false)
  const isFinance = computed(() => isManager.value || isApprover.value) // the group's purchases and reimbursements
  const isSuperuser = computed(() => user.value?.is_superuser ?? false)
  const aiEnabled = computed(() => !!user.value?.ai_mode && user.value.ai_mode !== 'off')
  const focused = computed(() => ['ai', 'ai-reports'].includes(user.value?.ai_mode ?? ''))

  function showModule(name: string, page?: string) {
    if (name === 'codex') return !!(user.value && 'codex_enabled' in user.value && user.value.codex_enabled)
    if (name === 'ai' || name === 'ai-usage') return aiEnabled.value && (name === 'ai' || isAdvisor.value)
    return !focused.value || (user.value?.ai_mode === 'ai-reports' &&
      (name === 'reports' || ['experiment-edit', 'run-edit', 'dataset-detail'].includes(page ?? '')))
  }

  // Only the API's signed-out response answers the session question for a guest.
  async function refreshSession() {
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), 15000)
    try {
      const current = await authApi.me(controller.signal)
      if (!current?.id) throw new Error('Invalid session response')
      user.value = current
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 403 && e.body.code === 'not_authenticated')) throw e
      user.value = null
    } finally {
      clearTimeout(timer)
    }
  }

  async function load() {
    if (loaded.value) return
    try {
      await refreshSession()
      loaded.value = true
      unavailable.value = false
    } catch {
      unavailable.value = true
    }
  }

  async function login(username: string, password: string) {
    await authApi.csrf()
    user.value = await authApi.login(username, password)
    loaded.value = true
  }

  async function logout() {
    await authApi.logout()
    user.value = null
  }

  async function changePassword(oldPassword: string, newPassword: string) {
    const current = user.value
    await authApi.changePassword(oldPassword, newPassword)
    // A 204 confirms the server cleared the flag and kept this session signed in.
    if (current) current.must_change_password = false
  }

  return {
    user, loaded, unavailable, isAdvisor, isApprover, isSupervisor, isManager, isFinance, isSuperuser,
    load, refreshSession, login, logout, changePassword, aiEnabled, focused, showModule,
  }
})
