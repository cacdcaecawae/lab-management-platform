import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { createPinia } from 'pinia'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createRouter, createWebHistory, RouterView, type Router } from 'vue-router'
import type { Me } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { devices } from './api'
import MyDevices from './MyDevices.vue'

vi.mock('@/layouts/phone', async () => ({ phone: (await import('vue')).ref(true) }))
class Quiet { static OPEN = 1; readyState = 1; close() {} send() {} }

let page: VueWrapper, router: Router
const pc = { id: 'pc', label: '实验室', online: true, seen_at: null }
const shown = () => page.findComponent({ name: 'ElDialog' }).exists() && page.findComponent({ name: 'ElDialog' }).props('modelValue')
const panel = () => page.getComponent({ name: 'DeviceTask' }).vm as unknown as { level: number; show: (to: number) => void }
const depth = () => history.state?.remote ?? 0
async function start() {
  router = createRouter({ history: createWebHistory(), routes: [{ path: '/', component: { template: '<i />' } }, { path: '/codex', component: MyDevices }] })
  const pinia = createPinia()
  useAuthStore(pinia).user = { id: 9, name: '本人', username: 'member', group: { id: 1, name: '课题组' } } as Me
  await router.push(location.pathname)
  page = mount(RouterView, { global: { plugins: [ElementPlus, pinia, router] } })
  await flushPromises()
}
async function back() {
  const arrived = new Promise(resolve => window.addEventListener('popstate', resolve, { once: true }))
  history.back()
  await arrived
  await flushPromises()
}
beforeEach(() => {
  vi.stubGlobal('WebSocket', Quiet)
  vi.spyOn(devices, 'list').mockResolvedValue([pc])
  vi.spyOn(devices, 'connect').mockResolvedValue({ ticket: 't', key: 'k' })
})
afterEach(() => {
  page.unmount()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  sessionStorage.clear()
})

it('goes back one step at a time on a phone, and the buttons leave no dead entries behind', async () => {
  history.replaceState({}, '', '/')
  await start()
  await router.push('/codex')
  await flushPromises()
  const open = () => page.get('button[aria-label="打开实验室的 Codex 对话"]').trigger('click')
  await open()
  await vi.waitFor(() => expect(depth()).toBe(1))
  await page.findAll('button').find(b => b.text() === '新对话')!.trigger('click')
  // Not connected here, so the list shows the way in only through the panel itself.
  panel().show(2)
  await flushPromises()
  if (panel().level === 1) expect(depth()).toBe(1)
  await back()
  await vi.waitFor(() => expect(shown()).toBe(false))
  expect(router.currentRoute.value.path).toBe('/codex')
  expect(depth()).toBe(0)
  await open()
  await vi.waitFor(() => expect(depth()).toBe(1))
  await page.get('button[aria-label="退出远程视图"]').trigger('click')
  await vi.waitFor(() => expect(depth()).toBe(0))
  await back()
  expect(router.currentRoute.value.path).toBe('/')
})

it('comes back to the open conversation after a reload, and back from there leads to the list', async () => {
  history.replaceState({}, '', '/codex')
  history.pushState({ remote: 1 }, '', '/codex')
  history.pushState({ remote: 2 }, '', '/codex')
  sessionStorage.setItem('lab.codex.drafts', JSON.stringify({ owner: 9, drafts: [['pc/t1', '写到一半', '']], open: { pc: 'pc', thread: 't1' } }))
  router = createRouter({ history: createWebHistory(), routes: [{ path: '/codex', component: MyDevices }] })
  const pinia = createPinia()
  useAuthStore(pinia).user = { id: 9, name: '本人', username: 'member', group: null } as unknown as Me
  page = mount(RouterView, { global: { plugins: [ElementPlus, pinia, router] } })
  await router.isReady()
  await flushPromises()
  await vi.waitFor(() => expect(shown()).toBe(true))
  expect(panel().level).toBe(2)
  expect(page.get<HTMLTextAreaElement>('textarea').element.value).toBe('写到一半')
  await back()
  await vi.waitFor(() => expect(panel().level).toBe(1))
  expect(shown()).toBe(true)
  await back()
  await vi.waitFor(() => expect(shown()).toBe(false))
})

async function reload(depth: number, open = { pc: 'pc', thread: 't1' }) {
  history.replaceState({}, '', '/codex')
  for (let i = 1; i <= depth; i++) history.pushState({ remote: i }, '', '/codex')
  sessionStorage.setItem('lab.codex.drafts', JSON.stringify({ owner: 9, drafts: [], open }))
  router = createRouter({ history: createWebHistory(), routes: [{ path: '/codex', component: MyDevices }] })
  const pinia = createPinia()
  useAuthStore(pinia).user = { id: 9, name: '本人', username: 'member', group: null } as unknown as Me
  page = mount(RouterView, { global: { plugins: [ElementPlus, pinia, router] } })
  await router.isReady()
}

it('stays where the reader went while the computers were still unknown, and never opens by itself later', async () => {
  let answer!: (rows: typeof pc[]) => void
  vi.mocked(devices.list).mockImplementation(() => new Promise(resolve => { answer = resolve }))
  await reload(2)
  await back()
  expect(shown()).toBe(false)
  await back()
  answer([pc])
  await flushPromises()
  await new Promise(resolve => setTimeout(resolve, 30))
  expect(shown()).toBe(false)
  page.unmount()

  vi.mocked(devices.list).mockResolvedValue([{ ...pc, online: false }])
  await reload(2)
  await vi.waitFor(() => expect(depth()).toBe(0))
  vi.mocked(devices.list).mockResolvedValue([pc])
  document.dispatchEvent(new Event('visibilitychange'))
  await flushPromises()
  await new Promise(resolve => setTimeout(resolve, 30))
  expect(shown()).toBe(false)
})

it('shows the list when the reader went back one step while the computers were still unknown', async () => {
  let answer!: (rows: typeof pc[]) => void
  vi.mocked(devices.list).mockImplementation(() => new Promise(resolve => { answer = resolve }))
  await reload(2)
  await back()
  answer([pc])
  await vi.waitFor(() => expect(shown()).toBe(true))
  await flushPromises()
  expect([panel().level, depth()]).toEqual([1, 1])
})

it('stays at the list after a reload there, and returns to the computer that was open', async () => {
  await reload(1)
  await vi.waitFor(() => expect(shown()).toBe(true))
  await flushPromises()
  expect([panel().level, depth()]).toEqual([1, 1])
  page.unmount()

  const other = { ...pc, id: 'two', label: '宿舍' }
  vi.mocked(devices.list).mockResolvedValue([pc, other])
  await reload(2, { pc: 'two', thread: 't9' })
  await vi.waitFor(() => expect(shown()).toBe(true))
  const filter = () => page.get<HTMLSelectElement>('select[aria-label="筛选电脑"]').element.value
  await vi.waitFor(() => expect(filter()).toBe('two'))
  await back()
  await vi.waitFor(() => expect(panel().level).toBe(1))
  await back()
  await vi.waitFor(() => expect(shown()).toBe(false))
  const arrived = new Promise(resolve => window.addEventListener('popstate', resolve, { once: true }))
  history.forward()
  await arrived
  await vi.waitFor(() => expect(shown()).toBe(true))
  expect(filter()).toBe('two')
})
