import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { authApi } from '@/api/auth'
import { ApiError, authRequired, csrfCookie } from '@/api/client'
import type { Me } from '@/api/types'

// Detail pages already point to a menu item. A few menu items share one site switch.
const moduleKeys: Record<string, string> = {
  experiments: 'research', runs: 'research', bookings: 'equipment',
  consumables: 'inventory', purchases: 'procurement', 'purchase-reviews': 'procurement',
  reimbursements: 'procurement', funds: 'procurement',
}
// A tab can outlive its member's session. Whoever signs in next must not find what was typed before.
function dropDrafts(next?: number) {
  try {
    if (JSON.parse(sessionStorage.getItem(CODEX_DRAFTS) ?? 'null')?.owner === next) return
  } catch { /* unreadable: remove it */ }
  sessionStorage.removeItem(CODEX_DRAFTS)
}
const startPages = [
  'workbench', 'ai', 'reports', 'codex', 'projects', 'experiments', 'meetings', 'equipment',
  'specimens', 'consumables', 'purchases', 'knowledge', 'achievements', 'notifications', 'members',
]

// The `at` of the notice banner closed in this browser (layouts/SiteNotice.vue).
export const NOTICE_CLOSED = 'lab.notice.closed'
// Text typed for a remote Codex conversation and not sent yet (modules/codex/drafts.ts).
export const CODEX_DRAFTS = 'lab.codex.drafts'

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

  function showModule(name: string, page?: string): boolean {
    if (name === 'security') return !!user.value
    if (name === 'agent') return !isSuperuser.value && !!user.value?.modules?.includes(name)
    if (name === 'my-usage') return showModule('ai') || showModule('codex')
    if (name === 'ai-usage') return isSupervisor.value && (showModule('ai') || showModule('codex'))
    if (user.value?.modules && !user.value.modules.includes(moduleKeys[name] ?? name)) return false
    if (name === 'codex') return !!user.value?.codex_enabled
    if (name === 'handoff') return true
    if (name === 'ai') return aiEnabled.value
    return !focused.value || (user.value?.ai_mode === 'ai-reports' &&
      (name === 'reports' || ['experiment-edit', 'run-edit', 'dataset-detail'].includes(page ?? '')))
  }
  const home = computed(() => isSuperuser.value && !user.value?.group ? 'system-storage'
    : startPages.find(name => showModule(name)) ?? 'workbench')
  const searchable = computed(() => !focused.value && startPages.some(name =>
    !['workbench', 'ai', 'codex', 'notifications'].includes(name) && showModule(name)))

  let verifiedToken: string | undefined
  // Django rotates this cookie on login. A sibling tab may have signed in as someone else.
  function verifySession(token = csrfCookie()) {
    if (!user.value || verifiedToken === undefined || token === verifiedToken) return
    void refreshModules()
    throw new ApiError(409, { code: 'session_changed', message: '正在核对登录状态，请稍后重试' })
  }

  let refreshing: Promise<boolean> | undefined
  function refreshModules() {
    return refreshing ??= readModules().finally(() => { refreshing = undefined })
  }

  async function readModules() {
    const current = user.value
    if (!current?.modules) return false
    const token = csrfCookie()
    const stillCurrent = () => user.value === current && token === csrfCookie()
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), 15000)
    try {
      const next = await authApi.me(controller.signal)
      if (!stillCurrent() || !Number.isSafeInteger(next?.id) || !Array.isArray(next.modules)
        || (next.group !== null && !Number.isSafeInteger(next.group?.id))) return false
      if (next.id !== current.id || next.group?.id !== current.group?.id) {
        user.value = null
        authRequired.handler?.('session_changed')
        return false
      }
      verifiedToken = token
      if (current.modules.join() !== next.modules.join() || current.ai_mode !== next.ai_mode) {
        Object.assign(current, { modules: next.modules, ai_mode: next.ai_mode, codex_enabled: next.codex_enabled })
      }
      return true
    } catch (e) {
      // A proxy error or a timeout must not discard a draft.
      if (e instanceof ApiError && e.status === 403 && e.body.code === 'not_authenticated' && stillCurrent()) {
        authRequired.handler?.(e.body.code)
      }
      return false
    } finally {
      clearTimeout(timer)
    }
  }

  // Only the API's signed-out response answers the session question for a guest.
  async function refreshSession() {
    const token = csrfCookie()
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), 15000)
    try {
      const current = await authApi.me(controller.signal)
      if (!current?.id) throw new Error('Invalid session response')
      verifiedToken = token
      user.value = current
      dropDrafts(current.id)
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

  async function login(username: string, password: string, captcha?: string) {
    await authApi.csrf()
    user.value = await authApi.login(username, password, captcha)
    dropDrafts(user.value?.id)
    localStorage.removeItem(NOTICE_CLOSED) // a closed notice shows again after each sign-in
    verifiedToken = csrfCookie()
    loaded.value = true
  }

  async function verifyLogin(code: string) {
    const { recovery_codes_remaining, ...account } = await authApi.verifyLogin(code)
    user.value = account
    dropDrafts(account.id)
    localStorage.removeItem(NOTICE_CLOSED)
    verifiedToken = csrfCookie()
    loaded.value = true
    return recovery_codes_remaining
  }

  async function logout() {
    await authApi.logout()
    dropDrafts()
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
    load, refreshSession, login, verifyLogin, logout, changePassword, aiEnabled, focused, showModule, home, searchable, refreshModules, verifySession,
  }
})
