<script setup lang="ts">
// A year of usage as squares: a day each, or a column a week filled by its share of the busiest one.
import { computed, onBeforeUnmount, onMounted, ref, useTemplateRef, watch } from 'vue'
import { Grid } from '@element-plus/icons-vue'
import { formatTokens, formatUSD } from '@/utils/format'
import { DAY, dayName, dayTime, levels, mondayOfDay, type UsageDay } from './usageActivity'

const props = defineProps<{ title: string; days: UsageDay[]; to: string; pickable?: boolean }>()
const day = defineModel<string>('day', { default: '' })
const modes = [['day', '每天'], ['week', '每周'], ['total', '累计总量']] as const
const mode = ref<'day' | 'week' | 'total'>('day')
const root = useTemplateRef('root')
const width = ref(720)
const hover = ref<number>()

// Too narrow for a year of readable squares: the latest weeks stay.
const weeks = computed(() => Math.max(8, Math.min(53, Math.floor(width.value / 13))))
const pitch = computed(() => Math.min(22, width.value / weeks.value))
const size = computed(() => pitch.value - Math.max(2, pitch.value * .18))
const end = computed(() => dayTime(props.to))
const firstWeek = computed(() => mondayOfDay(end.value) - 52 * 7 * DAY)
const start = computed(() => mondayOfDay(end.value) - (weeks.value - 1) * 7 * DAY)
const byDate = computed(() => new Map(props.days.map(d => [d.date, d])))
const level = computed(() => levels(props.days.map(d => d.tokens)))
const none = { tokens: 0, cost: 0 }

const columns = computed(() => {
  let run = { ...none }
  const all = Array.from({ length: 53 }, (_, w) => {
    const sum = { ...none }
    for (let d = 0; d < 7; d++) {
      const used = byDate.value.get(dayName(firstWeek.value + (w * 7 + d) * DAY)) ?? none
      sum.tokens += used.tokens
      sum.cost += used.cost
    }
    run = { tokens: run.tokens + sum.tokens, cost: run.cost + sum.cost }
    return mode.value === 'total' ? run : sum
  })
  return all.slice(53 - weeks.value)
})
const peak = computed(() => Math.max(1, ...columns.value.map(c => c.tokens)))
const last = computed(() => mode.value === 'day' ? Math.round((end.value - start.value) / DAY) : weeks.value - 1)

const cells = computed(() => Array.from({ length: weeks.value * 7 }, (_, i) => {
  const week = Math.floor(i / 7)
  const row = i % 7
  const at = { key: i, x: week * pitch.value, y: row * pitch.value }
  if (mode.value === 'day') {
    const date = dayName(start.value + i * DAY)
    return i > last.value ? null : { ...at, date, level: level.value(byDate.value.get(date)?.tokens ?? 0), on: hover.value === i }
  }
  const { tokens } = columns.value[week]!
  const filled = tokens > 0 && 7 - row <= Math.max(1, Math.round(7 * tokens / peak.value))
  return { ...at, date: '', level: filled ? 3 : 0, on: hover.value === week }
}).filter(c => c !== null))

const months = computed(() => {
  const found: { x: number; name: string }[] = []
  for (let w = 0; w < weeks.value; w++) {
    const sunday = new Date(start.value + (w * 7 + 6) * DAY)
    if (w && sunday.getUTCDate() > 7) continue
    if (w && (w - found.at(-1)!.x / pitch.value) < 2.5) found.pop()
    if (w < weeks.value - 1) found.push({ x: w * pitch.value, name: sunday.getUTCMonth() + 1 + '月' })
  }
  return found
})

const cn = (time: number, year = false) => {
  const d = new Date(time)
  return (year ? d.getUTCFullYear() + '年' : '') + (d.getUTCMonth() + 1) + '月' + d.getUTCDate() + '日'
}
function describe(i: number) {
  if (mode.value === 'day') {
    const time = start.value + i * DAY
    return { when: cn(time), ...(byDate.value.get(dayName(time)) ?? none) }
  }
  const week = cn(start.value + i * 7 * DAY, true) + '起的一周'
  return { when: mode.value === 'total' ? '累计至 ' + week : week, ...columns.value[i]! }
}
const tip = computed(() => {
  if (hover.value == null) return
  const week = mode.value === 'day' ? Math.floor(hover.value / 7) : hover.value
  const row = mode.value === 'day' ? hover.value % 7 : 0
  const x = (week + .5) * pitch.value
  // Held inside the card at both ends, above the square it names.
  return { ...describe(hover.value), x: Math.max(88, Math.min(width.value - 88, x)), y: row * pitch.value - 8 }
})
const current = computed(() => hover.value ?? last.value)
const spoken = computed(() => {
  const at = describe(Math.min(current.value, last.value))
  return at.when + '，' + formatTokens(at.tokens) + ' 个 Token，' + formatUSD(at.cost)
})

// A finger has no hover: its first tap on a square shows the numbers, the next one picks the day.
let reading = false
function point(event: PointerEvent) {
  const before = hover.value
  const box = root.value!.getBoundingClientRect()
  const week = Math.floor((event.clientX - box.left) / pitch.value)
  const row = Math.floor((event.clientY - box.top) / pitch.value)
  const i = mode.value === 'day' ? week * 7 + row : week
  hover.value = week < 0 || week >= weeks.value || row < 0 || row > 6 || i > last.value ? undefined : i
  if (event.type === 'pointerdown') reading = event.pointerType !== 'mouse' && hover.value !== before
}
function move(by: number) { hover.value = Math.max(0, Math.min(last.value, current.value + by)) }
function key(event: KeyboardEvent) {
  const step = mode.value === 'day' ? 7 : 1
  const by = { ArrowLeft: -step, ArrowRight: step, ArrowUp: -1, ArrowDown: 1 }[event.key]
  reading = false
  if (by) move(by)
  else if (event.key === 'Enter' || event.key === ' ') { hover.value = current.value; pick() }
  else if (event.key === 'Escape') hover.value = undefined
  else return
  event.preventDefault()
}
function pick() {
  if (!props.pickable || mode.value !== 'day' || hover.value == null || reading) return
  const date = dayName(start.value + hover.value * DAY)
  day.value = day.value === date ? '' : date
}

let observer: ResizeObserver
onMounted(() => {
  observer = new ResizeObserver(([entry]) => { if (entry?.contentRect.width) width.value = entry.contentRect.width })
  observer.observe(root.value!)
})
onBeforeUnmount(() => observer.disconnect())
watch([mode, weeks, () => props.days], () => { hover.value = undefined })
</script>

<template>
  <section class="activity">
    <header>
      <h2><el-icon class="usage-icon small" style="--usage-color: var(--lab-chart-1)" aria-hidden="true"><Grid /></el-icon>{{ title }}<slot name="title" /></h2>
      <div class="modes" role="group" aria-label="显示方式">
        <button v-for="[value, name] in modes" :key="value" type="button" :aria-pressed="mode === value" @click="mode = value">{{ name }}</button>
      </div>
    </header>
    <div ref="root" class="squares" :class="{ pickable: pickable && mode === 'day' }" role="slider" tabindex="0" :aria-label="title"
      :aria-valuemin="0" :aria-valuemax="last" :aria-valuenow="Math.min(current, last)" :aria-valuetext="spoken"
      @pointermove="point" @pointerdown="point" @pointerleave="$event.pointerType === 'mouse' && (hover = undefined)" @pointercancel="hover = undefined"
      @click="pick" @keydown="key" @blur="hover = undefined">
      <svg :width="weeks * pitch" :height="7 * pitch + 22" aria-hidden="true">
        <rect v-for="c in cells" :key="c.key" :x="c.x" :y="c.y" :width="size" :height="size" :rx="size * .26"
          :data-level="c.level" :class="{ on: c.on, picked: c.date && c.date === day }" />
        <text v-for="m in months" :key="m.x" :x="m.x" :y="7 * pitch + 17">{{ m.name }}</text>
      </svg>
      <div v-if="tip" class="tip" :style="{ left: tip.x + 'px', top: tip.y + 'px' }" aria-hidden="true">
        <b>{{ tip.when }}</b>
        <span>{{ formatTokens(tip.tokens) }} 个 Token</span>
        <span v-if="tip.tokens" class="money">{{ formatUSD(tip.cost) }}</span>
      </div>
    </div>
  </section>
</template>

<style scoped>
.activity { min-width: 0; max-width: 1166px; font-variant-numeric: tabular-nums; }
header { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 4px 16px; margin-bottom: 12px; }
h2 { display: flex; align-items: center; gap: 8px; margin: 0; font-size: var(--lab-heading); }
.modes { display: flex; gap: 4px; margin-inline: -8px; }
.modes button { border: 0; background: none; font: inherit; color: var(--lab-text-3); cursor: pointer; padding: 6px 8px; border-radius: var(--lab-radius); }
.modes button:hover, .modes button[aria-pressed="true"] { color: var(--lab-text); }
.modes button[aria-pressed="true"] { font-weight: 500; }
.squares { position: relative; touch-action: pan-y; border-radius: var(--lab-radius); }
.squares:focus-visible { outline: 2px solid var(--lab-selected-fg); outline-offset: 6px; }
.pickable { cursor: pointer; }
svg { display: block; max-width: 100%; overflow: visible; }
text { fill: var(--lab-text-3); font-size: var(--lab-caption); }
rect { fill: var(--lab-bg); transition: fill .15s; }
rect[data-level="1"] { fill: color-mix(in srgb, var(--lab-chart-1) 20%, var(--lab-bg-card)); }
rect[data-level="2"] { fill: color-mix(in srgb, var(--lab-chart-1) 55%, var(--lab-bg-card)); }
rect[data-level="3"] { fill: var(--lab-chart-1); }
rect[data-level="4"] { fill: color-mix(in srgb, var(--lab-chart-1) 62%, black); }
rect.on[data-level="0"] { fill: color-mix(in srgb, var(--lab-chart-1) 14%, var(--lab-bg)); }
rect.on[data-level="3"] { fill: color-mix(in srgb, var(--lab-chart-1) 72%, black); }
rect.picked { stroke: var(--lab-text); stroke-width: 2; }
.tip {
  position: absolute; transform: translate(-50%, -100%); display: grid; gap: 2px; padding: 8px 14px; border-radius: 14px; white-space: nowrap;
  background: var(--lab-text); color: var(--lab-bg-card); font-size: var(--lab-caption); pointer-events: none; z-index: 5;
}
.tip b { font-weight: 600; }
.tip .money { opacity: .72; }
@media (max-width: 768px) { .modes button { min-height: 44px; } }
@media (prefers-reduced-motion: reduce) { rect { transition: none; } }
</style>
