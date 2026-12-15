// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElDatePicker } from 'element-plus'
import { beforeEach, expect, it, vi } from 'vitest'
import { ApiError } from '@/api/client'
import SystemLoginEvents from './SystemLoginEvents.vue'

const audit = vi.hoisted(() => ({ list: vi.fn() }))
vi.mock('@/api/loginEvents', () => ({ loginEventsApi: audit }))
beforeEach(() => { audit.list.mockReset() })

it('shows structured outcomes and applies a trimmed known-account filter', async () => {
  audit.list.mockResolvedValue({
    count: 2, next: null, previous: null,
    audit_enabled: true,
    results: [
      { id: 2, at: '2026-11-19T08:00:00Z', outcome: 'throttled', account: null, ip: null },
      { id: 1, at: '2026-11-19T07:59:32Z', outcome: 'failed', account: { id: 7, username: 'synthetic' }, ip: '192.0.2.1' },
    ],
    top_failed_24h: [{ user_id: 7, user__username: 'synthetic', failures: 2 }],
  })
  const page = mount(SystemLoginEvents, { global: { plugins: [ElementPlus] } })
  await flushPromises()
  expect(page.text()).toContain('未归属')
  expect(page.text()).toContain('限流发生分钟') // the throttled row's outcome
  expect(page.text()).not.toContain('不是精确请求数') // no explanations on screen (DESIGN.md)
  expect(page.text()).toContain('synthetic：2 次')
  const name = page.get('input[aria-label="学号 / 工号"]')
  await name.setValue(' synthetic ')
  await name.trigger('change') // applies on change, no 查询 button
  await flushPromises()
  expect(audit.list).toHaveBeenLastCalledWith({ username: 'synthetic', outcome: '', from: '', to: '', page: 1 })
  page.unmount()
})

const empty = { count: 0, results: [], next: null, previous: null, audit_enabled: true, top_failed_24h: [] }
const mountPage = () => mount(SystemLoginEvents, { global: { plugins: [ElementPlus] } })

it('retries a failed second page without showing an empty table or an empty summary', async () => {
  audit.list.mockResolvedValueOnce({ ...empty, count: 21 })
    .mockRejectedValueOnce(new TypeError('offline'))
    .mockResolvedValueOnce({ ...empty, audit_enabled: false })
  const page = mountPage()
  await flushPromises()
  await page.get('.btn-next').trigger('click')
  await flushPromises()
  expect(page.text()).toContain('登录记录加载失败')
  expect(page.text()).not.toContain('暂无登录记录')
  expect(page.text()).not.toContain('近 24 小时')
  await page.get('.el-alert button').trigger('click')
  await flushPromises()
  expect(audit.list.mock.calls.map(([query]) => query.page)).toEqual([1, 2, 2])
  expect(page.text()).toContain('暂无登录记录')
  expect(page.text()).toContain('未启用登录记录采集')
  page.unmount()
})

it('returns to the first page once if the last records have aged out', async () => {
  const gone = new ApiError(404, { code: 'not_found', message: '页码无效' })
  audit.list.mockResolvedValueOnce({ ...empty, count: 21 }).mockRejectedValue(gone)
  const page = mountPage()
  await flushPromises()
  await page.get('.btn-next').trigger('click')
  await flushPromises()
  expect(audit.list.mock.calls.map(([query]) => query.page)).toEqual([1, 2, 1])
  expect(page.text()).toContain('登录记录加载失败')
  page.unmount()
})

it('cancels the effect of an old read when the end is not later than the start', async () => {
  let finish!: (value: unknown) => void
  audit.list.mockResolvedValueOnce(empty)
    .mockImplementationOnce(() => new Promise((resolve) => { finish = resolve }))
    .mockResolvedValueOnce(empty)
  const page = mountPage()
  await flushPromises()
  const [start, end] = page.findAllComponents(ElDatePicker)
  start!.vm.$emit('update:modelValue', '2026-12-14T10:00:00+08:00')
  await flushPromises()
  end!.vm.$emit('update:modelValue', '2026-12-14T10:00:00+08:00')
  await flushPromises()
  finish({ ...empty, audit_enabled: false })
  await flushPromises()
  expect(audit.list).toHaveBeenCalledTimes(2)
  expect(page.text()).toContain('结束时间须晚于开始时间')
  expect(page.text()).not.toContain('未启用登录记录采集')
  expect(page.text()).not.toContain('暂无登录记录')
  end!.vm.$emit('update:modelValue', '2026-12-14T10:01:00+08:00')
  await flushPromises()
  expect(page.text()).toContain('暂无登录记录')
  expect(audit.list).toHaveBeenCalledTimes(3)
  page.unmount()
})

it('applies a paused account search without a blur or enter event', async () => {
  audit.list.mockResolvedValue(empty)
  const page = mountPage()
  const input = page.get<HTMLInputElement>('input[aria-label="学号 / 工号"]')
  input.element.value = ' example '
  await input.trigger('input')
  expect(audit.list).toHaveBeenCalledOnce()
  await vi.waitFor(() => {
    expect(audit.list).toHaveBeenLastCalledWith(expect.objectContaining({ username: 'example', page: 1 }))
  })
  expect(audit.list).toHaveBeenCalledTimes(2)
  page.unmount()
})
