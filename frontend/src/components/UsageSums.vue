<script setup lang="ts">
import { computed } from 'vue'
import { Calendar, Coin, DataLine, Sunny } from '@element-plus/icons-vue'
import { formatTokens, formatUSD } from '@/utils/format'
import { sumSince, type UsageDay } from './usageActivity'

const props = defineProps<{ days: UsageDay[]; to: string; unpriced: number; who?: string }>()
const sums = computed(() => ([['今日', 1, Sunny, 4], ['近 7 天', 7, Calendar, 1], ['近 30 天', 30, DataLine, 3], ['近一年', 371, Coin, 2]] as const).map(([name, n, icon, hue]) => {
  const { tokens, cost } = sumSince(props.days, props.to, n)
  const [, figure, unit] = /^([\d.,]+)(.*)$/.exec(formatTokens(tokens))!
  return { name, figure, unit, cost, icon, tint: `var(--lab-chart-${hue})` }
}))
</script>

<template>
  <dl class="sums">
    <div v-for="s in sums" :key="s.name" :style="{ '--usage-color': s.tint }">
      <el-icon class="usage-icon" aria-hidden="true"><component :is="s.icon" /></el-icon>
      <dt>{{ who ? who + ' · ' + s.name : s.name }}</dt>
      <dd>{{ s.figure }}<small v-if="s.unit">{{ s.unit }}</small></dd>
      <dd class="money">{{ formatUSD(s.cost) }}<span v-if="unpriced && s.name === '近一年'"> · {{ unpriced.toLocaleString('zh-CN') }} 次未计价</span></dd>
    </div>
  </dl>
</template>

<style scoped>
.sums { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 20px 24px; margin: 0; font-variant-numeric: tabular-nums; }
.sums > div { display: grid; grid-template-columns: auto minmax(0, 1fr); column-gap: 12px; align-content: start; }
.sums > div > * { grid-column: 2; }
.sums .usage-icon { grid-column: 1; grid-row: 1 / 4; }
dt, .money { color: var(--lab-text-3); font-size: var(--lab-caption); }
dd { margin: 2px 0 0; font-size: var(--lab-display); font-weight: 700; line-height: 1.25; overflow-wrap: anywhere; }
dd small { margin-left: 3px; font-size: var(--lab-heading); font-weight: 600; }
.sums .money { font-size: var(--lab-caption); font-weight: normal; }
@media (max-width: 768px) {
  .sums { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 20px 16px; }
}
@media (max-width: 420px) {
  .sums { column-gap: 8px; }
  .sums > div { column-gap: 8px; }
  .sums .usage-icon { width: 28px; height: 28px; border-radius: 9px; font-size: 16px; }
}
</style>
