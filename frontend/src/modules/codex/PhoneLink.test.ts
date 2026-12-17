import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import PhoneLink from './PhoneLink.vue'

const task = { state: 'running', turn: 'one', revision: 'first', receipt: '', note: '' }
let sent = ''
vi.mock('./api', () => ({ handoffs: '', codex: {
  devices: async () => [{ id: 'local', label: '电脑', online: true, paired: true, snapshot: 'fixture' }],
  send: async (_: string, packet: string) => { sent = packet },
} }))
vi.mock('./handoff', () => ({
  takeHandoff: () => ({ id: 'local', secret: crypto.randomUUID() }),
  readTask: async () => ({ ...task }),
  command: async (_: string, __: string, op: { id: string }) => op.id,
}))

it('holds the submitted text until its receipt, and keeps an unsent draft when history is empty', async () => {
  const router = createRouter({
    history: createMemoryHistory(), routes: [{ path: '/codex', component: PhoneLink }],
  })
  await router.push('/codex')
  const page = mount(RouterView, { global: { plugins: [ElementPlus, router] } })
  const input = () => page.get<HTMLTextAreaElement>('textarea[aria-label="补充要求"]')
  const refresh = async () => {
    await page.get('button[aria-label="刷新连接"]').trigger('click')
    await flushPromises()
  }
  try {
    await flushPromises()
    await input().setValue('核对单位')
    await page.findAll('button').find(b => b.text() === '发送补充')!.trigger('click')
    await flushPromises()
    expect(sent).toBeTruthy()
    expect(input().element.readOnly).toBe(true)
    task.receipt = sent
    task.note = '已补充到当前任务'
    await refresh()
    expect(input().element.value).toBe('')
    expect(input().element.readOnly).toBe(false)
    await input().setValue('补充图例')
    task.state = 'waiting'
    task.turn = ''
    await refresh()
    expect(input().element.value).toBe('补充图例')
    expect(page.text()).not.toContain('发送补充')
  } finally {
    page.unmount()
  }
})
