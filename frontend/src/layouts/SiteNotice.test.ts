import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { createPinia } from 'pinia'
import type { Me, SiteNotice as Notice } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import SiteNotice from './SiteNotice.vue'

beforeEach(() => localStorage.clear())
afterEach(() => {
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

const me = {
  id: 1, username: '2026017', name: '学生甲', role: 'student', is_manager: false, is_approver: false, is_supervisor: false,
  is_superuser: false, group: { id: 1, name: '超声组' }, avatar_url: null,
} as Me
const notice: Notice = { text: 'Phase 已更新到 v0.6.0', detail: '1. 公告横幅\n2. 通知筛选', at: '2026-12-21T10:00:00+08:00' }

function setup(n: Notice | null = notice) {
  const pinia = createPinia()
  const auth = useAuthStore(pinia)
  auth.user = { ...me, notice: n }
  const wrapper = mount(SiteNotice, { global: { plugins: [ElementPlus, pinia] }, attachTo: document.body })
  return { auth, wrapper, banner: () => wrapper.find('[role="region"]') }
}
const room = () => document.documentElement.style.getPropertyValue('--lab-notice-h')

it('shows the notice until closed, also after a reload; a new notice brings it back', async () => {
  const first = setup()
  expect(first.banner().text()).toContain('Phase 已更新到 v0.6.0')
  expect(room()).toBe('0px') // jsdom lays nothing out; the page leaves room for it
  await first.wrapper.get('button[aria-label="关闭公告"]').trigger('click')
  expect(first.banner().exists()).toBe(false)
  expect(room()).toBe('')
  first.wrapper.unmount()

  const reload = setup()
  expect(reload.banner().exists()).toBe(false)
  reload.auth.user!.notice = { ...notice, text: '今晚 22:00 停机 10 分钟', at: '2026-12-22T09:00:00+08:00' }
  await flushPromises()
  expect(reload.banner().text()).toContain('今晚 22:00 停机 10 分钟')
})

it('comes back at the next sign-in', async () => {
  const { wrapper, banner } = setup()
  await wrapper.get('button[aria-label="关闭公告"]').trigger('click')
  wrapper.unmount()
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response(JSON.stringify({ ...me, notice }), { status: 200 }))))
  const { auth } = setup()
  await auth.login('2026017', 'secret')
  expect(banner().exists()).toBe(false) // the first page, unmounted
  expect(setup().banner().exists()).toBe(true)
})

it('opens the detail as plain text, and has no 查看详情 without one', async () => {
  const { wrapper } = setup({ ...notice, detail: '<b>不是标签</b>\n第二行' })
  await wrapper.get('button.more').trigger('click')
  await flushPromises()
  const detail = document.body.querySelector('.detail')!
  expect(detail.textContent).toBe('<b>不是标签</b>\n第二行')
  expect(detail.querySelector('b')).toBeNull()
  wrapper.unmount()

  expect(setup({ ...notice, detail: '' }).wrapper.find('button.more').exists()).toBe(false)
  expect(setup(null).banner().exists()).toBe(false)
})
