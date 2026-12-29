<script setup lang="ts">
import { computed } from 'vue'

export interface WeekDay { key: string; label: string; count: number }
const props = defineProps<{ days: WeekDay[] }>()

// Each column is a day. Echoes share its centre and cross the baseline at both edges.
const traces = computed(() => Array.from({ length: 15 }, (_, line) => {
  const phase = line / 14
  return 'M0 36' + props.days.map(({ count }, i) => {
    const x = i * 100
    const height = count ? 19 + Math.min(4, count) * 3 : 2
    const a = height * (1 - phase * 1.55)
    const b = height * (0.3 + phase * 0.66)
    return ` C${x + 16} 36 ${x + 19} ${36 + b} ${x + 30} ${36 + b * .46}
      S${x + 42} ${36 - a} ${x + 50} ${36 - a}
      S${x + 61} ${36 + b * .54} ${x + 70} ${36 + b * .42}
      S${x + 84} 36 ${x + 100} 36`
  }).join('')
}))
</script>

<template>
  <section class="phase-line" aria-label="未来七天">
    <svg viewBox="0 0 700 72" preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient id="echo">
          <stop stop-color="var(--lab-spectrum-start)" />
          <stop offset=".5" stop-color="var(--lab-chart-1)" />
          <stop offset="1" stop-color="var(--lab-spectrum-end)" />
        </linearGradient>
      </defs>
      <path v-for="(trace, i) in traces" :key="i" :d="trace" fill="none" stroke="url(#echo)"
        :stroke-width="i ? 1 : 2" :opacity="i ? .24 : .95" vector-effect="non-scaling-stroke" />
    </svg>
    <ol>
      <li v-for="d in days" :key="d.key">
        <time :datetime="d.key">{{ d.label }} <b>{{ Number(d.key.slice(-2)) }}<span class="unit">日</span></b></time>
        <span v-if="d.count">{{ d.count }} 项</span>
      </li>
    </ol>
  </section>
</template>

<style scoped>
.phase-line {
  position: relative;
  font-size: var(--lab-caption);
  color: var(--lab-text-3);
}
svg {
  position: absolute;
  inset: 28px 0 auto;
  width: 100%;
  height: 72px;
  mask-image: linear-gradient(90deg, transparent, black 5%, black 95%, transparent);
}
ol {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  margin: 0;
  padding: 0;
  list-style: none;
}
li {
  display: flex;
  align-items: center;
  flex-direction: column;
  min-height: 120px;
}
li + li { border-left: 1px dashed color-mix(in srgb, var(--lab-text-3) 15%, transparent); }
time { display: flex; align-items: center; gap: 6px; line-height: 28px; }
b { color: var(--lab-text); font-size: var(--lab-heading); font-weight: 600; }
li:first-child time, span { color: var(--lab-selected-fg); font-weight: 500; }
li:first-child b {
  width: 28px;
  text-align: center;
  border-radius: 50%;
  color: var(--el-color-white);
  background: var(--el-color-primary);
}
li > span { margin-top: auto; }
.unit { position: absolute; width: 1px; height: 1px; clip-path: inset(50%); }
@media (prefers-reduced-motion: no-preference) {
  svg { animation: reveal .6s ease-out; }
  @keyframes reveal { from { opacity: 0; transform: scaleY(.25); } }
}
@media (max-width: 900px), (min-width: 1101px) and (max-width: 1180px) {
  time { flex-direction: column; gap: 0; line-height: 22px; }
  b { line-height: 26px; }
  li:first-child b { width: 26px; }
  svg { top: 46px; height: 52px; }
}
</style>
