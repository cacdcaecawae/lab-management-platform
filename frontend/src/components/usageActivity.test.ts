import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ModelShares from './ModelShares.vue'
import UsageActivity from './UsageActivity.vue'
import { curve, curveLabels, lastDays, levels, sumSince } from './usageActivity'

const to = '2026-12-23' // a Wednesday
const days = [
  { date: '2025-12-22', tokens: 5, cost: 1 }, // the first square of the year
  { date: '2026-12-17', tokens: 10, cost: 2 },
  { date: '2026-12-22', tokens: 30, cost: 3 },
  { date: to, tokens: 1000, cost: 4 },
]

it('sums whole days up to today and keeps the quiet days of a curve', () => {
  expect(sumSince(days, to, 1)).toEqual({ tokens: 1000, cost: 4 })
  expect(sumSince(days, to, 7)).toEqual({ tokens: 1040, cost: 9 })
  expect(sumSince(days, to, 6)).toEqual({ tokens: 1030, cost: 7 })
  expect(sumSince(days, to, 365)).toEqual({ tokens: 1040, cost: 9 })
  expect(lastDays(days, to, 3).map(d => [d.date, d.tokens])).toEqual([['2026-12-21', 0], ['2026-12-22', 30], [to, 1000]])
  const hours = [{ tokens: 0, cost: 0 }, { tokens: 1000, cost: 4 }]
  expect(curve({ days, hours }, to, 1)).toEqual(hours)
  expect(curveLabels(2, to, 1)).toEqual(['00:00', '01:00'])
  expect(curveLabels(0, '2026-03-01', 3)).toEqual(['02/27', '02/28', '03/01'])
})

it('shades days by rank, so one huge day does not wash out the rest', () => {
  const level = levels([0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 1e9])
  expect([0, 1, 4, 5, 7, 8, 9, 1e9].map(level)).toEqual([0, 1, 1, 2, 2, 3, 3, 4])
  expect(levels([])(0)).toBe(0)
  expect(levels([7])(7)).toBe(4) // the first day of a new member
})

it('lists five rows of models at most and keeps the rest in the total', () => {
  const models = [5, 40, 1, 30, 10, 14].map((tokens, i) => ({ model: 'test/m' + i, tokens, cost: 0 }))
  const show = (count: number) => mount(ModelShares, { props: { models: models.slice(0, count), names: new Map([['test/m1', 'One']]) }, global: { plugins: [ElementPlus] } })
  const rows = (count: number) => show(count).findAll('li').map(li => li.get('span').text() + ' ' + li.get('b').text())
  expect(rows(6)).toEqual(['One 40%', 'm3 30%', 'm5 14%', 'm4 10%', '其他 2 个模型 6%'])
  expect(show(6).get('.ring').text()).toContain('100')
  expect(show(6).findAll('li span').at(-1)!.attributes('title')).toBe('m0、m2')
  expect(rows(5)).toHaveLength(5)
  expect(rows(5).join()).not.toContain('其他')
  expect(rows(0)).toEqual([])
  const unknown = mount(ModelShares, { props: { models: null, names: new Map() }, global: { plugins: [ElementPlus] } })
  expect(unknown.text()).toContain('模型占比暂不可用')
})

let resize: (width: number) => void
beforeEach(() => vi.stubGlobal('ResizeObserver', class {
  constructor(callback: (entries: { contentRect: { width: number } }[]) => void) { resize = width => callback([{ contentRect: { width } }]) }
  observe() {}
  disconnect() {}
}))
afterEach(() => vi.unstubAllGlobals())
const show = (props = {}) => mount(UsageActivity, { props: { title: 'Token 活动', days, to, ...props }, global: { plugins: [ElementPlus] } })

it('draws 53 weeks up to today and reads every square by keyboard', async () => {
  const wrapper = show({ pickable: true })
  const squares = wrapper.get('.squares')
  expect(wrapper.findAll('rect')).toHaveLength(52 * 7 + 3)
  expect(wrapper.findAll('rect[data-level="0"]')).toHaveLength(52 * 7 + 3 - 4)
  expect(squares.attributes('aria-valuetext')).toBe('12月23日，1,000 个 Token，$4.00')
  await squares.trigger('keydown', { key: 'Enter' }) // the day just read out
  expect(wrapper.emitted('update:day')).toEqual([[to]])
  await squares.trigger('keydown', { key: 'ArrowRight' })
  expect(squares.attributes('aria-valuetext')).toContain('12月23日') // nothing after today
  await squares.trigger('keydown', { key: 'ArrowUp' })
  expect(wrapper.get('.tip').text()).toContain('12月22日')
  await squares.trigger('keydown', { key: 'Enter' })
  expect(wrapper.emitted('update:day')).toEqual([[to], ['2026-12-22']])
  expect(wrapper.findAll('rect.picked')).toHaveLength(1)
  await squares.trigger('keydown', { key: 'Enter' })
  expect(wrapper.emitted('update:day')!.at(-1)).toEqual(['']) // picking it again shows every day
  wrapper.unmount()
})

it('adds up by week and in total, where no single day can be picked', async () => {
  const wrapper = show({ pickable: true })
  const squares = wrapper.get('.squares')
  await wrapper.findAll('.modes button')[1]!.trigger('click')
  expect(squares.attributes('aria-valuetext')).toBe('2026年12月21日起的一周，1,030 个 Token，$7.00')
  await wrapper.findAll('.modes button')[2]!.trigger('click')
  expect(squares.attributes('aria-valuetext')).toBe('累计至 2026年12月21日起的一周，1,045 个 Token，$10.00')
  await squares.trigger('keydown', { key: 'Enter' })
  expect(wrapper.emitted('update:day')).toBeUndefined()
  wrapper.unmount()
})

it('keeps the latest weeks on a narrow screen, and the total still counts the year', async () => {
  const wrapper = show()
  await wrapper.findAll('.modes button')[1]!.trigger('click')
  await wrapper.get('.squares').trigger('keydown', { key: 'ArrowUp' })
  expect(wrapper.find('.tip').exists()).toBe(true)
  resize(260)
  await wrapper.vm.$nextTick()
  expect(wrapper.find('.tip').exists()).toBe(false) // the same place is another week now
  await wrapper.findAll('.modes button')[0]!.trigger('click')
  expect(wrapper.findAll('rect')).toHaveLength(19 * 7 + 3)
  await wrapper.findAll('.modes button')[2]!.trigger('click')
  expect(wrapper.get('.squares').attributes('aria-valuetext')).toContain('1,045 个 Token')
  wrapper.unmount()
})

it('shows the numbers at the first tap and picks the day at the second', async () => {
  const wrapper = show({ pickable: true })
  const squares = wrapper.get('.squares')
  const pitch = 720 / 53
  const at = { clientX: 52.5 * pitch, clientY: 1.5 * pitch, pointerType: 'touch' }
  const tap = async () => {
    const down = new Event('pointerdown', { bubbles: true })
    squares.element.dispatchEvent(Object.assign(down, at))
    await squares.trigger('click')
  }
  await tap()
  expect(wrapper.get('.tip').text()).toContain('12月22日')
  expect(wrapper.emitted('update:day')).toBeUndefined()
  await tap()
  expect(wrapper.emitted('update:day')).toEqual([['2026-12-22']])
  await squares.trigger('pointercancel') // the finger scrolls the page
  expect(wrapper.find('.tip').exists()).toBe(false)
  wrapper.unmount()
})
