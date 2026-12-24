export type UsageDay = { date: string; tokens: number; cost: number }
export type UsageHour = { tokens: number; cost: number }
export type ModelUse = { model: string; tokens: number; cost: number }

export const DAY = 86400000
// Calendar dates only: UTC arithmetic keeps them clear of the reader's own time zone.
export const dayTime = (date: string) => Date.parse(date + 'T00:00:00Z')
export const dayName = (time: number) => new Date(time).toISOString().slice(0, 10)
export const mondayOfDay = (time: number) => time - ((new Date(time).getUTCDay() + 6) % 7) * DAY

// Four blues by rank among the days with usage, so one huge day does not wash out the rest. The busiest is always the darkest.
export function levels(values: number[]) {
  const used = values.filter(v => v > 0).sort((a, b) => a - b)
  const cuts = [.45, .75, .92].map(q => used[Math.min(used.length - 1, Math.floor(q * used.length))] ?? 0)
  return (v: number) => v <= 0 ? 0 : 1 + cuts.filter(cut => v >= cut).length
}

// The last `count` days, quiet ones too, for a curve.
export function lastDays(days: UsageDay[], to: string, count: number): UsageDay[] {
  const by = new Map(days.map(d => [d.date, d]))
  return Array.from({ length: count }, (_, i) => dayName(dayTime(to) - (count - 1 - i) * DAY)).map(date => by.get(date) ?? { date, tokens: 0, cost: 0 })
}
export const shortDay = (date: string) => date.slice(5).replace('-', '/')

// The curve's ranges: today by the hour, up to this one, or a number of days.
export const spans = [[1, '今日'], [7, '近 7 天'], [30, '近 30 天'], [90, '近 90 天']] as const
export const curve = (use: { days: UsageDay[]; hours: UsageHour[] }, to: string, span: number): UsageHour[] =>
  span === 1 ? use.hours : lastDays(use.days, to, span)
export const curveLabels = (hours: number, to: string, span: number) => span === 1
  ? Array.from({ length: hours }, (_, i) => String(i).padStart(2, '0') + ':00')
  : lastDays([], to, span).map(d => shortDay(d.date))

export function sumSince(days: UsageDay[], to: string, count: number) {
  const from = dayName(dayTime(to) - (count - 1) * DAY)
  return days.reduce((sum, d) => d.date < from ? sum : { tokens: sum.tokens + d.tokens, cost: sum.cost + d.cost }, { tokens: 0, cost: 0 })
}
