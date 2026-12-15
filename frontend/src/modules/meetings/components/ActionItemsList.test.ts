import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import { createPinia } from 'pinia'
import type { Me } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import ActionItemsList from './ActionItemsList.vue'

afterEach(() => vi.unstubAllGlobals())

const item = {
  id: 7, content: '复核数据', owner: { id: 2, name: '学生' }, meeting: { id: 4, date: '2024-01-01', title: '周会' },
  due_date: '2024-01-01', done_at: null, carried_to: null,
}
const done = { ...item, done_at: '2024-01-02T00:00:00Z' }
const response = (data: unknown) => new Response(JSON.stringify(data))

async function setup(list: (params: URLSearchParams) => { count: number; results: unknown[] }, save: () => Promise<Response>) {
  const pinia = createPinia()
  useAuthStore(pinia).user = { id: 2, name: '学生', role: 'student' } as Me
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/meetings/:id?', name: 'meeting-detail', component: { template: '<div />' } }],
  })
  await router.push('/meetings')
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url === '/api/action-items/7/done/') return save()
    const page = url.startsWith('/api/action-items/?') ? list(new URLSearchParams(url.split('?')[1])) : { results: [], count: 0 }
    return response({ next: null, previous: null, ...page })
  }))
  const wrapper = mount(ActionItemsList, { global: { plugins: [ElementPlus, pinia, router] } })
  await flushPromises()
  return wrapper
}

it('moves back when completing the only item on the last open page', async () => {
  const pages: string[] = []
  let saved = false
  const wrapper = await setup((params) => {
    const page = params.get('page')!
    pages.push(page)
    return { count: saved ? 20 : 21, results: [page === '2' ? item : { ...item, id: 8, content: '第一页' }] }
  }, async () => {
    saved = true
    return response(done)
  })
  await wrapper.get('.btn-next').trigger('click')
  await flushPromises()
  await wrapper.get('.el-table input[type=checkbox]').setValue(true)
  await flushPromises()
  expect(pages).toEqual(['1', '2', '1'])
  expect(wrapper.text()).toContain('第一页')
  expect(wrapper.text()).not.toContain('复核数据')
  wrapper.unmount()
})

it('finishes a slow toggle using the current filter and disables repeat submissions', async () => {
  let release!: (res: Response) => void
  let saved = false
  const wrapper = await setup((params) => {
    const results = saved && params.get('open') ? [] : [saved ? done : item]
    return { count: results.length, results }
  }, () => new Promise((resolve) => { release = resolve }))
  const tick = () => wrapper.get<HTMLInputElement>('.el-table input[type=checkbox]')
  await tick().setValue(true)
  await flushPromises()
  expect(tick().element.disabled).toBe(true)
  await wrapper.get('.el-checkbox input').setValue(false)
  await flushPromises()
  saved = true
  release(response(done))
  await flushPromises()
  expect(tick().element.checked).toBe(true)
  expect(tick().element.disabled).toBe(false)
  expect(wrapper.get('.el-table').text()).not.toContain('已逾期')
  wrapper.unmount()
})
