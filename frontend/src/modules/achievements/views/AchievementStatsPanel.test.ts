// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { expect, it, vi } from 'vitest'
import AchievementStatsPanel from './AchievementStatsPanel.vue'

const stats = vi.hoisted(() => ({ list: vi.fn(), exportUrl: vi.fn().mockReturnValue('/filtered-export') }))
vi.mock('@/modules/achievements/api', () => ({ achievementStatsApi: stats }))

it('loads formal outcomes and exports the query that produced the displayed totals', async () => {
  stats.list.mockResolvedValue({
    by_year: [{ year: 2026, paper: 2, patent: 1, award: 1, software: 1, total: 5 }],
    by_member: [
      { user: { id: 102, name: '测试成员' }, paper: 2, patent: 0, award: 0, software: 0, total: 2 },
      { user: { id: 103, name: '测试成员' }, paper: 1, patent: 0, award: 0, software: 0, total: 1 },
    ],
    total: { paper: 2, patent: 1, award: 1, software: 1, total: 5 },
    status: 'formal',
  })
  const page = mount(AchievementStatsPanel, { global: { plugins: [ElementPlus] } })
  await flushPromises()
  expect(stats.list).toHaveBeenCalledWith({ status: 'formal' })
  expect(page.text()).toContain('全组去重总计：5 项')
  expect(page.text()).toContain('测试成员')
  expect(page.text()).toContain('成员 ID')
  expect(page.text()).toContain('102')
  expect(page.text()).toContain('103')
  expect(page.get('a').attributes('href')).toBe('/filtered-export')
  expect(stats.exportUrl).toHaveBeenCalledWith({ status: 'formal' })
  page.unmount()
})

it('allows equal years, drops invalid totals and coalesces keystrokes', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  stats.list.mockReset().mockResolvedValue({ by_year: [], by_member: [], total: { total: 4 } })
  const page = mount(AchievementStatsPanel, { global: { plugins: [ElementPlus] } })
  try {
    await flushPromises()
    const years = page.findAllComponents({ name: 'ElInputNumber' })
    for (const year of [2, 20, 202, 2026]) {
      years[0]!.vm.$emit('update:modelValue', year)
      await flushPromises()
    }
    expect(page.find('a').exists()).toBe(false)
    years[1]!.vm.$emit('update:modelValue', 2025)
    await flushPromises()
    await vi.advanceTimersByTimeAsync(350)
    expect(page.text()).toContain('结束年份不能早于开始年份')
    expect(page.text()).not.toContain('4 项')
    expect(stats.list).toHaveBeenCalledTimes(1)
    years[1]!.vm.$emit('update:modelValue', 2026)
    await flushPromises()
    await vi.advanceTimersByTimeAsync(350)
    expect(stats.list).toHaveBeenCalledTimes(2)
    expect(stats.exportUrl).toHaveBeenLastCalledWith({ status: 'formal', year_from: 2026, year_to: 2026 })
    expect(page.get('a').attributes('href')).toBe('/filtered-export')
  } finally {
    page.unmount()
    vi.useRealTimers()
  }
})
