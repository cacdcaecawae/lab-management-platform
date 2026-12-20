import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import type { Me } from '@/api/types'
import { router } from './index'
import { postAuthTarget } from './post-auth'
import { api, ApiError, authRequired } from '@/api/client'
import { openedTabs } from '@/layouts/nav'
import { useAuthStore } from '@/stores/auth'

const me = vi.hoisted(() => vi.fn())
vi.mock('@/api/auth', () => ({ authApi: { me } }))

const ops: Me = {
  id: 1, username: 'ops', name: '', role: 'student', is_manager: false,
  is_approver: false,
  is_supervisor: false, is_superuser: true, group: null,
  email: '', phone: '', wechat: '', research_direction: '', identity: '', enrollment_year: null, must_change_password: true, avatar_url: null,
}

// A detail URL typed or pasted must open its page: navigating by name does not check the :id pattern, a full load does.
it('resolves every detail URL by path', () => {
  const details = router.getRoutes().filter((r) => r.path.includes(':id'))
  expect(details.length).toBeGreaterThan(5)
  for (const r of details) {
    const path = r.path.replace(/:id\([^)]*\)/, '7')
    expect(router.resolve(path).name, path).toBe(r.name)
  }
})

describe('route guard', () => {
  beforeEach(() => {
    setActivePinia(createPinia()) // a fresh auth store: the next navigation loads the user from the mock
  })

  it('takes a new ops account (no group, initial password) to the password page', async () => {
    me.mockResolvedValue(ops)
    await router.push('/')
    expect(router.currentRoute.value.name).toBe('password')
  })

  it('takes the ops account to 存储与备份 once the password is changed', async () => {
    me.mockResolvedValue({ ...ops, must_change_password: false })
    await router.push('/')
    expect(router.currentRoute.value.name).toBe('system-storage')
  })

  const student: Me = {
    ...ops, id: 2, username: 'student', is_superuser: false, group: { id: 1, name: '测试课题组' },
    must_change_password: false,
  }

  it('uses only selected modules, including direct detail links and shared menu entries', async () => {
    me.mockResolvedValue({ ...student, modules: ['reports'] })
    for (const path of ['/projects', '/experiments/42', '/reports', '/system/modules', '/']) {
      await router.push(path)
      expect(router.currentRoute.value.name).toBe('reports')
    }
    await router.push('/reports/new')
    expect(router.currentRoute.value.name).toBe('report-new')
    const auth = useAuthStore()
    auth.user = { ...student, is_manager: true, modules: ['inventory', 'procurement'] }
    expect(auth.home).toBe('consumables')
    await router.push('/labels?type=specimen')
    expect(router.currentRoute.value.name).toBe('consumables')
    await router.push('/labels?type=consumable')
    expect(router.currentRoute.value.name).toBe('labels')
    await router.push('/purchases/2')
    expect(router.currentRoute.value.name).toBe('purchase-detail')
    auth.user = { ...student, modules: [] }
    await router.push('/ai')
    expect(router.currentRoute.value.name).toBe('workbench')
    expect(auth.showModule('workbench')).toBe(false)
    expect(auth.searchable).toBe(false)
  })

  it('refreshes the current member’s modules without changing roles', async () => {
    const auth = useAuthStore()
    auth.user = { ...student, modules: ['reports'] }
    me.mockResolvedValueOnce({ ...student, role: 'advisor', modules: ['ai'], ai_mode: 'ai' })
    await auth.refreshModules()
    expect(auth.home).toBe('ai')
    expect(auth.showModule('ai-usage')).toBe(false)
    expect(auth.showModule('reports')).toBe(false)
  })

  it.each([{ ...student, id: 3 }, { ...student, group: { id: 2 } }, ops])(
    'clears the old page and tabs on a confirmed member or group change %#', async next => {
      const auth = useAuthStore()
      auth.user = { ...student, modules: ['reports'] }
      openedTabs().push({ path: '/reports', full: '/reports', title: '周报' })
      const replace = vi.fn()
      vi.stubGlobal('location', { replace })
      try {
        me.mockResolvedValueOnce({ ...next, modules: [] })
        expect(await auth.refreshModules()).toBe(false)
        expect(auth.user).toBeNull()
        expect(openedTabs()).toEqual([])
        expect(replace).toHaveBeenCalledWith('/login')
      } finally {
        vi.unstubAllGlobals()
      }
    },
  )

  it('holds requests until the same identity is verified and never retries a write by itself', async () => {
    const auth = useAuthStore()
    const member = { ...student, modules: ['ai'] }
    const send = vi.fn().mockResolvedValue(new Response(null, { status: 204 }))
    vi.stubGlobal('fetch', send)
    try {
      document.cookie = 'csrftoken=first; path=/'
      me.mockResolvedValueOnce(member).mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce(member)
      await auth.load()
      document.cookie = 'csrftoken=second; path=/'
      await expect(api.post('/api/ai/send/', {})).rejects.toMatchObject({ status: 409 })
      expect(auth.user?.id).toBe(student.id)
      await expect(api.get('/api/ai/overview/')).rejects.toMatchObject({ status: 409 })
      expect(send).not.toHaveBeenCalled()
      await api.post('/api/ai/send/', {})
      expect(send).toHaveBeenCalledOnce()
      expect(send.mock.calls[0]![1].headers['X-CSRFToken']).toBe('second')
    } finally {
      document.cookie = 'csrftoken=; Max-Age=0; path=/'
      vi.unstubAllGlobals()
    }
  })

  it('ignores a refresh that predates another login in this tab', async () => {
    const auth = useAuthStore()
    auth.user = { ...student, modules: ['reports'] }
    me.mockResolvedValueOnce({ ...student, id: 3, modules: ['ai'] })
    const old = auth.refreshModules()
    auth.user = { ...student, id: 4, modules: ['projects'] }
    expect(await old).toBe(false)
    expect(auth.home).toBe('projects')
  })

  it('ignores invalid checks but accepts an explicit sign-out while checking the session', async () => {
    const auth = useAuthStore()
    auth.loaded = true
    auth.user = { ...student, modules: ['reports'] }
    me.mockResolvedValueOnce({ id: 'invalid', modules: [], group: null })
      .mockRejectedValueOnce(new ApiError(403, { code: 'http_403', message: '' }))
      .mockRejectedValueOnce(new ApiError(403, { code: 'not_authenticated', message: '' }))
    await auth.refreshModules()
    await auth.refreshModules()
    expect(auth.user?.id).toBe(student.id)
    await auth.refreshModules()
    expect(auth.user).toBeNull()
    await vi.waitFor(() => expect(router.currentRoute.value.name).toBe('login'))
  })

  it('distinguishes inherited compact menus from an explicit site closure with the same two entries', async () => {
    me.mockResolvedValue({ ...student, ai_mode: 'ai-reports', modules: ['ai', 'research', 'reports', 'workbench'] })
    await router.push('/experiments/9')
    expect(router.currentRoute.value.name).toBe('experiment-edit')
    const auth = useAuthStore()
    expect(auth.home).toBe('ai')
    expect(auth.showModule('experiments')).toBe(false)
    auth.user!.modules = ['ai', 'reports']
    await router.push('/experiments/10')
    expect(router.currentRoute.value.name).toBe('ai')
    await router.push('/reports')
    expect(router.currentRoute.value.name).toBe('reports')
  })

  it('opens personal usage from either unified entry without granting AI management', async () => {
    me.mockResolvedValue({ ...student, ai_mode: 'ai', modules: ['ai'] })
    await router.push('/ai/mine')
    expect(router.currentRoute.value.name).toBe('my-usage')
    const auth = useAuthStore()
    expect(auth.showModule('ai-usage')).toBe(false)
    Object.assign(auth.user!, { modules: ['codex'], codex_enabled: true })
    expect(auth.showModule('my-usage')).toBe(true)
    auth.user!.modules = []
    expect(auth.showModule('my-usage')).toBe(false)
  })

  it('keeps the original workbench if AI is disabled', async () => {
    me.mockResolvedValue(student)
    await router.push('/ai')
    expect(router.currentRoute.value.name).toBe('workbench')
  })

  it('keeps password changes, focused navigation and advisor-only stats separate', async () => {
    me.mockResolvedValue({ ...student, ai_mode: 'ai', must_change_password: true })
    await router.push('/ai')
    expect(router.currentRoute.value.name).toBe('password')
    const auth = useAuthStore()
    auth.user = { ...student, ai_mode: 'ai' }
    expect(auth.showModule('codex')).toBe(false)
    Object.assign(auth.user, { codex_enabled: true })
    expect(auth.showModule('codex')).toBe(true)
    for (const path of ['/projects', '/reports/new', '/ai/usage']) {
      await router.push(path)
      expect(router.currentRoute.value.name).toBe('ai')
    }
    await router.push({ name: 'experiment-edit', params: { id: 42 } })
    expect(router.currentRoute.value.name).toBe('ai')
    auth.user = { ...student, ai_mode: 'ai-reports', role: 'advisor', is_supervisor: true }
    await router.push('/reports/new')
    expect(router.currentRoute.value.name).toBe('report-new')
    for (const name of ['experiment-edit', 'run-edit', 'dataset-detail']) {
      await router.push({ name, params: { id: 42 } })
      expect(router.currentRoute.value.name).toBe(name)
    }
    expect(auth.showModule('experiments')).toBe(false)
    await router.push({ name: 'experiment-new' })
    expect(router.currentRoute.value.name).toBe('ai')
    await router.push('/ai/usage')
    expect(router.currentRoute.value.name).toBe('ai-usage')
  })

  it.each(['/equipment/11', '/specimens/12'])('opens %s with a ready session', async (path) => {
    me.mockResolvedValue({ ...student })
    await router.push(path)
    expect(router.currentRoute.value.fullPath).toBe(path)
  })

  it('takes the old 原始数据 list to 实验与原始数据, filters kept', async () => {
    me.mockResolvedValue({ ...student })
    await router.push('/datasets?project=3')
    expect(router.currentRoute.value.fullPath).toBe('/experiments?project=3')
  })

  it('retains the original route through sign-in and the initial password guard', async () => {
    const target = '/specimens/42?tab=history#anchor'
    me.mockRejectedValue(new ApiError(403, { code: 'not_authenticated', message: '请登录' }))
    await router.push(target)
    expect(router.currentRoute.value.name).toBe('login')
    expect(router.currentRoute.value.query.next).toBe(target)
    const auth = useAuthStore()
    auth.user = { ...student, must_change_password: true }
    await router.replace(postAuthTarget(router, router.currentRoute.value.query.next)!)
    expect(router.currentRoute.value.name).toBe('password')
    expect(router.currentRoute.value.query.next).toBe(target)
    auth.user.must_change_password = false
    await router.replace(postAuthTarget(router, router.currentRoute.value.query.next)!)
    expect(router.currentRoute.value.fullPath).toBe(target)
  })

  it('keeps AI management available to group managers with only local Codex', async () => {
    const local = { ...student, codex_enabled: true, modules: ['codex'] }
    me.mockResolvedValue(local)
    await router.push('/ai/usage')
    expect(router.currentRoute.value.name).toBe('codex')
    const auth = useAuthStore()
    auth.user = { ...local, is_manager: true, is_supervisor: true }
    await router.push('/ai/usage?tab=keys')
    expect(router.currentRoute.value.name).toBe('ai-usage')
    auth.user!.modules = []
    expect(auth.showModule('ai-usage')).toBe(false)
  })

  it('only opens local Codex for selected groups', async () => {
    me.mockResolvedValue({ ...student })
    await router.push('/codex')
    expect(router.currentRoute.value.name).toBe('workbench')
    useAuthStore().user = { ...student, codex_enabled: true }
    await router.push('/codex')
    expect(router.currentRoute.value.name).toBe('codex')
  })

  it('retains the open equipment route when the API requests a password change', async () => {
    me.mockResolvedValue({ ...student })
    await router.push('/equipment/21')
    authRequired.handler?.('password_change_required')
    await vi.waitFor(() => expect(router.currentRoute.value.name).toBe('password'))
    expect(router.currentRoute.value.query.next).toBe('/equipment/21')
  })

  it('shows a signed-in user the home page, unless there is a page to go back to', async () => {
    me.mockResolvedValue({ ...student })
    await router.push('/login')
    expect(router.currentRoute.value.fullPath).toBe('/login')
    await router.push('/login?next=/equipment/3')
    expect(router.currentRoute.value.fullPath).toBe('/equipment/3')
  })

  it('admits only managers to the label preview, including after login', async () => {
    me.mockResolvedValue({ ...student })
    await router.push('/labels?type=equipment&ids=1')
    expect(router.currentRoute.value.name).toBe('workbench')
    const auth = useAuthStore()
    auth.user = { ...student, is_manager: true, is_supervisor: true }
    await router.push('/labels?type=equipment&ids=1')
    expect(router.currentRoute.value.name).toBe('labels')
  })

  it('stops on a failed session check and checks permissions again on retry', async () => {
    const auth = useAuthStore()
    const from = router.currentRoute.value
    const path = '/labels?type=equipment&ids=42'
    me.mockRejectedValueOnce(new TypeError('offline')).mockResolvedValueOnce({ ...student })
    await router.push(path)
    expect(router.currentRoute.value).toBe(from)
    expect(auth.loaded).toBe(false)
    expect(auth.unavailable).toBe(true)
    await router.replace(path)
    expect(auth.unavailable).toBe(false)
    expect(auth.loaded).toBe(true)
    expect(router.currentRoute.value.name).toBe('workbench')
  })

  it('keeps a link through a service outage and a signed-out retry', async () => {
    const path = '/projects/7?tab=tasks#records'
    me.mockRejectedValueOnce(new ApiError(503, { code: 'unavailable', message: '' }))
      .mockRejectedValueOnce(new ApiError(403, { code: 'not_authenticated', message: '' }))
    await router.push(path)
    expect(useAuthStore().unavailable).toBe(true)
    await router.replace(path)
    expect(router.currentRoute.value.name).toBe('login')
    expect(router.currentRoute.value.query.next).toBe(path)
  })

  it('does not treat a proxy denial or a non-JSON response as a signed-out session', async () => {
    me.mockRejectedValueOnce(new ApiError(403, { code: 'http_403', message: '' }))
      .mockResolvedValueOnce(null)
    const auth = useAuthStore()
    await auth.load()
    expect(auth.unavailable).toBe(true)
    expect(auth.loaded).toBe(false)
    await auth.load()
    expect(auth.unavailable).toBe(true)
    expect(auth.loaded).toBe(false)
  })

  it('aborts a stalled first read and allows another check', async () => {
    vi.useFakeTimers()
    try {
      me.mockImplementationOnce((signal: AbortSignal) => new Promise((_, reject) => {
        signal.addEventListener('abort', () => reject(signal.reason))
      })).mockResolvedValueOnce({ ...student })
      const auth = useAuthStore()
      const first = auth.load()
      await vi.advanceTimersByTimeAsync(15000)
      await first
      expect(auth.unavailable).toBe(true)
      await auth.load()
      expect(auth.user?.id).toBe(student.id)
    } finally {
      vi.useRealTimers()
    }
  })
})


// '/': the workbench, where signing in goes anyway; the site's address opens the home page, not the sign-in sheet
it.each(['https://other.example/', '//other.example/', '/\\other.example/', '/login?next=/equipment/1', '/password', '/unknown', ['/equipment/1'], '/'])(
  'does not accept a non-app or auth route as return target: %s',
  (candidate) => expect(postAuthTarget(router, candidate)).toBeUndefined(),
)
