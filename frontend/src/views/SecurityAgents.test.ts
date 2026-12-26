import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import ElementPlus, { ElMessageBox } from 'element-plus'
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
  id: 'a1', client: 'Codex', system: 'Windows', created_at: '2026-12-24T09:00:00+08:00', seen_at: '2026-12-24T10:00:00+08:00',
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
  vi.spyOn(authApi, 'security').mockResolvedValue(security)
})
afterEach(() => {
  document.body.innerHTML = ''
  vi.restoreAllMocks()
})

it('shows a command for each tool, without a password or a secret, and notices the one that got through', async () => {
  const list = vi.spyOn(agentApi, 'connections').mockResolvedValue([row])
  const copy = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('navigator', { clipboard: { writeText: copy } })
  const { wrapper, click } = await show({ modules: ['agent'] })
  await click('接入')
  const address = `${location.origin}/api/mcp`
  const shown = () => wrapper.findAll('pre').map(c => c.text())
  await wrapper.get('button[aria-label=复制]').trigger('click') // the prompt comes first: any client can follow it
  const prompt = copy.mock.lastCall![0]
  for (const word of [address, 'Streamable HTTP', 'OAuth', '不需要 API Key', 'my_profile']) expect(prompt).toContain(word)
  // Another site may be called phase as well, and adding this one twice leaves two rows in the list.
  for (const word of ['已有这个地址就直接用', '被别的地址占用就改用 phase-lab']) expect(prompt).toContain(word)
  await wrapper.get('input[value=codex]').setValue(true)
  expect(shown()).toEqual([`codex mcp add phase --url ${address}`])
  expect(wrapper.find('input[type=password]').exists()).toBe(false)
  await wrapper.get('input[value=claude]').setValue(true)
  expect(shown()).toEqual([
    `claude mcp add --scope user --transport http phase ${address}`, 'claude mcp login phase', 'claude mcp remove --scope user phase',
  ])
  await wrapper.findAll('button[aria-label=复制]')[1]!.trigger('click')
  expect(copy).toHaveBeenLastCalledWith('claude mcp login phase')
  await wrapper.get('input[value=desktop]').setValue(true)
  expect(shown()).toEqual([address])
  await wrapper.get('button[aria-label=复制]').trigger('click')
  expect(copy).toHaveBeenLastCalledWith(address)

  const back = async () => { window.dispatchEvent(new Event('focus')); await flushPromises() }
  await back()
  expect(wrapper.find('pre').exists()).toBe(true) // the one connected before is not the one waited for
  list.mockResolvedValue([row, { ...row, id: 'b2', client: 'Claude Code' }])
  await back()
  expect(wrapper.find('pre').exists()).toBe(false)
  expect(wrapper.text()).toContain('Claude Code')
  const calls = list.mock.calls.length
  await back()
  expect(list).toHaveBeenCalledTimes(calls) // no longer asking
  wrapper.unmount()
  vi.unstubAllGlobals()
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
  expect(disconnect).toHaveBeenCalledWith('a1')
  expect(wrapper.text()).toContain('暂无已接入的客户端')
  wrapper.unmount()
})

it('keeps the rest of the page when the feature has just been switched off', async () => {
  vi.spyOn(agentApi, 'connections').mockRejectedValue(new ApiError(404, { code: 'module_disabled', message: '功能已停用' }))
  const { wrapper } = await show({ modules: ['agent'] })
  expect(wrapper.text()).toContain('登录设备')
  expect(wrapper.text()).not.toContain('MCP 服务')
  expect(wrapper.text()).not.toContain('功能已停用')
  wrapper.unmount()
})

it.each([[{ modules: [] }], [{ modules: ['agent'], is_superuser: true }]])('stays hidden for %o', async (user) => {
  const list = vi.spyOn(agentApi, 'connections')
  const { wrapper } = await show(user)
  expect(wrapper.text()).toContain('登录设备')
  expect(wrapper.text()).not.toContain('MCP 服务')
  expect(list).not.toHaveBeenCalled()
  wrapper.unmount()
})
