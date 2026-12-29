import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElFormItem, ElInput, ElSelect } from 'element-plus'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { afterEach, expect, it, vi } from 'vitest'
import FormDialog from '@/components/FormDialog.vue'
import { ApiError } from '@/api/client'
import type { Me } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { aiUsage, type Dashboard, type Overview } from '@/api/aiUsage'
import { assistant } from '../api'
import UsageView from './UsageView.vue'

const spend = { calls: 5, cost: 0.000045 }
const local: Overview = {
  available: true, windows: false, handoff: false,
  members: [{ id: 3, name: '学生乙', active: true, issued: true, revision: 'v1', needs_refresh: false,
    sync_pending: false, operator_required: false, missing: false, reset_at: null,
    enabled: true, quota: { period: 'week', amount: 10, used: 0.01, reset: null },
    usage: { today: spend, month: spend, total: spend } }],
}
async function page(modules: string[], path = '/') {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  const pinia = createPinia()
  const auth = useAuthStore(pinia)
  auth.user = { id: 1, role: 'advisor', is_supervisor: true, modules, ai_mode: 'full', codex_enabled: true } as Me
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: UsageView }] })
  await router.push(path)
  const wrapper = mount(RouterView, { global: { plugins: [ElementPlus, pinia, router] } })
  await flushPromises()
  return { wrapper, auth }
}
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })

it('uses the same weekly amount and controls for a web-only group', async () => {
  vi.spyOn(aiUsage, 'overview').mockResolvedValue(local)
  const { wrapper } = await page(['ai'], '/?tab=keys')
  try {
    expect(wrapper.get('.keys td.period .usage-chip').text()).toBe('每周')
    expect(wrapper.get('.quota').text()).toContain('$0.01 / $10.00')
    expect(wrapper.text()).not.toContain('网页权限')
    await wrapper.get('[aria-label="调整额度"]').trigger('click')
    await flushPromises()
    expect(wrapper.getComponent(FormDialog).getComponent(ElFormItem).props('label')).toBe('每周上限（美元）')
  } finally { wrapper.unmount() }
})

const zero = { tokens: 0, cost: 0 }
const quota = { period: 'month' as const, amount: 10, used: 9 }
const dashboard: Dashboard = {
  as_of: '2026-12-17T01:00:00Z', incomplete: false, to: '2026-12-17',
  members: [
    { id: 3, name: '学生乙', quota, unpriced: 0, hours: [zero, { tokens: 1000, cost: .01 }],
      days: [{ date: '2026-12-16', tokens: 3000, cost: .02 }, { date: '2026-12-17', tokens: 1000, cost: .01 }],
      models: [{ model: 'test/a', tokens: 4000, cost: .03 }] },
    { id: 4, name: '学生丙', quota, unpriced: 0, hours: [{ tokens: 4, cost: 2 }, zero],
      days: [{ date: '2026-01-05', tokens: 50000, cost: 1 }, { date: '2026-12-17', tokens: 4, cost: 2 }],
      models: [{ model: 'test/a', tokens: 1, cost: 1 }, { model: 'test/b', tokens: 3, cost: 1 }] },
    { id: 5, name: '学生丁', quota: null, unpriced: 1200, hours: [zero, zero], days: [{ date: '2026-12-11', tokens: 2, cost: 0 }], models: [] },
    { id: 6, name: '学生戊', quota, unpriced: 0, hours: [zero, zero], days: [], models: [] },
  ],
  accounts: [{ plan: 'Pro', state: 'ready', read_at: null, week: null,
    short: { used: 45, reset: '2026-12-17T04:30:00Z', elapsed: 30, blocked: false } }],
}
const text = (all: { text(): string }[]) => all.map(el => el.text())

it('adds up the group, then shows one member and compares several without another request', async () => {
  const read = vi.spyOn(aiUsage, 'dashboard').mockResolvedValue(dashboard)
  vi.spyOn(assistant, 'catalog').mockResolvedValue([{ id: 'test/a', name: 'Test A', efforts: [] }])
  const { wrapper } = await page(['ai'], '/')
  try {
    expect(text(wrapper.findAll('[role="tab"]'))).toEqual(['总览', '成员密钥', '健康'])
    const sums = () => wrapper.get('.sums').text()
    const plot = () => wrapper.get('[aria-label="用量趋势"]').attributes('aria-valuetext')
    const ranked = () => text(wrapper.findAll('.rank .who b'))
    expect(sums()).toContain('1,004')
    expect(sums()).toContain('4,006')
    expect(sums()).toContain('5.4万')
    expect(ranked()).toEqual(['学生乙', '学生丙', '学生丁', '学生戊'])
    expect(text(wrapper.findAll('.rank .who small'))).toEqual(['今天用过', '今天用过', '12 月 11 日用过', '近一年没有使用'])
    expect(wrapper.findAll('.sums .money').at(-1)!.text()).toBe('$3.03 · 1,200 次未计价')
    expect(wrapper.findAll('.rank .limit')[2]!.text()).toBe('未设额度')
    expect(plot()).toBe('12/17，全组 1,004')
    await wrapper.get('[aria-label="用量趋势"]').trigger('keydown', { key: 'ArrowLeft' })
    expect(plot()).toBe('12/16，全组 3,000')
    await wrapper.get('[aria-label="用量趋势"]').trigger('keydown', { key: 'Escape' })
    expect(text(wrapper.findAll('.shares li span'))).toEqual(['Test A', 'b']) // the chat's names
    expect(wrapper.get('.ring').attributes('style')).toContain('var(--lab-bg-card)')

    await wrapper.get('input[value="cost"]').setValue()
    expect(ranked()).toEqual(['学生丙', '学生乙', '学生丁', '学生戊'])
    expect(wrapper.findAll('.rank .who small')[2]!.text()).toBe('1,200 次未计价') // unknown, not $0
    expect(plot()).toBe('12/17，全组 $2.01')
    await wrapper.get('.controls input[value="1"]').setValue()
    expect(plot()).toBe('01:00，全组 $0.01')

    const pick = (name: string) => wrapper.findAll('.rank button').find(b => b.text().includes(name))!.trigger('click')
    await pick('学生乙')
    expect(wrapper.get('.activity h2').text()).toContain('学生乙的 Token 活动')
    expect(sums()).toContain('学生乙')
    expect(sums()).not.toContain('5.4万')
    expect(sums()).not.toContain('未计价')
    expect(text(wrapper.findAll('.shares li span'))).toEqual(['Test A'])
    await pick('学生丙')
    expect(wrapper.get('.activity h2').text()).toContain('全组 Token 活动')
    expect(plot()).toBe('01:00，学生乙 $0.01，学生丙 $0.00')
    await wrapper.get('[aria-label="不再对比学生乙"]').trigger('click')
    expect(plot()).toBe('01:00，学生丙 $0.00')
    await wrapper.get('.activity h2 button').trigger('click')
    expect(plot()).toContain('全组')
    expect(wrapper.get('.bar i').attributes('style')).toContain('30%')
    expect(wrapper.get('.reading button').text()).toContain('3 小时 30 分钟后重置')
    expect(read).toHaveBeenCalledOnce()
  } finally { wrapper.unmount() }
})

it('keeps what could be read and forgets a compared member who is no longer listed', async () => {
  const read = vi.spyOn(aiUsage, 'dashboard').mockResolvedValue({ ...dashboard, accounts: null, incomplete: true })
  const { wrapper } = await page(['codex'], '/')
  try {
    expect(wrapper.text()).toContain('仅统计已核对的成员')
    expect(wrapper.text()).toContain('账号额度暂不可用')
    await wrapper.findAll('.rank button')[1]!.trigger('click')
    read.mockResolvedValueOnce({ ...dashboard, members: dashboard.members!.slice(0, 1) })
    await wrapper.get('[aria-label="刷新总览"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[aria-label="用量趋势"]').attributes('aria-valuetext')).toBe('12/17，全组 1,000')
    expect(wrapper.find('.legend button').exists()).toBe(false)
    read.mockResolvedValueOnce({ ...dashboard, members: [{ ...dashboard.members![0]!, models: null }, dashboard.members![1]!] })
    await wrapper.get('[aria-label="刷新总览"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('.ring-card').text()).toContain('模型占比暂不可用')
    expect(wrapper.findAll('.rank button')).toHaveLength(2)
    await wrapper.findAll('.rank button')[1]!.trigger('click')
    expect(wrapper.findAll('.shares li')).toHaveLength(2) // the other member's own split is known
    read.mockResolvedValueOnce({ ...dashboard, members: null, to: null })
    await wrapper.get('[aria-label="刷新总览"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('成员用量暂不可用')
    expect(wrapper.find('.sums').exists()).toBe(false)
    expect(wrapper.find('.rank').exists()).toBe(false)
    expect(wrapper.get('.pool').text()).toContain('Pro')
  } finally { wrapper.unmount() }
})

it('forgets the picked member when another tab was open', async () => {
  const read = vi.spyOn(aiUsage, 'dashboard').mockResolvedValue(dashboard)
  vi.spyOn(aiUsage, 'overview').mockResolvedValue(local)
  const { wrapper } = await page(['codex'], '/')
  try {
    await wrapper.findAll('.rank button')[0]!.trigger('click')
    expect(wrapper.get('.sums').text()).toContain('学生乙')
    await wrapper.findAll('[role="tab"]')[1]!.trigger('click')
    await flushPromises()
    read.mockRejectedValueOnce(new Error('private'))
    await wrapper.findAll('[role="tab"]')[0]!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.sums').exists()).toBe(false)
  } finally { wrapper.unmount() }
})

it('does not offer separate model restrictions', async () => {
  vi.spyOn(aiUsage, 'dashboard').mockResolvedValue(dashboard)
  const { wrapper } = await page(['codex'], '/?tab=models')
  expect(wrapper.find('[aria-label="本组模型权限"]').exists()).toBe(false)
  expect(wrapper.findComponent(FormDialog).exists()).toBe(false)
  wrapper.unmount()
})

it('limits batch selection to enabled members after filtering by status', async () => {
  const inactive = { ...local.members[0]!, id: 4, name: '停用', enabled: false }
  vi.spyOn(aiUsage, 'overview').mockResolvedValue({ ...local, members: [...local.members, inactive] })
  const { wrapper } = await page(['codex'], '/?tab=keys')
  try {
    wrapper.getComponent(ElSelect).vm.$emit('update:modelValue', 'on')
    await flushPromises()
    expect(wrapper.get('.keys').text()).not.toContain('停用')
    await wrapper.get('.batch input').setValue(true)
    expect(wrapper.get('.batch').text()).toContain('已选 1 人')
  } finally { wrapper.unmount() }
})

it('opens a member only with the switch; the row button adjusts or rebuilds', async () => {
  const active = local.members[0]!
  const blank = { ...active, enabled: false, quota: null, revision: null, issued: false }
  vi.spyOn(aiUsage, 'overview').mockResolvedValue({ ...local,
    members: [active, { ...blank, id: 4, name: '甲一' }, { ...blank, id: 6, name: '甲三', missing: true }] })
  const { wrapper } = await page(['ai'], '/?tab=keys')
  try {
    expect(wrapper.findAll('.keys tbody .action button').map(b => b.attributes('aria-label'))).toEqual(['调整额度', '重建'])
    const switches = wrapper.findAll('.keys .el-switch')
    expect(switches.map(s => s.classes('is-disabled'))).toEqual([false, false, true])
    await switches[1]!.trigger('click')
    await flushPromises()
    const modal = wrapper.getComponent(FormDialog)
    expect([modal.props('title'), modal.props('confirmText')]).toEqual(['成员额度 · 甲一', '开通'])
  } finally { wrapper.unmount() }
})

it('limits selection to visible rows and retries only unsuccessful members', async () => {
  const active = local.members[0]!
  const blank = { ...active, enabled: false, quota: null, revision: null, issued: false }
  const rows = [active, { ...blank, id: 4, name: '甲一' }, { ...blank, id: 5, name: '甲二' },
    { ...blank, id: 6, name: '甲三', missing: true }, { ...blank, id: 7, name: '甲四', active: false }]
  vi.spyOn(aiUsage, 'overview').mockResolvedValue({ ...local, members: rows })
  const change = vi.spyOn(aiUsage, 'change').mockResolvedValue({ synced: true })
    .mockResolvedValueOnce({ synced: true }).mockRejectedValueOnce(new Error('连接失败'))
  const { wrapper } = await page(['ai', 'codex'], '/?tab=keys')
  try {
    await wrapper.get('.batch input').setValue(true)
    await wrapper.get('[aria-label="批量启用"]').trigger('click')
    const modal = wrapper.getComponent(FormDialog)
    expect(modal.props('title')).toBe('批量启用 · 2 人')
    await flushPromises()
    expect(modal.getComponent(ElFormItem).props('label')).toBe('每人每月上限（美元）')
    modal.getComponent(ElInput).vm.$emit('update:modelValue', '2.25')
    await flushPromises()
    modal.vm.$emit('submit')
    await flushPromises()
    expect(change.mock.calls.map(([r]) => r.id)).toEqual([4, 5])
    const batch = change.mock.calls[0]![3]
    expect(batch).toMatch(/^[a-f\d-]{36}$/)
    expect(change.mock.calls[0]!.slice(1)).toEqual([{ period: 'month', amount: 2.25 }, false, batch])
    expect(change.mock.calls[1]![3]).toBe(batch)
    expect(wrapper.get('.batch').text()).toContain('已选 1 人')
    expect(wrapper.get('.failed').element.closest('tr')?.textContent).toContain('甲二')
    await wrapper.get('[aria-label="批量启用"]').trigger('click')
    expect(wrapper.getComponent(FormDialog).props('title')).toBe('批量启用 · 1 人')
    wrapper.getComponent(FormDialog).vm.$emit('update:modelValue', false)
    await wrapper.get('input[placeholder="搜索成员"]').setValue('学生')
    expect(wrapper.find('[aria-label="批量停用"]').exists()).toBe(false)
    await wrapper.get('.batch input').setValue(true)
    await wrapper.get('[aria-label="批量停用"]').trigger('click')
    expect(wrapper.getComponent(FormDialog).props('title')).toBe('批量停用 · 1 人')
    expect(change).toHaveBeenCalledTimes(2)
    wrapper.getComponent(FormDialog).vm.$emit('submit')
    await flushPromises()
    expect(change.mock.calls[2]).toEqual([active, null, false, expect.any(String)])
    expect(change.mock.calls[2]![3]).not.toBe(batch)
  } finally { wrapper.unmount() }
})

it('preselects only confirmed reset conflicts after refresh, even if another member has spent again', async () => {
  const window = { start: '2026-12-21T00:00:00+08:00', end: '2026-12-28T00:00:00+08:00', used: .01 }
  const members = ['甲', '乙', '丙'].map((name, id) => ({ ...local.members[0]!, name, id: id + 1, reset_window: window }))
  const current = { ...members[0]!, revision: 'new', reset_window: { ...window, start: '2026-12-23T10:00:00+08:00' } }
  vi.spyOn(aiUsage, 'overview').mockResolvedValueOnce({ ...local, members })
    .mockResolvedValue({ ...local, members: [current, members[1]!, members[2]!] })
  const send = vi.spyOn(aiUsage, 'resetBudget').mockResolvedValue({ synced: true })
    .mockRejectedValueOnce(new TypeError('lost reply'))
    .mockRejectedValueOnce(new ApiError(409, { code: 'grant_changed', message: '用量已变化' }))
  const { wrapper } = await page(['ai'], '/?tab=keys')
  try {
    await wrapper.get('.batch input').setValue(true)
    await wrapper.get('[aria-label="批量重置本期额度"]').trigger('click')
    wrapper.getComponent(FormDialog).vm.$emit('submit')
    await flushPromises()
    expect(send).toHaveBeenCalledTimes(3)
    expect(wrapper.text()).toContain('勿重复操作')
    expect(wrapper.text()).toContain('用量已变化')
    expect(wrapper.findAll('.keys .el-checkbox.is-checked').map(c => c.text())).toEqual(['乙'])
    await wrapper.get('[aria-label="批量重置本期额度"]').trigger('click')
    wrapper.getComponent(FormDialog).vm.$emit('submit')
    await flushPromises()
    expect(send.mock.calls.map(([r]) => r.name)).toEqual(['甲', '乙', '丙', '乙'])
    expect(send.mock.calls[3]![1]).not.toBe(send.mock.calls[1]![1])
  } finally { wrapper.unmount() }
})

it('reads saved health without requesting usage, gateway access or probe controls', async () => {
  const keys = vi.spyOn(aiUsage, 'overview')
  const sample = { started_at: '2026-12-01T11:50:00Z', model: 'test/example', status: 'ok', latency_ms: 123 }
  const health = vi.spyOn(assistant, 'health').mockResolvedValue({
    revision: 5, as_of: '2026-12-01T12:00:00Z', model: sample.model, interval: 15, configured: true,
    manual: null, samples: [sample], next_at: '2026-12-01T12:05:00Z', late: false,
  })
  const { wrapper } = await page(['codex'], '/?tab=health')
  try {
    expect(wrapper.get('.health .status-tag').text()).toBe('正常')
    expect(wrapper.findAll('.health button').map(b => b.attributes('aria-label'))).toEqual(['检测记录'])
    expect(wrapper.text()).toContain('123 ms')
    expect(health).toHaveBeenCalledOnce()
    expect(keys).not.toHaveBeenCalled()
  } finally { wrapper.unmount() }
})
