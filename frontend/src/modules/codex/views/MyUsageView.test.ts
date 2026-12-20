import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElSelect } from 'element-plus'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { expect, it, vi } from 'vitest'
import type { Me } from '@/api/types'
import { assistant } from '@/modules/assistant/api'
import { useAuthStore } from '@/stores/auth'
import { codex, type MyUsage } from '../api'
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

async function mountPage() {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: MyUsageView }] })
  await router.push('/')
  return mount(MyUsageView, { global: { plugins: [ElementPlus, createPinia(), router] } })
}

it('plots the full period and switches metric locally before filtering by model', async () => {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  const first = { calls: 20, cost: 0, tokens: 1000 }
  const last = { calls: 1, cost: .01, tokens: 5420 }
  const read = vi.spyOn(codex, 'usage').mockResolvedValue({
    ...usage, trend: { labels: ['12/16', '12/17'], points: [first, last] },
  })
  const wrapper = await mountPage()
  try {
    await flushPromises()
    const chart = () => wrapper.get('[role="slider"][aria-label="个人用量趋势"]')
    expect(chart().attributes('aria-valuetext')).toBe('12/17，估算费用 $0.01')
    await wrapper.get('input[value="tokens"]').setValue()
    expect(chart().attributes('aria-valuetext')).toBe('12/17，Token 5,420')
    await chart().trigger('keydown', { key: 'Home' })
    expect(chart().attributes('aria-valuetext')).toBe('12/16，Token 1,000')
    expect(read).toHaveBeenCalledTimes(1)
    await wrapper.get('.btn-next').trigger('click')
    await flushPromises()
    expect(read).toHaveBeenLastCalledWith('7d', '', 2, expect.any(AbortSignal))
    expect(chart().findAll('circle')).toHaveLength(2)
    read.mockResolvedValueOnce({
      ...usage, count: 1, tokens: 5420,
      trend: { labels: ['12/16', '12/17'], points: [{ calls: 0, cost: 0, tokens: 0 }, last] },
    })
    wrapper.getComponent(ElSelect).vm.$emit('update:modelValue', 'test/model')
    await flushPromises()
    expect(read).toHaveBeenLastCalledWith('7d', 'test/model', 1, expect.any(AbortSignal))
    const color = (wrapper.get('.model .usage-chip').element as HTMLElement).style.getPropertyValue('--usage-color')
    expect(color).toMatch(/^var\(--lab-chart-[1-8]\)$/)
    expect(chart().get('g[style]').attributes('style')).toContain(color)
    await chart().trigger('keydown', { key: 'Home' })
    expect(chart().attributes('aria-valuetext')).toBe('12/16，Token 0')
    read.mockResolvedValueOnce({ ...usage, count: 0, results: [] })
    await wrapper.get('input[value="30d"]').setValue()
    await flushPromises()
    expect(wrapper.find('[role="slider"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('没有符合条件的使用记录')
    expect(wrapper.text()).not.toContain('趋势暂不可用')
  } finally {
    wrapper.unmount()
    vi.unstubAllGlobals()
    read.mockRestore()
  }
})

it('separates cache reads, shows missing timing as unknown and clears an older page on filter change', async () => {
  const read = vi.spyOn(codex, 'usage').mockResolvedValue(usage)
  const wrapper = await mountPage()
  try {
    await flushPromises()
    expect(read).toHaveBeenCalledWith('7d', '', 1, expect.any(AbortSignal))
    expect(wrapper.text()).toContain('$9.00')
    expect(wrapper.text()).toContain('21 次调用')
    expect(wrapper.text()).toContain('1 次未计价')
    expect(wrapper.text()).toContain('趋势暂不可用')
    expect(wrapper.find('[aria-label="用量指标"]').exists()).toBe(false)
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
    expect(args[2]).toBe(2)
    read.mockResolvedValue({ ...usage, results: [{ ...usage.results[0]!, first: null, cache_read: null, effort: null, web: false, fast: false }] })
    await wrapper.get('input[type="radio"][value="today"]').setValue()
    await flushPromises()
    expect(read).toHaveBeenLastCalledWith('today', '', 1, expect.any(AbortSignal))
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
    await wrapper.get('.el-result button').trigger('click')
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
