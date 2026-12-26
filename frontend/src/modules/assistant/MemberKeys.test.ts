import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElInput, ElMessageBox } from 'element-plus'
import { afterEach, expect, it, vi } from 'vitest'
import FormDialog from '@/components/FormDialog.vue'
import { codex, type Grant } from '@/modules/codex/api'
import MemberKeys from './MemberKeys.vue'

const start = '2026-12-23T21:00:00+08:00'
const end = '2026-12-28T00:00:00+08:00'
const member: Grant = {
  id: 3, name: '学生乙', active: true, issued: true, revision: 'v1', needs_refresh: false,
  sync_pending: false, operator_required: false, missing: false, reset_at: null,
  enabled: true, quota: { period: 'week', amount: 10, used: .01, reset: end }, usage: null,
  reset_window: { start, end, used: .01 },
}

async function edit(row: Grant) {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  const wrapper = mount(MemberKeys, { props: { rows: [row], failures: {} }, global: { plugins: [ElementPlus] } })
  await wrapper.get('[aria-label="调整额度"]').trigger('click')
  await flushPromises()
  const modal = wrapper.getComponent(FormDialog)
  const button = () => modal.findAll('button').find(b => b.text() === '重置本期额度')!
  return { wrapper, modal, button }
}
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })

it('only resets the confirmed saved window and requests a refresh even for uncertain results', async () => {
  const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValueOnce('cancel').mockResolvedValue('confirm' as never)
  const send = vi.spyOn(codex, 'resetBudget').mockResolvedValue({ synced: false })
  const change = vi.spyOn(codex, 'change')
  const { wrapper, modal, button } = await edit(member)
  try {
    const amount = modal.getComponent(ElInput)
    amount.vm.$emit('update:modelValue', '100')
    await flushPromises()
    expect(button().element.disabled).toBe(true)
    expect(modal.text()).toContain('保存或撤销修改后')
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
  const send = vi.spyOn(codex, 'resetBudget').mockRejectedValue(new TypeError('offline'))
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
