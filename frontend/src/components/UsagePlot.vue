<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId, useTemplateRef, watch } from 'vue'
import { formatTokens, formatUSD } from '@/utils/format'
import type { UsageMetric } from '@/api/types'

const props = withDefaults(defineProps<{
  title: string; labels: string[]; metric: UsageMetric; height?: number; fill?: boolean // fill: as tall as its place in a flex column
  lines: { name: string; color: string; values: number[] }[]
}>(), { height: 194 })
const root = useTemplateRef('root')
const fade = useId()
const width = ref(440)
const top = 12
const tall = ref(0)
const height = computed(() => props.fill && tall.value ? tall.value : props.height)
const bottom = computed(() => height.value - 28)
const last = computed(() => props.labels.length - 1)
const left = computed(() => props.metric === 'cost' ? 74 : 52)
const span = computed(() => width.value - left.value - 24)
const selected = ref<number>()
const index = computed(() => selected.value ?? last.value)
const value = (v: number) => props.metric === 'cost' ? formatUSD(v) : formatTokens(v)
const axis = new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 2 })
const step = computed(() => {
  const max = Math.max(...props.lines.flatMap(l => l.values))
  if (max <= 0) return props.metric === 'cost' ? .01 : 1
  const magnitude = 10 ** Math.floor(Math.log10(max / 4))
  return Math.ceil(max / 4 / magnitude) * magnitude
})
const x = (i: number) => left.value + (last.value ? span.value * i / last.value : span.value / 2)
const y = (n: number) => bottom.value - (bottom.value - top) * n / (4 * step.value)
const ticks = computed(() => {
  const stride = Math.max(1, Math.ceil(52 * last.value / Math.max(1, span.value)))
  const n = Math.floor(last.value / stride)
  return n > 0 ? Array.from({ length: n + 1 }, (_, i) => Math.round(last.value * i / n)) : [0]
})
function path(values: number[]) {
  return values.map((v, i) => {
    if (!i) return 'M' + x(i) + ' ' + y(v)
    const half = (x(i - 1) + x(i)) / 2
    return 'C' + half + ' ' + y(values[i - 1]!) + ' ' + half + ' ' + y(v) + ' ' + x(i) + ' ' + y(v)
  }).join(' ')
}
function show(event: PointerEvent) {
  const fraction = (event.clientX - root.value!.getBoundingClientRect().left - left.value) / span.value
  selected.value = Math.round(Math.max(0, Math.min(1, fraction)) * last.value)
}
function move(delta: number) { selected.value = Math.max(0, Math.min(last.value, index.value + delta)) }
const text = computed(() => [props.labels[index.value], ...props.lines.map(line =>
  line.name + ' ' + value(line.values[index.value] ?? 0))].join('，'))
let observer: ResizeObserver
onMounted(() => {
  observer = new ResizeObserver(([entry]) => { if (entry?.contentRect.width) { width.value = entry.contentRect.width; tall.value = entry.contentRect.height } })
  observer.observe(root.value!)
})
onBeforeUnmount(() => observer.disconnect())
watch(() => props.labels, () => { selected.value = undefined })
</script>

<template>
  <div ref="root" class="plot" :class="{ fill }" role="slider" :aria-label="title" tabindex="0"
    :aria-valuemin="0" :aria-valuemax="last" :aria-valuenow="index" :aria-valuetext="text"
    @keydown.left.prevent="move(-1)" @keydown.right.prevent="move(1)" @keydown.home.prevent="selected = 0"
    @keydown.end.prevent="selected = last" @keydown.esc="selected = undefined" @blur="selected = undefined"
    @focus="selected ??= last" @pointerdown="show" @pointermove="show"
    @pointerleave="($event.pointerType === 'mouse') && (selected = undefined)">
    <svg :width="width" :height="height" aria-hidden="true">
      <defs v-if="lines.length === 1">
        <linearGradient :id="fade" x2="0" y2="1">
          <stop :stop-color="lines[0]!.color" stop-opacity=".24" />
          <stop offset="1" :stop-color="lines[0]!.color" stop-opacity=".02" />
        </linearGradient>
      </defs>
      <g v-for="n in [0,1,2,3,4]" :key="n">
        <line :x1="left" :x2="left + span" :y1="y(step*n)" :y2="y(step*n)" />
        <text :x="left - 8" :y="y(step*n) + 4" text-anchor="end">
          {{ metric === 'tokens' ? formatTokens(step*n) : step < 1 ? formatUSD(step*n) : '$' + axis.format(step*n) }}
        </text>
      </g>
      <text v-for="i in ticks" :key="i" :x="x(i)" :y="height - 5" text-anchor="middle">{{ labels[i] }}</text>
      <g v-for="(line, k) in lines" :key="k" :style="{color:line.color}">
        <path v-if="lines.length === 1" :d="path(line.values) + ' L' + x(last) + ' ' + bottom + ' H' + x(0) + ' Z'"
          :fill="'url(#' + fade + ')'" />
        <path :d="path(line.values)" fill="none" stroke="currentColor" stroke-width="2.25" stroke-linejoin="round" />
        <circle v-for="(v, i) in line.values" :key="i" :cx="x(i)" :cy="y(v)" :r="selected === i ? 5 : last > 14 ? 0 : 3.5"
          fill="currentColor" stroke="var(--lab-bg-card)" />
      </g>
      <line v-if="selected != null" class="cursor" :x1="x(index)" :x2="x(index)" :y1="top" :y2="bottom" />
    </svg>
    <div v-if="selected != null" class="tooltip" :class="{ right: index < last / 2 }" aria-hidden="true">
      <b>{{ labels[index] }}</b>
      <div v-for="(line,k) in lines" :key="k">
        <span><i :style="{ background: line.color }" />{{ line.name }}</span><b>{{ value(line.values[index] ?? 0) }}</b>
      </div>
    </div>
  </div>
</template>

<style scoped>
.plot { position: relative; touch-action: pan-y; margin-top: 8px; min-width: 0; cursor: crosshair; }
.fill { flex: 1; min-height: clamp(196px, 25vh, 268px); }
.fill svg { position: absolute; }
svg { display: block; max-width: 100%; }
text { fill: var(--lab-text-3); font-size: var(--lab-caption); }
line { stroke: var(--lab-border); stroke-dasharray: 3 4; }
.cursor { stroke: var(--lab-text-3); }
.tooltip {
  position: absolute; top: 4px; left: 4px; max-width: 90%; padding: 8px 12px; background: var(--lab-bg-card);
  box-shadow: var(--lab-composer-shadow); border: 1px solid var(--lab-border); border-radius: var(--lab-radius-inner);
  font-size: var(--lab-caption); pointer-events: none; overflow-wrap: anywhere;
}
.tooltip.right { left: auto; right: 4px; }
.tooltip div { display: flex; justify-content: space-between; gap: 12px; margin-top: 4px; }
i { display: inline-block; border-radius: 50%; width: 8px; height: 8px; margin-right: 8px; }
</style>
