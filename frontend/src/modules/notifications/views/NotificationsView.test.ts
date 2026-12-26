import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElPagination, ElSelect } from 'element-plus'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import type { Me } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import NotificationsView from './NotificationsView.vue'

afterEach(() => vi.unstubAllGlobals())

async function render(fetch: typeof globalThis.fetch) {
  const routes = ['notifications', 'equipment', 'bookings', 'reports', 'projects/:id'].map(name => ({
    path: name === 'notifications' ? '/' : '/' + name, name, component: { template: '<div />' },
  }))
  const router = createRouter({ history: createMemoryHistory(), routes })
  await router.push('/')
  vi.stubGlobal('fetch', fetch)
  const pinia = createPinia()
  useAuthStore(pinia).user = { id: 1, role: 'student', is_manager: true, group: { id: 7, name: 'Fixture' } } as Me
  const wrapper = mount(NotificationsView, { global: { plugins: [router, pinia, ElementPlus] } })
  await flushPromises()
  return wrapper
}

const item = { id: 8, title: '设备登记使用异常', body: '', link: '/equipment/2', created_at: '2026-11-19T00:00:00Z', read_at: null }

it.each([
  ['有任务分配给你', '/projects/12?tab=tasks'],
  ['项目更新', '/projects/12'],
])('opens the matching project tab for %s', async (title, target) => {
  const notice = { ...item, title, link: '/projects/12', read_at: item.created_at }
  const wrapper = await render(async () => Response.json({ count: 1, results: [notice] }))
  await wrapper.get('.title').trigger('click')
  await flushPromises()
  expect(wrapper.vm.$route.fullPath).toBe(target)
  wrapper.unmount()
})

it('marks visible account notifications read and reloads the unread page', async () => {
  let cleared = false
  const fetch = vi.fn((input: RequestInfo | URL) => {
    const url = String(input)
    if (url.includes('read-all')) cleared = true
    const response = url.includes('unread-count') ? { count: 0 }
      : cleared ? { count: 0, results: [] } : { count: 1, results: [item] }
    return Promise.resolve(new Response(JSON.stringify(response), { status: 200 }))
  })
  const wrapper = await render(fetch)
  expect(wrapper.text()).toContain(item.title)
  await wrapper.get('input[type="checkbox"]').setValue(true)
  await flushPromises()
  expect(fetch.mock.calls.some(([url]) => String(url).includes('unread=1'))).toBe(true)
  await wrapper.findAll('button').find((button) => button.attributes('aria-label') === '全部标为已读')!.trigger('click')
  await flushPromises()
  expect(fetch).toHaveBeenCalledWith('/api/notifications/read-all/', expect.objectContaining({ method: 'POST' }))
  expect(wrapper.text()).toContain('暂无未读通知')
  wrapper.unmount()
})

it('names the selected module and uses it for the write and the subsequent reload', async () => {
  const fetch = vi.fn(async () => Response.json({ count: 1, results: [item] }))
  const wrapper = await render(fetch)
  wrapper.getComponent(ElSelect).vm.$emit('update:modelValue', 'lab')
  await flushPromises()
  await wrapper.get('button[aria-label="将“设备耗材”全部标为已读"]').trigger('click')
  await flushPromises()
  expect(fetch).toHaveBeenCalledWith('/api/notifications/read-all/?module=lab', expect.objectContaining({ method: 'POST' }))
  expect(fetch).toHaveBeenLastCalledWith(expect.stringMatching(/notifications\/\?.*module=lab/), expect.objectContaining({ method: 'GET' }))
  wrapper.unmount()
})

it('returns from the last unread page when its only item is marked read', async () => {
  let read = false
  const fetch = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    if (url.endsWith('/8/read/')) {
      read = true
      return Response.json({ ...item, read_at: item.created_at })
    }
    if (url.includes('page=2')) return Response.json({ count: 21, results: [item] })
    return Response.json({ count: read ? 20 : 21, results: [{ ...item, id: 3, title: '第一页' }] })
  })
  const wrapper = await render(fetch)
  await wrapper.get('input[type="checkbox"]').setValue(true)
  await flushPromises()
  wrapper.getComponent(ElPagination).vm.$emit('update:current-page', 2)
  await flushPromises()
  expect(wrapper.text()).toContain(item.title)
  await wrapper.get('.mark').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('第一页')
  expect(wrapper.text()).not.toContain(item.title)
  expect(fetch.mock.calls.filter(([url]) => String(url).includes('page=2'))).toHaveLength(1)
  wrapper.unmount()
})

it('keeps a failed read available to retry, then removes it from unread results', async () => {
  let tries = 0
  const wrapper = await render(async (input) => {
    if (String(input).endsWith('/8/read/')) {
      return ++tries === 1 ? new Response(null, { status: 503 }) : Response.json({ ...item, read_at: item.created_at })
    }
    return Response.json(tries === 2 ? { count: 0, results: [] } : { count: 1, results: [item] })
  })
  await wrapper.get('input[type="checkbox"]').setValue(true)
  await flushPromises()
  for (let i = 0; i < 2; i++) {
    await wrapper.get('.mark').trigger('click')
    await flushPromises()
  }
  expect(tries).toBe(2)
  expect(wrapper.text()).toContain('暂无未读通知')
  wrapper.unmount()
})
