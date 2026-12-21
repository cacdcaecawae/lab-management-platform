// Publishing shows the banner to the ops account at once; 撤下 sends empty text and takes it down.
import { expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { createPinia } from 'pinia'
import type { Me, SiteNotice } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import SystemNotice from './SystemNotice.vue'

const api = vi.hoisted(() => ({ notice: vi.fn(), saveNotice: vi.fn() }))
vi.mock('@/modules/system/api', () => ({ systemApi: api }))

const none: SiteNotice = { text: '', detail: '', at: null }

it('protects notice edits until loading and publishing finish', async () => {
  const original = { text: '维护', detail: '9 时开始', at: '2026-12-21T10:00:00+08:00' }
  let done!: (value: SiteNotice) => void
  api.notice.mockResolvedValue(original)
  api.saveNotice.mockClear().mockReturnValue(new Promise<SiteNotice>(resolve => { done = resolve }))
  const wrapper = mount(SystemNotice, { global: { plugins: [ElementPlus, createPinia()] } })
  expect(wrapper.find('input').attributes('disabled')).toBeDefined()
  await flushPromises()
  const detail = wrapper.find('textarea')
  expect(detail.attributes('disabled')).toBeUndefined()
  await detail.setValue('10 时开始')
  await wrapper.find('form').trigger('submit')
  expect(detail.attributes('disabled')).toBeDefined()
  expect(wrapper.findAll('button').find(b => b.text() === '撤下')!.attributes('disabled')).toBeDefined()
  await wrapper.find('form').trigger('submit')
  expect(api.saveNotice).toHaveBeenCalledTimes(1)
  done({ ...original, detail: '10 时开始' })
  await flushPromises()
  expect(detail.attributes('disabled')).toBeUndefined()
})

it('publishes, shows it to the ops account at once, and takes it down', async () => {
  api.notice.mockResolvedValue(none)
  api.saveNotice.mockImplementation(async ({ text, detail }) => (text ? { text, detail, at: '2026-12-21T10:00:00+08:00' } : none))
  const pinia = createPinia()
  const auth = useAuthStore(pinia)
  auth.user = { id: 9, is_superuser: true, notice: null } as Me
  const wrapper = mount(SystemNotice, { global: { plugins: [ElementPlus, pinia] } })
  await flushPromises()
  const publish = () => wrapper.findAll('button').find((b) => b.text() === '发布')!
  const remove = () => wrapper.findAll('button').find((b) => b.text() === '撤下')

  expect(publish().attributes('disabled')).toBeDefined() // no words yet
  expect(remove()).toBeUndefined()
  await wrapper.find('input').setValue('Phase 已更新到 v0.6.0')
  await wrapper.find('textarea').setValue('1. 公告横幅')
  await wrapper.find('form').trigger('submit')
  await flushPromises()
  expect(api.saveNotice).toHaveBeenLastCalledWith({ text: 'Phase 已更新到 v0.6.0', detail: '1. 公告横幅' })
  expect(auth.user!.notice?.text).toBe('Phase 已更新到 v0.6.0')

  await remove()!.trigger('click')
  await flushPromises()
  expect(api.saveNotice).toHaveBeenLastCalledWith({ text: '', detail: '' })
  expect(auth.user!.notice).toBeNull()
  expect(remove()).toBeUndefined()
})
