import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElInput, ElMessageBox } from 'element-plus'
import { afterEach, expect, it, vi } from 'vitest'
import FormDialog from '@/components/FormDialog.vue'
import { api } from '@/api/client'
import { aiUsage, type Grant } from '@/api/aiUsage'
import MemberKeys from './AIMemberKeys.vue'

const start = '2026-12-23T21:00:00+08:00'
const end = '2026-12-28T00:00:00+08:00'
const member: Grant = {
  id: 3, name: '学生乙', active: true, issued: true, revision: 'v1', needs_refresh: false,
  sync_pending: false, operator_required: false, missing: false, reset_at: null,
  enabled: true, quota: { period: 'week', amount: 10, used: .01, reset: end }, usage: null,
  reset_window: { start, end, used: .01 },
}

function mountRows(rows: Grant[]) {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  return mount(MemberKeys, { props: { rows, failures: {} }, global: { plugins: [ElementPlus] } })
}

async function edit(row: Grant) {
  const wrapper = mountRows([row])
  await wrapper.get('[aria-label="调整额度"]').trigger('click')
  await flushPromises()
  const modal = wrapper.getComponent(FormDialog)
  const button = () => modal.findAll('button').find(b => b.text() === '重置本期额度')!
  return { wrapper, modal, button }
}
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })

const monthly: Grant = {
  ...member, id: 4, name: '学生丙', revision: 'v2',
  quota: { period: 'month', amount: 500, used: 300, reset: '2027-01-01T00:00:00+08:00' },
  reset_window: { start, end: '2027-01-01T00:00:00+08:00', used: 300 },
}
const pending: Grant = { ...member, id: 5, name: '学生丁', reset_window: undefined, reset_pending: true }
const batchButton = '[aria-label="批量重置本期额度"]'

it('never carries a failed batch selection into a different group after transfer', () => {
  const wrapper = mount(MemberKeys, {
    props: { rows: [{ ...member, group_id: '2' }], failures: { '1/3': { message: '冲突', reselect: true } } },
    global: { plugins: [ElementPlus] },
  })
  try {
    expect(wrapper.find('.failed').exists()).toBe(false)
    expect(wrapper.find(batchButton).exists()).toBe(false)
  } finally { wrapper.unmount() }
})

it('shows both groups for namesakes and sends each reset to its original group', async () => {
  const post = vi.spyOn(api, 'post').mockResolvedValue({ synced: true })
  const wrapper = mountRows([{ ...member, group_id: '5' }, { ...monthly, name: member.name, group_id: '6' }])
  try {
    await wrapper.setProps({ groupNames: new Map([['5', '一组'], ['6', '二组']]) })
    await wrapper.get('.batch input').setValue(true)
    await wrapper.get(batchButton).trigger('click')
    await flushPromises()
    const modal = wrapper.getComponent(FormDialog)
    expect(modal.text()).toContain('一组 · 学生乙')
    expect(modal.text()).toContain('二组 · 学生乙')
    modal.vm.$emit('submit')
    await flushPromises()
    expect(post.mock.calls.map(call => call[0])).toEqual([
      '/api/system/ai/groups/5/members/3/reset/', '/api/system/ai/groups/6/members/4/reset/',
    ])
  } finally { wrapper.unmount() }
})

it('previews only eligible selected members with their own amounts and periods before one confirmation', async () => {
  const change = vi.spyOn(aiUsage, 'change')
  let finish!: (response: { synced: boolean }) => void
  const send = vi.spyOn(aiUsage, 'resetBudget').mockResolvedValue({ synced: false })
    .mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  const wrapper = mountRows([member, monthly, pending])
  try {
    expect(wrapper.find(batchButton).exists()).toBe(false)
    await wrapper.get('.batch input').setValue(true)
    await wrapper.get(batchButton).trigger('click')
    await flushPromises()
    const modal = wrapper.getComponent(FormDialog)
    expect(modal.props('title')).toBe('批量重置本期额度 · 2 人')
    expect(modal.text()).toContain('学生乙')
    expect(modal.text()).toContain('每周')
    expect(modal.text()).toContain('$10.00')
    expect(modal.text()).toContain('学生丙')
    expect(modal.text()).toContain('每月')
    expect(modal.text()).toContain('$300.00')
    expect(modal.text()).toContain('$500.00')
    expect(modal.text()).toContain('跳过')
    expect(modal.text()).toContain('学生丁')
    expect(modal.text()).toContain('账单')
    expect(modal.find('input').exists()).toBe(false)
    modal.vm.$emit('update:modelValue', false)
    await flushPromises()
    expect(send).not.toHaveBeenCalled()
    await wrapper.get(batchButton).trigger('click')
    const confirm = wrapper.getComponent(FormDialog)
    confirm.vm.$emit('submit')
    confirm.vm.$emit('submit')
    await flushPromises()
    expect(send).toHaveBeenCalledTimes(1)
    const batch = send.mock.calls[0]![1]
    expect(batch).toMatch(/^[a-f\d-]{36}$/)
    finish({ synced: true })
    await flushPromises()
    expect(send.mock.calls).toEqual([[member, batch], [monthly, batch]])
    expect(change).not.toHaveBeenCalled()
    expect(wrapper.emitted('update:failures')).toEqual([[{
      4: { message: expect.stringContaining('重置结果待核对'), reselect: false },
    }]])
    expect(wrapper.emitted('saved')).toHaveLength(1)
  } finally { wrapper.unmount() }
})

it('never resets filtered-out members or sends the next request after leaving the page', async () => {
  const send = vi.spyOn(aiUsage, 'resetBudget').mockResolvedValue({ synced: true })
  const wrapper = mountRows([member, monthly, pending])
  try {
    await wrapper.get('.batch input').setValue(true)
    await wrapper.setProps({ rows: [pending] })
    expect(wrapper.get(batchButton).attributes('disabled')).toBeDefined()
    await wrapper.setProps({ rows: [member, monthly, pending] })
    expect(wrapper.get(batchButton).attributes('disabled')).toBeDefined()
    await wrapper.get('.batch input').setValue(true)
    await wrapper.get(batchButton).trigger('click')
    wrapper.getComponent(FormDialog).vm.$emit('submit')
  } finally { wrapper.unmount() }
  await flushPromises()
  expect(send).toHaveBeenCalledTimes(1)
})

it('only resets the confirmed saved window and requests a refresh even for uncertain results', async () => {
  const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValueOnce('cancel').mockResolvedValue('confirm' as never)
  const send = vi.spyOn(aiUsage, 'resetBudget').mockResolvedValue({ synced: false })
  const change = vi.spyOn(aiUsage, 'change')
  const { wrapper, modal, button } = await edit(member)
  try {
    const amount = modal.getComponent(ElInput)
    amount.vm.$emit('update:modelValue', '100')
    await flushPromises()
    expect(button().element.disabled).toBe(true)
    amount.vm.$emit('update:modelValue', '10')
    await flushPromises()
    await button().trigger('click')
    await flushPromises()
    expect(confirm.mock.calls[0]![0]).toContain('学生乙本周已用 $0.01。重置后可用 $10.00')
    expect(confirm.mock.calls[0]![0]).toContain('账单')
    expect(send).not.toHaveBeenCalled()
    expect(wrapper.emitted('saved')).toBeUndefined()
    await button().trigger('click')
    await flushPromises()
    expect(send).toHaveBeenCalledExactlyOnceWith(member)
    expect(change).not.toHaveBeenCalled()
    expect(wrapper.emitted('saved')).toHaveLength(1)
    const { reset_window, ...rest } = member
    await wrapper.setProps({ rows: [{ ...rest, reset_pending: true }] })
    expect(wrapper.text()).toContain('重置待核对')
    await wrapper.get('[aria-label="调整额度"]').trigger('click')
    await flushPromises()
    expect(modal.text()).not.toContain('重置本期额度')
  } finally { wrapper.unmount() }
})

it('labels spending after a manual reset and refreshes when the browser loses the reply', async () => {
  const row = { ...member, quota: { ...member.quota!, since: start } }
  const confirm = vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm' as never)
  const send = vi.spyOn(aiUsage, 'resetBudget').mockRejectedValue(new TypeError('offline'))
  const { wrapper, modal, button } = await edit(row)
  try {
    expect(modal.text()).toContain('本期上次重置于')
    await button().trigger('click')
    await flushPromises()
    expect(confirm.mock.calls[0]![0]).toContain('学生乙上次重置后已用 $0.01')
    expect(send).toHaveBeenCalledExactlyOnceWith(row)
    expect(wrapper.emitted('saved')).toHaveLength(1)
  } finally { wrapper.unmount() }
})
