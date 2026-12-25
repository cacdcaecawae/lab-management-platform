import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import ElementPlus, { ElMessage, ElMessageBox } from 'element-plus'
import type { Me } from '@/api/types'
import { agentApi, type AgentConnection } from '@/api/agent'
import { authApi, type AccountSecurity } from '@/api/auth'
import { ApiError } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import SecurityView from './SecurityView.vue'

const security: AccountSecurity = {
  email: '', verified: false, mail_enabled: false, two_factor_enabled: true, recovery_codes_remaining: 1,
  devices: [], history: [], audit_enabled: false,
}
const row: AgentConnection = {
  id: 1, client: 'Codex', computer: '实验室电脑', created_at: '2026-12-24T09:00:00+08:00',
  seen_at: '2026-12-24T10:00:00+08:00', expires_at: '2027-03-24T09:00:00+08:00',
}

async function show(user: Partial<Me>) {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/security', component: SecurityView }] })
  await router.push('/security')
  const pinia = createPinia()
  useAuthStore(pinia).user = { username: 'student', name: '学生甲', email: '', ...user } as Me
  const wrapper = mount(SecurityView, { global: { plugins: [router, pinia, ElementPlus] }, attachTo: document.body })
  await flushPromises()
  async function click(text: string) {
    await wrapper.findAll('button').find(b => b.text() === text)!.trigger('click')
    await flushPromises()
  }
  return { wrapper, click }
}

beforeEach(() => {
  vi.useFakeTimers()
  vi.spyOn(authApi, 'security').mockResolvedValue(security)
})
afterEach(() => {
  document.body.innerHTML = ''
  vi.restoreAllMocks()
  vi.useRealTimers()
})

it('asks for the password and the second factor, then shows a prompt that names no key', async () => {
  const list = vi.spyOn(agentApi, 'connections').mockResolvedValue([])
  const newCode = vi.spyOn(agentApi, 'newCode').mockResolvedValue({ code: 'ONE-TIME' })
  const { wrapper, click } = await show({ modules: ['agent'] })
  expect(wrapper.text()).toContain('暂无已接入的 AI 工具')
  await click('接入 AI 工具')
  await wrapper.get('input[type=password]').setValue('current')
  const next = () => wrapper.findAll('button').find(b => b.text() === '下一步')!
  expect(next().attributes('disabled')).toBeDefined() // the six digits are still missing
  await wrapper.get('input[autocomplete=one-time-code]').setValue('012345')
  await click('下一步')
  expect(newCode).toHaveBeenCalledWith('current', '012345')
  const prompt = wrapper.get('pre').text()
  for (const script of ['connect.ps1', 'connect.sh']) expect(prompt).toContain(`${location.origin}/api/agent/${script}`)
  expect(prompt.match(/ONE-TIME client/g)).toHaveLength(2)
  expect(prompt).toContain('学生甲')
  expect(wrapper.find('input').exists()).toBe(false)

  await vi.advanceTimersByTimeAsync(3000)
  expect(wrapper.find('pre').exists()).toBe(true)
  list.mockResolvedValue([row])
  await vi.advanceTimersByTimeAsync(3000)
  await flushPromises()
  expect(wrapper.find('pre').exists()).toBe(false)
  expect(wrapper.text()).toContain('实验室电脑')
  const calls = list.mock.calls.length
  await vi.advanceTimersByTimeAsync(20000)
  expect(list).toHaveBeenCalledTimes(calls) // no longer asking
  wrapper.unmount()
})

it('waits for the next client, not for one that got through after the list was read', async () => {
  const list = vi.spyOn(agentApi, 'connections').mockResolvedValueOnce([]).mockResolvedValue([row])
  vi.spyOn(agentApi, 'newCode').mockResolvedValue({ code: 'ONE-TIME' })
  vi.mocked(authApi.security).mockResolvedValue({ ...security, two_factor_enabled: false })
  const { wrapper, click } = await show({ modules: ['agent'] })
  expect(wrapper.text()).toContain('暂无已接入的 AI 工具')
  await click('接入 AI 工具')
  await wrapper.get('input[type=password]').setValue('current')
  await click('下一步')
  await vi.advanceTimersByTimeAsync(9000)
  expect(wrapper.find('pre').exists()).toBe(true)
  list.mockResolvedValue([row, { ...row, id: 2, client: 'Claude Code' }])
  await vi.advanceTimersByTimeAsync(3000)
  await flushPromises()
  expect(wrapper.find('pre').exists()).toBe(false)
  expect(wrapper.text()).toContain('Claude Code')
  wrapper.unmount()
})

it('asks nothing more after the page was left during the request', async () => {
  const list = vi.spyOn(agentApi, 'connections').mockResolvedValue([])
  let answer!: (value: { code: string }) => void
  vi.spyOn(agentApi, 'newCode').mockReturnValue(new Promise(resolve => { answer = resolve }))
  vi.mocked(authApi.security).mockResolvedValue({ ...security, two_factor_enabled: false })
  const { wrapper, click } = await show({ modules: ['agent'] })
  await click('接入 AI 工具')
  await wrapper.get('input[type=password]').setValue('current')
  await click('下一步')
  const calls = list.mock.calls.length
  wrapper.unmount()
  answer({ code: 'ONE-TIME' })
  await vi.advanceTimersByTimeAsync(30000)
  expect(list).toHaveBeenCalledTimes(calls)
})

it('gives up when the code has ended', async () => {
  vi.spyOn(agentApi, 'connections').mockResolvedValue([row]) // connected before: not the one waited for
  vi.spyOn(agentApi, 'newCode').mockResolvedValue({ code: 'ONE-TIME' })
  vi.mocked(authApi.security).mockResolvedValue({ ...security, two_factor_enabled: false })
  const { wrapper, click } = await show({ modules: ['agent'] })
  await click('接入 AI 工具')
  await wrapper.get('input[type=password]').setValue('current')
  await click('下一步')
  const warning = vi.spyOn(ElMessage, 'warning')
  await vi.advanceTimersByTimeAsync(9 * 60 * 1000)
  expect(wrapper.find('pre').exists()).toBe(true)
  await vi.advanceTimersByTimeAsync(70 * 1000)
  expect(wrapper.find('pre').exists()).toBe(false)
  expect(warning).toHaveBeenCalledWith('接入码已过期，请重新接入')
  wrapper.unmount()
})

it('disconnects one client after asking', async () => {
  vi.spyOn(agentApi, 'connections').mockResolvedValueOnce([row]).mockResolvedValue([])
  const disconnect = vi.spyOn(agentApi, 'disconnect').mockResolvedValue(undefined)
  const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValueOnce('cancel').mockResolvedValue('confirm' as never)
  const { wrapper, click } = await show({ modules: ['agent'] })
  await click('断开')
  expect(disconnect).not.toHaveBeenCalled()
  await click('断开')
  expect(confirm).toHaveBeenCalledTimes(2)
  expect(disconnect).toHaveBeenCalledWith(1)
  expect(wrapper.text()).toContain('暂无已接入的 AI 工具')
  wrapper.unmount()
})

it('keeps the rest of the page when the feature has just been switched off', async () => {
  vi.spyOn(agentApi, 'connections').mockRejectedValue(new ApiError(404, { code: 'module_disabled', message: '功能已停用' }))
  const { wrapper } = await show({ modules: ['agent'] })
  expect(wrapper.text()).toContain('登录设备')
  expect(wrapper.text()).not.toContain('AI 接入')
  expect(wrapper.text()).not.toContain('功能已停用')
  wrapper.unmount()
})

it.each([[{ modules: [] }], [{ modules: ['agent'], is_superuser: true }]])('stays hidden for %o', async (user) => {
  const list = vi.spyOn(agentApi, 'connections')
  const { wrapper } = await show(user)
  expect(wrapper.text()).toContain('登录设备')
  expect(wrapper.text()).not.toContain('AI 接入')
  expect(list).not.toHaveBeenCalled()
  wrapper.unmount()
})
