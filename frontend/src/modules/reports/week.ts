import { ref } from 'vue'
import type { LocationQuery } from 'vue-router'
import type { WeeklyReportBrief } from '@/api/types'
import { labDate, toDateStr } from '@/utils/format'

type Listed = Pick<WeeklyReportBrief, 'id' | 'owner' | 'week_start'>
const SHOWN_KEY = 'lab.reports' // for this browser tab, so a reload in the middle of the round does not end it
const kept = (() => {
  try {
    return JSON.parse(sessionStorage.getItem(SHOWN_KEY) ?? '') as { lists: Listed[][]; at: LocationQuery }
  } catch {
    return null
  }
})()
/** The lists as the week page last showed them: 下一位 goes on within the one a report is in, so the unread ones have an end. */
export const shownLists = ref<Listed[][]>(kept?.lists ?? [])
/** The address it had then, so 返回 leads to the same week or member. */
export const shownAt = ref<LocationQuery>(kept?.at ?? {})
export function remember(lists: Listed[][], at: LocationQuery) {
  shownLists.value = lists.map((list) => list.map(({ id, owner, week_start }) => ({ id, owner, week_start })))
  shownAt.value = at
  sessionStorage.setItem(SHOWN_KEY, JSON.stringify({ lists: shownLists.value, at }))
}
/** The day and week of the last reminder: the server sends one a day. */
export const reminded = ref('')

// A report is due on Saturday. Its week is stored as the Monday before; all dates are YYYY-MM-DD.
const at = (date: string) => new Date(`${date}T12:00:00`)
export function shift(date: string, days: number): string {
  const d = at(date)
  d.setDate(d.getDate() + days)
  return toDateStr(d)
}
/** This week by the calendar, Monday to Sunday: what the pages call 本周. */
export const monday = (date: string) => shift(date, -((at(date).getDay() + 6) % 7))

/** The week a package of this date belongs to: Wednesday to Tuesday around one Saturday, so a late one stays put. */
export const weekOf = (date: string) => monday(shift(date, -2))
/** The latest week that is due: turns over on Saturday. */
export const dueWeek = (today: string) => monday(shift(today, -5))
export const saturday = (week: string) => shift(week, 5)

const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']
export const dayLabel = (date: string) => `${+date.slice(5, 7)}月${+date.slice(8, 10)}日`
export const weekLabel = (week: string) => `${dayLabel(saturday(week))}（${WEEKDAYS[at(saturday(week)).getDay()]}）`

/** 本周 · 12月26日, 上周 · 12月19日, then 12月12日. */
export function weekName(week: string): string {
  const now = monday(labDate())
  const word = week === now ? '本周' : week === shift(now, -7) ? '上周' : ''
  return (word && `${word} · `) + dayLabel(saturday(week))
}

/** Handed in for the first time after that week's Saturday. */
export const isLate = (r: { submitted_at: string | null; week_start: string }) => !!r.submitted_at && labDate(new Date(r.submitted_at)) > saturday(r.week_start)

/** 20261219 in 姓名_20261219_研究方向.7z, or '' when there is no real date. */
export function dateInName(name: string): string {
  for (const m of name.matchAll(/(?<!\d)(20\d\d)(\d\d)(\d\d)(?!\d)/g)) {
    const date = `${m[1]}-${m[2]}-${m[3]}`
    if (!Number.isNaN(at(date).getTime()) && toDateStr(at(date)) === date) return date
  }
  return ''
}
