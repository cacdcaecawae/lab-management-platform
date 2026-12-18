import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElDatePicker, ElSelect } from 'element-plus'
import { afterEach, expect, it, vi } from 'vitest'
import { systemApi, type AdminEvent, type EventPage } from '../api'
import SystemEvents from './SystemEvents.vue'

const single: AdminEvent = {
  id: 1, actor: '甲老师', actor_id: 1, target: '成员乙', target_id: 2, group: '一组', group_id: 1,
  at: '2026-12-16T16:05:01Z', action: 'budget', outcome: 'applied', batch: '',
  changes: [{ field: '上限', old: '$8.00', new: '$10.00' }, { field: '周期', old: '每周', new: '每月' }],
}
const batch = 'a'.repeat(24)
const events: EventPage = {
  count: 2, next: null, previous: null, groups: [{ id: 1, name: '一组' }], actions: { budget: 'AI 额度' },
  outcomes: { applied: '已生效', pending: '待同步', conflict: '冲突未修改', failed: '失败' },
  results: [single, { ...single, id: 3, batch, batch_label: '批量启用 AI', totals: { applied: 1, conflict: 1 } }],
}
afterEach(() => { vi.restoreAllMocks() })

it('shows before and after, loading batch members only on expansion', async () => {
  const read = vi.spyOn(systemApi, 'events').mockResolvedValueOnce(events).mockResolvedValue({
    ...events, results: [{ ...single, batch }, { ...single, batch, id: 2, outcome: 'conflict', changes: [], target: '成员丙', target_id: 3 }],
  })
  const page = mount(SystemEvents, { global: { plugins: [ElementPlus] } })
  try {
    await flushPromises()
    const rows = page.findAll('article > button')
    expect(rows[0]!.text()).toContain('$8.00 / 周 → $10.00 / 月')
    expect(rows[0]!.text()).toContain('00:05:01')
    expect(rows[1]!.text()).toContain('批量启用 AI')
    expect(rows[1]!.text()).toContain('1 人冲突未修改')
    await rows[0]!.trigger('click')
    expect(page.get('[aria-label="操作详情"]').text()).toContain('每周 → 每月')
    expect(read).toHaveBeenCalledTimes(1)
    await rows[1]!.trigger('click')
    await flushPromises()
    expect(read).toHaveBeenLastCalledWith({ batch, page: 1, page_size: 20 })
    expect(page.get('[aria-label="整批操作"]').text()).toContain('成员丙 #3')
    expect(page.find('[aria-label="操作详情"]').exists()).toBe(false)
    await rows[1]!.trigger('click')
    expect(page.find('[aria-label="整批操作"]').exists()).toBe(false)
  } finally { page.unmount() }
})

it('keeps actor and member separate and stops invalid calendar ranges', async () => {
  const read = vi.spyOn(systemApi, 'events').mockResolvedValue(events)
  const page = mount(SystemEvents, { global: { plugins: [ElementPlus] } })
  try {
    await flushPromises()
    await page.get('input[aria-label="操作人"]').setValue(' 甲老师 ')
    await page.get('input[aria-label="目标成员"]').setValue('#2')
    page.findAllComponents(ElSelect)[1]!.vm.$emit('update:modelValue', 'budget')
    const [start, end] = page.findAllComponents(ElDatePicker)
    start!.vm.$emit('update:modelValue', '2026-12-17')
    await flushPromises()
    expect(read).toHaveBeenLastCalledWith(expect.objectContaining({
      action: 'budget', from: '2026-12-17', actor: '甲老师', target: '#2', page: 1,
    }))
    read.mockClear()
    end!.vm.$emit('update:modelValue', '2026-12-16')
    await flushPromises()
    expect(page.text()).toContain('结束日期不能早于开始日期')
    expect(read).not.toHaveBeenCalled()
    end!.vm.$emit('update:modelValue', '2026-12-17')
    await flushPromises()
    expect(read).toHaveBeenCalledOnce()
  } finally { page.unmount() }
})
