import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElOption, ElSelect } from 'element-plus'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { Me } from '@/api/types'
import { assistant } from '@/modules/assistant/api'
import { useAuthStore } from '@/stores/auth'
import { codex, type MyActivity, type MyUsage } from '../api'
import MyUsageView from './MyUsageView.vue'

const usage: MyUsage = {
  quota: { amount: 25, used: 16, period: 'month', reset: null },
  count: 21, cost: .01, tokens: 6420, unpriced: 1, models: ['test/model'],
  trend: null,
  results: [{
    time: '2026-12-17T03:00:00Z', model: 'test/model', ok: true, first: 270, text: 450, duration: 2140,
    input: 1392, output: 420, cache_read: 4608, cache_write: 0, cost: .01, effort: 'xhigh', web: true, fast: true,
  }],
}

const activity: MyActivity = {
  to: '2026-12-17', hours: [{ tokens: 20, cost: 0 }, { tokens: 5400, cost: .01 }],
  days: [{ date: '2026-12-16', tokens: 1000, cost: 0 }, { date: '2026-12-17', tokens: 5420, cost: .01 }],
  models: [{ model: 'test/model', tokens: 6420, cost: .01 }], unpriced: 1,
}
beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.spyOn(codex, 'activity').mockResolvedValue(activity)
})
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })

async function mountPage() {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: MyUsageView }] })
  await router.push('/')
  return mount(MyUsageView, { global: { plugins: [ElementPlus, createPinia(), router] } })
}

it('labels the reset meter while keeping the earlier records', async () => {
  vi.spyOn(codex, 'usage').mockResolvedValue({ ...usage, quota: { ...usage.quota, since: '2026-12-17T12:00:00Z', used: 0 } })
  const wrapper = await mountPage()
  try {
    await flushPromises()
    expect(wrapper.get('.budget').text()).toContain('重置后已用')
    expect(wrapper.get('.quota').text()).toContain('$0.00 / $25.00')
    expect(wrapper.get('summary .model .usage-chip').text()).toBe('model')
    expect(wrapper.get('summary .cost').text()).toContain('$0.01')
  } finally { wrapper.unmount() }
})

it('draws the year from one answer and a picked day by the hour with its records', async () => {
  const read = vi.spyOn(codex, 'usage').mockResolvedValue(usage)
  const wrapper = await mountPage()
  try {
    await flushPromises()
    const chart = () => wrapper.get('[role="slider"][aria-label="用量趋势"]').attributes('aria-valuetext')
    expect(chart()).toBe('12/17，Token 5,420')
    await wrapper.get('[aria-label="用量趋势"]').trigger('keydown', { key: 'Home' })
    expect(chart()).toBe('11/18，Token 0')
    await wrapper.get('[aria-label="用量趋势"]').trigger('keydown', { key: 'End' })
    await wrapper.get('input[value="cost"]').setValue()
    expect(chart()).toBe('12/17，估算费用 $0.01')
    await wrapper.get('input[value="tokens"]').setValue()
    await wrapper.get('.trend input[value="1"]').setValue()
    expect(chart()).toBe('01:00，Token 5,400')
    expect(read).toHaveBeenCalledTimes(1)
    expect(read).toHaveBeenLastCalledWith('', '', 1, expect.any(AbortSignal))
    await wrapper.get('.btn-next').trigger('click')
    await flushPromises()
    expect(read).toHaveBeenLastCalledWith('', '', 2, expect.any(AbortSignal))

    // One day: its hours come with its records. The first page again.
    const squares = wrapper.get('[role="slider"][aria-label="Token 活动"]')
    await squares.trigger('keydown', { key: 'ArrowUp' })
    read.mockResolvedValue({ ...usage, count: 1, trend: { labels: ['00:00', '01:00'], points: [{ calls: 0, cost: 0, tokens: 0 }, { calls: 1, cost: .01, tokens: 1000 }] } })
    await squares.trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(read).toHaveBeenLastCalledWith('2026-12-16', '', 1, expect.any(AbortSignal))
    expect(chart()).toBe('01:00，Token 1,000')
    expect(wrapper.get('.trend h2').text()).toContain('12 月 16 日，按小时')
    wrapper.getComponent(ElSelect).vm.$emit('update:modelValue', 'test/model')
    await flushPromises()
    expect(read).toHaveBeenLastCalledWith('2026-12-16', 'test/model', 1, expect.any(AbortSignal))
    expect(wrapper.get('.trend h2').text()).toContain('按小时，model')
    const color = (wrapper.get('.model .usage-chip').element as HTMLElement).style.getPropertyValue('--usage-color')
    expect(color).toMatch(/^var\(--lab-chart-[1-8]\)$/)

    // Unknown is not zero, and neither is drawn as the last 30 days.
    read.mockResolvedValue({ ...usage, trend: null })
    await wrapper.get('[aria-label="刷新用量"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('趋势暂不可用')
    expect(wrapper.find('[aria-label="用量趋势"]').exists()).toBe(false)
    read.mockResolvedValue({ ...usage, count: 0, results: [], trend: null })
    wrapper.getComponent(ElSelect).vm.$emit('update:modelValue', '')
    await flushPromises()
    expect(wrapper.text()).toContain('这一天没有使用')
    expect(wrapper.text()).not.toContain('趋势暂不可用')
    // A day that cannot be read is not drawn as another range either.
    read.mockRejectedValueOnce(new Error('private'))
    await wrapper.get('[aria-label="刷新用量"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('趋势暂不可用')
    expect(wrapper.find('[aria-label="用量趋势"]').exists()).toBe(false)
    await wrapper.get('.trend input[value="30"]').setValue()
    await flushPromises()
    expect(read).toHaveBeenLastCalledWith('', '', 1, expect.any(AbortSignal))
    expect(chart()).toBe('12/17，Token 5,420')
  } finally {
    wrapper.unmount()
  }
})

it('keeps the records without the squares, and says so', async () => {
  vi.spyOn(codex, 'usage').mockResolvedValue(usage)
  vi.mocked(codex.activity).mockRejectedValue(new Error('private'))
  const wrapper = await mountPage()
  try {
    await flushPromises()
    expect(wrapper.text()).toContain('Token 活动暂不可用')
    expect(wrapper.text()).not.toContain('private')
    expect(wrapper.find('.squares').exists()).toBe(false)
    expect(wrapper.findAll('summary')).toHaveLength(1)
  } finally {
    wrapper.unmount()
  }
})

it('separates cache reads, shows missing timing as unknown and clears an older page on filter change', async () => {
  const read = vi.spyOn(codex, 'usage').mockResolvedValue(usage)
  const wrapper = await mountPage()
  try {
    await flushPromises()
    expect(read).toHaveBeenCalledWith('', '', 1, expect.any(AbortSignal))
    expect(wrapper.text()).toContain('$9.00')
    expect(wrapper.text()).toContain('21 次调用')
    expect(wrapper.text()).toContain('1 次未计价')
    expect(wrapper.get('summary').text()).toContain('270 ms')
    expect(wrapper.get('.source').text()).toBe('来源网页')
    expect(wrapper.get('.effort').text()).toBe('思考深度Extra High')
    expect(wrapper.find('[aria-label="Fast 加速"]').exists()).toBe(true)
    expect(wrapper.get('.extra').text()).toContain('6,000')
    expect(wrapper.get('.extra').text()).toContain('6,420')
    let finish!: (value: MyUsage) => void
    read.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    await wrapper.get('.btn-next').trigger('click')
    await flushPromises()
    const args = read.mock.lastCall!
    expect(args.slice(0, 3)).toEqual(['', '', 2])
    read.mockResolvedValue({ ...usage, results: [{ ...usage.results[0]!, first: null, cache_read: null, effort: null, web: false, fast: false }] })
    wrapper.getComponent(ElSelect).vm.$emit('update:modelValue', 'test/model')
    await flushPromises()
    expect(read).toHaveBeenLastCalledWith('', 'test/model', 1, expect.any(AbortSignal))
    expect(args[3].aborted).toBe(true)
    finish(usage)
    await flushPromises()
    expect(wrapper.get('.first').text()).toContain('—')
    expect(wrapper.get('.read').text()).toContain('—')
    expect(wrapper.get('.source').text()).toBe('来源本地')
    expect(wrapper.get('.effort').text()).toBe('思考深度—')
    expect(wrapper.find('[aria-label="Fast 加速"]').exists()).toBe(false)
    expect(wrapper.get('.extra').text()).not.toContain('6,420')
    read.mockRejectedValueOnce(new Error('private'))
    await wrapper.get('[aria-label="刷新用量"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('summary').exists()).toBe(false)
    expect(wrapper.text()).toContain('用量暂不可用')
    expect(wrapper.text()).not.toContain('private')
    read.mockResolvedValue({ ...usage, results: [], count: 0 })
    await wrapper.get('.el-result button').trigger('click') // also drops the filter
    await flushPromises()
    expect(wrapper.text()).toContain('暂无使用记录')
  } finally {
    wrapper.unmount()
    read.mockRestore()
  }
})

it('marks a failed call separately from a successful unpriced call with the same model', async () => {
  const row = { ...usage.results[0]!, cost: null }
  const read = vi.spyOn(codex, 'usage').mockResolvedValue({ ...usage, count: 2, results: [row, { ...row, ok: false }] })
  const wrapper = await mountPage()
  try {
    await flushPromises()
    const [ok, failed] = wrapper.findAll('summary')
    expect(ok!.find('.status-tag').exists()).toBe(false)
    expect(failed!.get('.status-tag').text()).toBe('失败')
    expect(failed!.get('.model .usage-chip').attributes('style')).toBe(ok!.get('.model .usage-chip').attributes('style'))
    expect(failed!.get('.source .usage-chip').text()).toBe('网页')
    expect(failed!.get('.effort .usage-chip').text()).toBe('Extra High')
  } finally {
    wrapper.unmount()
    read.mockRestore()
  }
})

it('keeps same-name models distinct and selectable after filtering within one date range', async () => {
  const models = ['one/model', 'two/model']
  const read = vi.spyOn(codex, 'usage').mockImplementation(async (day, model) => {
    const found = day ? [] : model ? [model] : models
    return { ...usage, count: found.length, models: found, results: found.map(id => ({ ...usage.results[0]!, model: id })) }
  })
  const wrapper = await mountPage()
  try {
    await flushPromises()
    const options = () => wrapper.findAllComponents(ElOption).map(o => o.props('label'))
    for (const id of models) {
      wrapper.getComponent(ElSelect).vm.$emit('update:modelValue', id)
      await flushPromises()
      expect(options()).toEqual(models)
      expect(wrapper.get('.model .usage-chip').text()).toBe(id)
    }
    expect(read).toHaveBeenCalledTimes(3)
    await wrapper.get('[aria-label="Token 活动"]').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(options()).toEqual([])
  } finally {
    wrapper.unmount()
  }
})

it('names models as the chat does, from the reader catalog', async () => {
  const read = vi.spyOn(codex, 'usage').mockResolvedValue({ ...usage, models: ['test/model', 'other/model', 'test/gpt'],
    results: ['test/model', 'other/model', 'test/gpt'].map(model => ({ ...usage.results[0]!, model })) })
  const catalog = vi.spyOn(assistant, 'catalog').mockResolvedValue([{ id: 'test/gpt', name: 'GPT-5.4', efforts: [] }])
  const pinia = createPinia()
  useAuthStore(pinia).user = { id: 1, ai_mode: 'full' } as Me
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: MyUsageView }] })
  await router.push('/')
  const wrapper = mount(MyUsageView, { global: { plugins: [ElementPlus, pinia, router] } })
  try {
    await flushPromises()
    expect(wrapper.findAll('b.model').map(b => b.text())).toEqual(['test/model', 'other/model', 'GPT-5.4'])
    await wrapper.get('[aria-label="刷新用量"]').trigger('click')
    await flushPromises()
    expect(read).toHaveBeenCalledTimes(2)
    expect(catalog).toHaveBeenCalledOnce()
    expect(catalog).toHaveBeenCalledWith({ existing_only: true })
  } finally {
    wrapper.unmount()
    vi.restoreAllMocks()
  }
})
