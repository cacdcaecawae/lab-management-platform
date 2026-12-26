import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import type { Me } from '@/api/types'
import { agentApi } from '@/api/agent'
import { ApiError } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import AuthorizeView from './AuthorizeView.vue'

const QUERY = '?client_id=c%2B1&state=a%26b&redirect_uri=http%3A%2F%2F127.0.0.1%3A7000%2Fcallback'
const assign = vi.fn()

async function show(user: Partial<Me> = {}) {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/authorize', component: AuthorizeView }] })
  await router.push('/authorize' + QUERY)
  const pinia = createPinia()
  useAuthStore(pinia).user = { name: '学生甲', role: 'student', group: { id: 1, name: '验证组' }, modules: ['agent', 'reports', 'equipment'], ...user } as Me
  const wrapper = mount(AuthorizeView, { global: { plugins: [router, pinia, ElementPlus] } })
  await flushPromises()
  const button = (text: string) => wrapper.findAll('button').find(b => b.text().startsWith(text))
  return { wrapper, button }
}

beforeEach(() => vi.stubGlobal('location', { ...location, assign }))
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  assign.mockReset()
})

it.each([['授权', true], ['取消', false]])('%s goes back to the client once, with what it sent untouched', async (text, allow) => {
  const asked = vi.spyOn(agentApi, 'asked').mockResolvedValue({ client: 'Codex' })
  const decide = vi.spyOn(agentApi, 'decide').mockResolvedValue({ redirect: 'http://127.0.0.1:7000/callback?x=1' })
  const { wrapper, button } = await show()
  for (const word of ['Codex 想访问你的 Phase 账号 学生甲', '验证组', '不能审批、删除或改权限', '模型公司']) expect(wrapper.text()).toContain(word)
  expect(wrapper.text()).toContain('授权后将跳转到http://127.0.0.1:7000') // where to, without the path
  // one line for each feature that is open here
  expect(wrapper.findAll('li').map(l => l.findAll('p').map(p => p.text()))).toEqual([
    ['平台内容（只读）', '查看你在 Phase 里能看到的内容'], ['周报（读写）', '提交你的周报'], ['设备预约（读写）', '预约设备，取消你的预约'],
  ])
  expect(assign).not.toHaveBeenCalled()
  await button(text)!.trigger('click')
  await flushPromises()
  const sent = new URLSearchParams(decide.mock.calls[0]![0])
  expect([sent.get('client_id'), sent.get('state'), decide.mock.calls[0]![1]]).toEqual(['c+1', 'a&b', allow])
  expect(asked.mock.calls[0]![0]).toBe(decide.mock.calls[0]![0])
  expect(assign).toHaveBeenCalledExactlyOnceWith('http://127.0.0.1:7000/callback?x=1')
  expect(wrapper.get('[role=status]').text()).toBe(allow ? '已授权 Codex请回到 Codex' : '已取消授权请回到 Codex') // a program's address leaves this page open
  expect(wrapper.findAll('button')).toHaveLength(0)
})

it('offers nothing to agree to when the request is wrong', async () => {
  vi.spyOn(agentApi, 'asked').mockRejectedValue(new ApiError(400, { code: 'validation_error', message: '提交的数据有误' }))
  const { wrapper } = await show()
  expect(wrapper.text()).toContain('请在客户端重新登录')
  expect(wrapper.findAll('button')).toHaveLength(0)
})

it('tries again after a lost connection, and not where the feature is closed', async () => {
  const asked = vi.spyOn(agentApi, 'asked').mockRejectedValueOnce(new ApiError(0, { code: 'network_error', message: '网络错误' }))
    .mockResolvedValue({ client: 'Codex' })
  const { wrapper, button } = await show()
  expect(wrapper.text()).toContain('网络错误')
  await button('重试')!.trigger('click')
  await flushPromises()
  vi.spyOn(agentApi, 'decide').mockRejectedValueOnce(new ApiError(0, { code: 'network_error', message: '网络错误' })).mockResolvedValue({ redirect: 'cursor://x' })
  await button('授权')!.trigger('click')
  await flushPromises()
  expect(wrapper.get('.answer').text()).toContain('网络错误') // beside the buttons
  await button('授权')!.trigger('click')
  await flushPromises()
  expect(wrapper.findAll('button')).toHaveLength(0) // not 重试 again
  asked.mockRejectedValue(new ApiError(404, { code: 'module_disabled', message: '功能已停用' }))
  const closed = await show()
  expect(closed.wrapper.text()).toContain('没有开放')
  expect(closed.wrapper.findAll('button')).toHaveLength(0)
})
