import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElMessageBox } from 'element-plus'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { expect, it, vi } from 'vitest'
import type { Me } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { codex } from '../api'
import CodexView from './CodexView.vue'

vi.mock('../api', () => ({ handoffs: '', codex: {
  overview: async () => ({
    available: true, windows: false, handoff: true,
    members: [{ id: 2, active: true, issued: true, suffix: '演练', enabled: true, quota: { period: 'month', amount: 10, used: 2 } }],
  }),
  devices: async () => [{ id: 'device', label: '测试电脑', paired: true, online: true, snapshot: 'fixture' }],
  send: vi.fn(),
} }))
vi.mock('../handoff', () => ({
  takeHandoff: () => ({ id: 'device', secret: crypto.randomUUID() }),
  readTask: async () => ({ state: 'running', revision: '1' }),
}))

it('disconnects without losing the unsent phone draft or sending it to a new pairing', async () => {
  const pinia = createPinia()
  const auth = useAuthStore(pinia)
  auth.user = { id: 2, modules: ['codex', 'handoff'], codex_enabled: true } as Me
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/codex', name: 'codex', component: CodexView },
    { path: '/', name: 'workbench', component: { template: '<div />' } },
  ] })
  await router.push('/codex')
  const wrapper = mount(RouterView, { global: { plugins: [ElementPlus, pinia, router] } })
  const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValueOnce('cancel')
    .mockResolvedValue('confirm' as Awaited<ReturnType<typeof ElMessageBox.confirm>>)
  try {
    await flushPromises()
    await wrapper.get('textarea[aria-label="补充要求"]').setValue('检查图注')
    auth.user!.modules = ['codex']
    await flushPromises()
    expect(wrapper.text()).not.toContain('发送补充')
    expect(wrapper.get<HTMLTextAreaElement>('textarea[aria-label="保留的草稿"]').element.value).toBe('检查图注')
    await router.push('/')
    expect(router.currentRoute.value.path).toBe('/codex')
    auth.user!.modules = ['codex', 'handoff']
    await flushPromises()
    expect(wrapper.text()).toContain('复制草稿')
    await wrapper.findAll('button').find(b => b.text() === '清除草稿')!.trigger('click')
    await flushPromises()
    expect(wrapper.get<HTMLTextAreaElement>('textarea[aria-label="补充要求"]').element.value).toBe('')
    expect(codex.send).not.toHaveBeenCalled()
  } finally { confirm.mockRestore(); wrapper.unmount() }
})
