// A new meeting starts from the minutes outline and can carry over the open items of the latest meeting.
import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElSelect } from 'element-plus'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import type { Me, Meeting } from '@/api/types'
import MeetingDetailView from './MeetingDetailView.vue'

afterEach(() => vi.unstubAllGlobals())

const last: Meeting = {
  id: 7, date: '2026-11-16', time: null, location: '', title: '组会', recorder: null, minutes: '', agenda: [], files: [],
  created_by: { id: 3, name: '导师甲' },
  created_at: '', updated_at: '',
  actions: [
    { id: 70, owner: { id: 2, name: '学生甲' }, content: '补实验', due_date: '2026-11-20', done_at: null, carried_to: null },
    { id: 71, owner: { id: 2, name: '学生甲' }, content: '做完了', due_date: null, done_at: '2026-11-17T09:00:00+08:00', carried_to: null },
  ],
}

it('copies the open items of the latest meeting and sends where they came from', async () => {
  const calls: { url: string; method?: string; body?: unknown }[] = []
  vi.stubGlobal('fetch', vi.fn((url: string, init: RequestInit) => {
    calls.push({ url, method: init.method, body: init.body ? JSON.parse(init.body as string) : undefined })
    const page = (results: unknown[]) => ({ count: results.length, next: null, previous: null, results })
    const body = url.startsWith('/api/meetings/?') ? page([last]) : init.method === 'POST' ? { ...last, id: 8 } : page([])
    return Promise.resolve(new Response(JSON.stringify(body), { status: init.method === 'POST' ? 201 : 200 }))
  }))
  const pinia = createPinia()
  const stub = { template: '<div />' }
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/meetings', name: 'meetings', component: stub },
      { path: '/meetings/new', name: 'meeting-new', component: MeetingDetailView },
      { path: '/meetings/:id', name: 'meeting-detail', component: stub },
    ],
  })
  await router.push('/meetings/new')
  await router.isReady()
  useAuthStore(pinia).user = { id: 3, name: '导师甲', role: 'advisor', is_manager: false, is_supervisor: true } as Me
  const wrapper = mount(RouterView, { global: { plugins: [ElementPlus, pinia, router] }, attachTo: document.body })
  await flushPromises()
  const click = async (text: string) => {
    await wrapper.findAll('button').find((b) => b.text() === text)!.trigger('click')
    await flushPromises()
  }
  expect((wrapper.find('textarea').element as HTMLTextAreaElement).value).toContain('下周安排：')
  await click('带入上次未完成的事项')
  await click('带入上次未完成的事项') // twice: no duplicate rows
  await click('保存')
  const saved = calls.find((c) => c.method === 'POST' && c.url === '/api/meetings/')!.body as { actions: unknown[] }
  expect(saved.actions).toEqual([{ owner_id: 2, content: '补实验', due_date: '2026-11-20', carried_from: 70 }])
  wrapper.unmount()
})

it('lets the recorder write only the minutes and action items', async () => {
  const meeting: Meeting = { ...last, time: '19:00', location: '腾讯会议 123', recorder: { id: 2, name: '学生甲' } }
  const patches: unknown[] = []
  let saved!: (response: Response) => void
  vi.stubGlobal('fetch', vi.fn((url: string, init: RequestInit) => {
    if (init.method === 'PATCH') {
      patches.push(JSON.parse(init.body as string))
      return new Promise<Response>(resolve => { saved = resolve })
    }
    const page = { count: 0, next: null, previous: null, results: [] }
    return Promise.resolve(new Response(JSON.stringify(url === '/api/meetings/7/' ? meeting : page), { status: 200 }))
  }))
  const pinia = createPinia()
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/meetings', name: 'meetings', component: { template: '<div />' } },
      { path: '/meetings/:id', name: 'meeting-detail', component: MeetingDetailView },
    ],
  })
  await router.push('/meetings/7')
  await router.isReady()
  useAuthStore(pinia).user = { id: 2, name: '学生甲', role: 'student', is_manager: false, is_supervisor: false } as Me
  const wrapper = mount(RouterView, { global: { plugins: [ElementPlus, pinia, router] }, attachTo: document.body })
  await flushPromises()
  expect(wrapper.text()).toContain('19:00')
  expect(wrapper.text()).toContain('记录人：学生甲')
  await wrapper.findAll('button').find((b) => b.text() === '记录纪要')!.trigger('click')
  await flushPromises()
  expect(wrapper.text()).not.toContain('添加汇报') // the agenda, date and title stay with supervisors
  await wrapper.find('textarea').setValue('讨论了重复性')
  await wrapper.findAll('button').find((b) => b.text() === '保存')!.trigger('click')
  await flushPromises()
  expect(wrapper.get<HTMLTextAreaElement>('textarea').element.disabled).toBe(true)
  saved(Response.json({ ...meeting, minutes: '讨论了重复性' }))
  await flushPromises()
  expect(patches).toEqual([{ minutes: '讨论了重复性' }])

  await wrapper.findAll('button').find((b) => b.text() === '记录纪要')!.trigger('click')
  await wrapper.get('[aria-label="删除这一项"]').trigger('click')
  await wrapper.findAll('button').find((b) => b.text() === '保存')!.trigger('click')
  await flushPromises()
  expect(patches[1]).toEqual({ actions: [{ id: 71, owner_id: 2, content: '做完了', due_date: null }] })
  saved(Response.json({ ...meeting, actions: meeting.actions.slice(1) }))
  await flushPromises()
  wrapper.unmount()
})

it('really removes the recorder when a supervisor clears the select', async () => {
  const meeting: Meeting = { ...last, recorder: { id: 2, name: '学生甲' } }
  const patches: Record<string, unknown>[] = []
  vi.stubGlobal('fetch', vi.fn((url: string, init: RequestInit) => {
    if (init.method === 'PATCH') patches.push(JSON.parse(init.body as string))
    const page = { count: 0, next: null, previous: null, results: [] }
    return Promise.resolve(new Response(JSON.stringify(url === '/api/meetings/7/' ? meeting : page), { status: 200 }))
  }))
  const pinia = createPinia()
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/meetings', name: 'meetings', component: { template: '<div />' } },
      { path: '/meetings/:id', name: 'meeting-detail', component: MeetingDetailView },
    ],
  })
  await router.push('/meetings/7')
  await router.isReady()
  useAuthStore(pinia).user = { id: 3, name: '导师甲', role: 'advisor', is_manager: false, is_supervisor: true } as Me
  const wrapper = mount(RouterView, { global: { plugins: [ElementPlus, pinia, router] }, attachTo: document.body })
  await flushPromises()
  await wrapper.findAll('button').find((b) => b.text() === '编辑')!.trigger('click')
  await flushPromises()
  const recorder = wrapper.findAllComponents(ElSelect).find((s) => s.props('placeholder') === '本组成员')!
  await recorder.trigger('mouseenter')
  await recorder.find('.el-select__clear').trigger('click') // the user's own click on ×, not a value the test picks
  await wrapper.findAll('button').find((b) => b.text() === '保存')!.trigger('click')
  await flushPromises()
  // undefined would be dropped from the JSON body and the recorder would stay
  expect(patches).toEqual([{ recorder_id: null }])
  wrapper.unmount()
})
