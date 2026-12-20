import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElInput, ElSelect } from 'element-plus'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { afterEach, expect, it, vi } from 'vitest'
import FormDialog from '@/components/FormDialog.vue'
import type { Me } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { codex, type Overview } from '@/modules/codex/api'
import { assistant, type Dashboard } from '../api'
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
  vi.spyOn(codex, 'overview').mockResolvedValue(local)
  const { wrapper } = await page(['ai'], '/?tab=keys')
  try {
    expect(wrapper.get('.keys td.period .usage-chip').text()).toBe('每周')
    expect(wrapper.get('.quota').text()).toContain('$0.01 / $10.00')
    expect(wrapper.text()).not.toContain('网页权限')
  } finally { wrapper.unmount() }
})

const amount = { ...spend, unpriced: 0 }
const sample = { cost: 2, tokens: 4, calls: 1 }
const low = { ...spend, tokens: 1000 }
const dashboard: Dashboard = {
  as_of: '2026-12-17T01:00:00Z', incomplete: false,
  spend: { today: amount, month: { ...amount, cost: 2.000045 }, total: { ...amount, cost: 12, unpriced: 1 } },
  trend: {
    labels: ['12/16', '12/17'],
    members: [
      { ...low, id: 3, name: '学生乙', unpriced: 0, points: [low, { cost: 0, tokens: 0, calls: 0 }] },
      { ...sample, id: 4, name: '学生丙', unpriced: 0, points: [{ cost: 0, tokens: 0, calls: 0 }, sample] },
    ],
    models: [{ ...low, model: 'test/a' }, { ...sample, model: 'test/b' }],
  },
  accounts: [{ plan: 'Pro', state: 'ready', read_at: null, week: null,
    short: { used: 45, reset: '2026-12-17T04:30:00Z', elapsed: 30, blocked: false } }],
}

it('changes metrics and comparison without sending another request, preserving dollar totals', async () => {
  const read = vi.spyOn(assistant, 'dashboard').mockResolvedValue(dashboard)
  vi.spyOn(assistant, 'catalog').mockResolvedValue([{ id: 'test/a', name: 'Test A', efforts: [] }])
  const { wrapper } = await page(['ai'], '/')
  try {
    expect(wrapper.findAll('[role="tab"]').map(t => t.text())).toEqual(['总览', '成员密钥', '健康'])
    expect(wrapper.findAll('.stats strong').map(el => el.text())).toEqual(['$0.000045', '$2.000045', '$12.00'])
    expect(wrapper.get('.stats').text()).toContain('部分未计价')
    const modelColors = () => wrapper.findAll('.models .entry').map(e => ({
      name: e.get('.usage-chip').text(), color: (e.element as HTMLElement).style.getPropertyValue('--usage-color'),
    }))
    const byCost = modelColors()
    expect(byCost.map(m => m.name)).toEqual(['b', 'Test A'])
    expect(new Set(byCost.map(m => m.color)).size).toBe(2)
    const ring = wrapper.get('.ring').attributes('style')
    for (const model of byCost) expect(ring).toContain(model.color)
    expect(ring).toContain('var(--lab-bg-card)')
    expect(wrapper.get('.rank button').text()).toContain('学生丙')
    expect(wrapper.get('.bar i').attributes('style')).toContain('30%')
    expect(wrapper.get('.reading button').text()).toContain('3 小时 30 分钟后重置')
    const plot = wrapper.get('[aria-label="全组趋势"]')
    await plot.trigger('keydown', { key: 'ArrowLeft' })
    expect(plot.attributes('aria-valuetext')).toBe('12/16，全组 $0.000045')
    await wrapper.get('input[value="tokens"]').setValue()
    expect(modelColors()).toEqual(byCost.slice().reverse())
    expect(wrapper.get('.rank button').text()).toContain('学生乙')
    expect(wrapper.findAll('.models .entry').map(e => e.text().replace(/\d.*/, ''))).toEqual(['Test A', 'b']) // the chat's names
    expect(plot.attributes('aria-valuetext')).toBe('12/16，全组 1,000')
    expect(wrapper.get('.stats').text()).toContain('$2.000045')
    await wrapper.get('[aria-label="隐藏学生乙"]').trigger('click')
    expect(wrapper.get('[aria-label="成员趋势"]').attributes('aria-valuetext')).not.toContain('乙')
    await wrapper.get('.rank button').trigger('click')
    expect(wrapper.get('[aria-label="成员趋势"]').attributes('aria-valuetext')).toContain('乙')
    expect(read).toHaveBeenCalledOnce()
    await wrapper.get('input[value="30d"]').setValue()
    await flushPromises()
    expect(read.mock.calls.map(([p]) => p)).toEqual(['7d', '30d'])
  } finally { wrapper.unmount() }
})

it('keeps verified totals and ranking if only part of a read is available', async () => {
  vi.spyOn(assistant, 'dashboard').mockResolvedValue({ ...dashboard, accounts: null, incomplete: true,
    trend: { ...dashboard.trend!, models: null, members: [{ ...dashboard.trend!.members[0]!, points: null }] } })
  const { wrapper } = await page(['codex'], '/')
  try {
    expect(wrapper.text()).toContain('仅统计已核对的成员')
    expect(wrapper.get('.rank button').text()).toContain('学生乙')
    expect(wrapper.find('[aria-label="全组趋势"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('模型分布暂不可用')
    expect(wrapper.text()).toContain('账号额度暂不可用')
  } finally { wrapper.unmount() }
})

it('does not offer separate model restrictions', async () => {
  vi.spyOn(assistant, 'dashboard').mockResolvedValue(dashboard)
  const { wrapper } = await page(['codex'], '/?tab=models')
  expect(wrapper.find('[aria-label="本组模型权限"]').exists()).toBe(false)
  expect(wrapper.findComponent(FormDialog).exists()).toBe(false)
  wrapper.unmount()
})

it('limits batch selection to enabled members after filtering by status', async () => {
  const inactive = { ...local.members[0]!, id: 4, name: '停用', enabled: false }
  vi.spyOn(codex, 'overview').mockResolvedValue({ ...local, members: [...local.members, inactive] })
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
  vi.spyOn(codex, 'overview').mockResolvedValue({ ...local,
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
  vi.spyOn(codex, 'overview').mockResolvedValue({ ...local, members: rows })
  const change = vi.spyOn(codex, 'change').mockResolvedValue({ synced: true })
    .mockResolvedValueOnce({ synced: true }).mockRejectedValueOnce(new Error('连接失败'))
  const { wrapper } = await page(['ai', 'codex'], '/?tab=keys')
  try {
    await wrapper.get('.batch input').setValue(true)
    await wrapper.get('[aria-label="批量启用"]').trigger('click')
    const modal = wrapper.getComponent(FormDialog)
    expect(modal.props('title')).toBe('批量启用 · 2 人')
    await flushPromises()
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

it('reads saved health without requesting usage, gateway access or probe controls', async () => {
  const keys = vi.spyOn(codex, 'overview')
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
