import { expect, it } from 'vitest'
import { dateInName, dueWeek, isLate, monday, weekOf } from './week'

// 2026-12-19 and 2026-12-26 are Saturdays; a week is named by its Monday.
it('puts the date of a package into the week of its Saturday, a late one included', () => {
  expect(['2026-12-16', '2026-12-19', '2026-12-20', '2026-12-22'].map(weekOf)).toEqual(Array(4).fill('2026-12-14')) // Wednesday to Tuesday
  expect(weekOf('2026-12-23')).toBe('2026-12-21')
})
it('turns to a new week on Monday, and calls it due on Saturday', () => {
  expect(['2026-12-20', '2026-12-21', '2026-12-27'].map(monday)).toEqual(['2026-12-14', '2026-12-21', '2026-12-21'])
  expect(['2026-12-25', '2026-12-26', '2027-01-01'].map(dueWeek)).toEqual(['2026-12-14', '2026-12-21', '2026-12-21'])
})
it('is late from the Sunday on, by the time in China', () => {
  const at = (submitted_at: string) => isLate({ submitted_at, week_start: '2026-12-14' })
  expect([at('2026-12-19T15:59:00Z'), at('2026-12-19T16:01:00Z')]).toEqual([false, true])
})
it('reads only a real date from a file name', () => {
  expect(['张三_20261219_相控阵.zip', '20261399.zip', '周报.zip', '1202612190.zip'].map(dateInName)).toEqual(['2026-12-19', '', '', ''])
})
