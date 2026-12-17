import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElDatePicker, ElInput } from 'element-plus'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { afterEach, expect, it, vi } from 'vitest'
import FormDialog from '@/components/FormDialog.vue'
import type { Me } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { codex, type Overview } from '@/modules/codex/api'
import { assistant, type WebUsage } from '../api'
import UsageView from './UsageView.vue'

const web: WebUsage = {
  month: '2026-05', daily: [{ day: 7, requests: 2 }],
  members: [{ id: 2, name: '学生甲', active: true, enabled: true, monthly_requests: 20,
    usage: { requests: 2, completed: 1 } }],
}
const spend = { calls: 5, cost: 0.000045 }
const local: Overview = {
  available: true, models: [], windows: false, handoff: false,
  members: [{ id: 3, name: '学生乙', active: true, issued: true, revision: 'v1', needs_refresh: false,
    sync_pending: false, operator_required: false, missing: false, reset_at: null,
    enabled: true, quota: { period: 'week', amount: 10, used: 0.01, reset: null },
    usage: { today: spend, month: spend, total: spend } }],
}
async function page(modules: string[], path = '/', ai_unified = false) {
  const pinia = createPinia()
  const auth = useAuthStore(pinia)
  auth.user = { id: 1, role: 'advisor', is_supervisor: true, modules, ai_mode: 'full', codex_enabled: true, ai_unified } as Me
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: UsageView }] })
  await router.push(path)
  const wrapper = mount(RouterView, { global: { plugins: [ElementPlus, pinia, router] } })
  await flushPromises()
  return { wrapper, auth }
}
afterEach(() => { vi.restoreAllMocks() })

it('shows web requests without accessing local keys or exposing model tokens', async () => {
  const keys = vi.spyOn(codex, 'overview').mockResolvedValue(local)
  vi.spyOn(assistant, 'usage').mockResolvedValue(web)
  const { wrapper } = await page(['ai'], '/?tab=keys')
  try {
    expect(wrapper.text()).not.toContain('成员密钥')
    expect(wrapper.findAll('.stats strong').map(el => el.text())).toEqual(['50%', '2', '1'])
    expect(wrapper.find('[aria-label="5 月 7 日 · 2 次请求"]').exists()).toBe(true)
    await wrapper.get('[aria-label="刷新数据"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).not.toMatch(/token/i)
    expect(keys).not.toHaveBeenCalled()
  } finally { wrapper.unmount() }
})

it('loads the selected month, then restores the current month to edit web permissions', async () => {
  const usage = vi.spyOn(assistant, 'usage').mockResolvedValue(web)
  const { wrapper } = await page(['ai'])
  try {
    wrapper.getComponent(ElDatePicker).vm.$emit('update:modelValue', '2026-04')
    await flushPromises()
    await wrapper.get('#tab-web').trigger('click')
    await flushPromises()
    expect(usage.mock.calls.map(([month]) => month)).toEqual(['', '2026-04', ''])
  } finally { wrapper.unmount() }
})

it('discards a delayed response when a module is closed and uses the gateway week for the meter', async () => {
  let finish!: (data: WebUsage) => void
  const usage = vi.spyOn(assistant, 'usage').mockReturnValue(new Promise(resolve => { finish = resolve }))
  vi.spyOn(codex, 'overview').mockResolvedValue(local)
  const { wrapper, auth } = await page(['ai', 'codex'], '/?tab=web')
  try {
    auth.user!.modules = ['codex']
    await flushPromises()
    expect(usage.mock.calls[0]![1]?.aborted).toBe(true)
    finish(web)
    await flushPromises()
    expect(wrapper.text()).not.toContain('学生甲')
    expect(wrapper.text()).toContain('$0.000045')
    await wrapper.get('#tab-keys').trigger('click')
    await flushPromises()
    expect(wrapper.get('.keys').text()).toContain('每周')
    expect(wrapper.get('.quota').text()).toContain('$0.01 / $10.00')
    expect(usage).toHaveBeenCalledOnce()
  } finally { wrapper.unmount() }
})

it('shows one spend total ranked by money even for a web-only unified group', async () => {
  const usage = vi.spyOn(assistant, 'usage').mockResolvedValue(web)
  const other = { ...local.members[0]!, id: 4, name: '学生丙',
    usage: { today: spend, month: { calls: 1, cost: 2 }, total: spend } }
  vi.spyOn(codex, 'overview').mockResolvedValue({ ...local, unified: true, members: [...local.members, other] })
  const { wrapper } = await page(['ai'], '/', true)
  try {
    expect(wrapper.find('[aria-label="流量来源"]').exists()).toBe(false)
    expect(wrapper.findAll('.stats strong').map(el => el.text())).toEqual(['$2.000045', '6', '2'])
    expect(wrapper.get('tbody th').text()).toBe('学生丙')
    expect(wrapper.text()).not.toMatch(/token|网页权限/i)
    expect(wrapper.text()).toContain('模型')
    expect(usage).not.toHaveBeenCalled()
  } finally { wrapper.unmount() }
})

it('limits selection to visible rows and retries only unsuccessful members', async () => {
  const active = local.members[0]!
  const blank = { ...active, enabled: false, quota: null, revision: null, issued: false }
  const rows = [active, { ...blank, id: 4, name: '甲一' }, { ...blank, id: 5, name: '甲二' },
    { ...blank, id: 6, name: '甲三', missing: true }, { ...blank, id: 7, name: '甲四', active: false }]
  vi.spyOn(codex, 'overview').mockResolvedValue({ ...local, members: rows, unified: true })
  const change = vi.spyOn(codex, 'change').mockResolvedValue({ synced: true })
    .mockResolvedValueOnce({ synced: true }).mockRejectedValueOnce(new Error('连接失败'))
  const { wrapper } = await page(['ai', 'codex'], '/?tab=keys', true)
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
    const batch = change.mock.calls[0]![4]
    expect(batch).toMatch(/^[a-f\d-]{36}$/)
    expect(change.mock.calls[0]!.slice(1)).toEqual([{ period: 'month', amount: 2.25 }, false, true, batch])
    expect(change.mock.calls[1]![4]).toBe(batch)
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
    expect(change.mock.calls[2]).toEqual([active, null, false, true, expect.any(String)])
    expect(change.mock.calls[2]![4]).not.toBe(batch)
  } finally { wrapper.unmount() }
})

it('reads saved health without requesting usage, gateway access or probe controls', async () => {
  const usage = vi.spyOn(assistant, 'usage')
  const keys = vi.spyOn(codex, 'overview')
  const sample = { started_at: '2026-12-01T11:50:00Z', model: 'test/example', status: 'ok', latency_ms: 123 }
  const health = vi.spyOn(assistant, 'health').mockResolvedValue({
    revision: 5, as_of: '2026-12-01T12:00:00Z', model: sample.model, interval: 15, configured: true,
    manual: null, samples: [sample], next_at: '2026-12-01T12:05:00Z', late: false,
  })
  const { wrapper } = await page(['codex'], '/?tab=health', true)
  try {
    expect(wrapper.get('.health .status-tag').text()).toBe('正常')
    expect(wrapper.findAll('.health button').map(b => b.attributes('aria-label'))).toEqual(['检测记录'])
    expect(wrapper.text()).toContain('123 ms')
    expect(health).toHaveBeenCalledOnce()
    expect(usage).not.toHaveBeenCalled()
    expect(keys).not.toHaveBeenCalled()
  } finally { wrapper.unmount() }
})
