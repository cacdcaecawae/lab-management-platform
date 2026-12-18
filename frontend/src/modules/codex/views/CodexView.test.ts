import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElMessageBox } from 'element-plus'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { expect, it, vi } from 'vitest'
import type { Me } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import CodexView from './CodexView.vue'

vi.mock('../api', () => ({ codex: {
  overview: async () => ({
    available: true, windows: false, handoff: true,
    members: [{ id: 2, active: true, issued: false, enabled: false, quota: null }],
  }),
} }))
vi.mock('../MyDevices.vue', () => ({
  default: {
    data: () => ({ draft: '' }),
    emits: ['draft'],
    beforeUnmount(this: { draft: string; $emit: (event: string, data: string) => void }) {
      if (this.draft) this.$emit('draft', this.draft)
    },
    template: '<textarea aria-label="补充要求" v-model="draft"/><button>发送补充</button>',
  },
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
  } finally { confirm.mockRestore(); wrapper.unmount() }
})
