<script setup lang="ts">
import { computed } from 'vue'
import { formatTokens, formatUSD } from '@/utils/format'
import { sumSince, type UsageDay } from './usageActivity'

// One large figure at most, the rest in small tiles (DESIGN.md 统计框). headline: the last 30 days are the large one;
// without it the page has its own above.
const props = defineProps<{ days: UsageDay[]; to: string; unpriced: number; who?: string; headline?: boolean }>()
const sums = computed(() => ([['今日', 1], ['近 7 天', 7], ['近 30 天', 30], ['近一年', 371]] as const).map(([name, n]) => {
  const { tokens, cost } = sumSince(props.days, props.to, n)
  const [, figure, unit] = /^([\d.,]+)(.*)$/.exec(formatTokens(tokens))!
  return { name, figure, unit, cost, lead: !!props.headline && n === 30 }
}).sort((a, b) => Number(b.lead) - Number(a.lead)))
</script>

<template>
  <dl class="sums" :class="{ headline }">
    <div v-for="s in sums" :key="s.name" :class="{ lead: s.lead }">
      <dt>{{ who ? who + ' · ' + s.name : s.name }}<template v-if="s.lead"> Token</template></dt>
      <dd>{{ s.figure }}<small v-if="s.unit">{{ s.unit }}</small></dd>
      <dd class="money">{{ formatUSD(s.cost) }}<span v-if="unpriced && s.name === '近一年'"> · {{ unpriced.toLocaleString('zh-CN') }} 次未计价</span></dd>
    </div>
  </dl>
</template>

<style scoped>
/* One row: the large figure first when there is one, then a tile each. Label, figure and cost share their lines across it. */
.sums { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; margin: 0; font-variant-numeric: tabular-nums; }
.sums.headline { grid-template-columns: minmax(0, 1.4fr) repeat(3, minmax(0, 1fr)); }
.sums > div { display: grid; align-content: center; gap: 2px; padding: 10px 14px; border-radius: var(--lab-radius); background: var(--lab-bg-card); box-shadow: var(--lab-shadow-card); }
dt, .money { color: var(--lab-text-3); font-size: var(--lab-caption); }
dd { margin: 0; overflow-wrap: anywhere; }
dd:not(.money) { font-size: var(--lab-heading); font-weight: 600; line-height: 28px; }
dd small { margin-left: 2px; font-size: var(--el-font-size-base); font-weight: normal; }
.sums > .lead { padding-inline: 0; background: none; box-shadow: none; }
.lead dd:not(.money) { font-size: var(--lab-stat); }
@container (max-width: 520px) {
   .sums, .sums.headline { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .sums > .lead { padding: 10px 12px; }
  .sums > div { padding-inline: 12px; }
}

</style>
