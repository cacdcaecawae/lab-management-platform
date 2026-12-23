export function duration(ms: number) {
  const s = Math.round(ms / 1000)
  if (s < 60) return Math.max(s, 1) + ' 秒'
  if (s < 3600) return Math.floor(s / 60) + ' 分 ' + s % 60 + ' 秒'
  return Math.floor(s / 3600) + ' 小时 ' + Math.floor(s % 3600 / 60) + ' 分'
}
