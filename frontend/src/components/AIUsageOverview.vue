<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowRight } from '@element-plus/icons-vue'
import { errorMessage } from '@/utils/errors'
import { formatTokens, formatUSD } from '@/utils/format'
import type { UsageMetric } from '@/api/types'
import ModelShares from '@/components/ModelShares.vue'
import QuotaMeter from '@/components/QuotaMeter.vue'
import UsageActivity from '@/components/UsageActivity.vue'
import UsagePlot from '@/components/UsagePlot.vue'
import UsageSums from '@/components/UsageSums.vue'
import { curve, curveLabels, DAY, dayTime, spans, sumSince, type ModelUse, type UsageDay, type UsageHour } from '@/components/usageActivity'
import { aiUsage, type Dashboard } from '@/api/aiUsage'
import AIAccountPool from './AIAccountPool.vue'

const props = defineProps<{ reload: number; groups?: { id: string; name: string }[]; loadNames?: () => Promise<Map<string, string>> }>()
const groupId = defineModel<string>('groupId', { default: '' })
const site = computed(() => !!props.groups && !groupId.value)
const scope = computed(() => site.value ? '全站' : '全组')
const loading = ref(false)
const failure = ref('')
const data = ref<Dashboard>()
const span = ref(30)
const metric = ref<UsageMetric>('tokens')
// Nobody: the group. One: their squares, models and curve. More: their curves side by side.
const chosen = ref<number[]>([])
const names = ref(new Map<string, string>())
if (props.loadNames) void props.loadNames().then(map => { names.value = map })
watch(groupId, () => { chosen.value = [] })

watch(() => props.reload, async (_, __, cleanup) => {
  const controller = new AbortController()
  cleanup(() => controller.abort())
  failure.value = ''
  loading.value = true
  try {
    const next = await aiUsage.dashboard(controller.signal, !!props.groups)
    if (controller.signal.aborted) return
    data.value = next
    chosen.value = chosen.value.filter(id => next.members?.some(m => m.id === id))
  } catch (err) {
    if (!controller.signal.aborted) failure.value = errorMessage(err)
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}, { immediate: true })

const to = computed(() => data.value?.to ?? '')
const members = computed(() => (data.value?.members ?? []).filter(m => !groupId.value || m.group_id === groupId.value))
const value = (n: number) => metric.value === 'cost' ? formatUSD(n) : formatTokens(n)
const color = (i: number) => 'var(--lab-chart-' + (i + 1) + ')'
function merge<T extends { tokens: number; cost: number }>(rows: T[], key: (row: T) => string) {
  const all = new Map<string, T>()
  for (const row of rows) {
    const sum = all.get(key(row))
    all.set(key(row), sum ? { ...sum, tokens: sum.tokens + row.tokens, cost: sum.cost + row.cost } : row)
  }
  return [...all.values()]
}
const group = computed(() => ({
  days: merge<UsageDay>(members.value.flatMap(m => m.days), d => d.date).sort((a, b) => a.date.localeCompare(b.date)),
  hours: members.value.reduce<UsageHour[]>((sum, m) => m.hours.map((h, i) =>
    ({ tokens: h.tokens + (sum[i]?.tokens ?? 0), cost: h.cost + (sum[i]?.cost ?? 0) })), []),
  // One unknown split would make every share wrong.
  models: members.value.some(m => !m.models) ? null : merge<ModelUse>(members.value.flatMap(m => m.models!), m => m.model),
  unpriced: members.value.reduce((sum, m) => sum + m.unpriced, 0),
}))
function lastUsed(days: UsageDay[]) {
  const last = days.at(-1)?.date
  if (!last) return '近一年没有使用'
  const ago = (dayTime(to.value) - dayTime(last)) / DAY
  return ago === 0 ? '今天用过' : ago === 1 ? '昨天用过' : `${+last.slice(5, 7)} 月 ${+last.slice(8)} 日用过`
}
const people = computed(() => members.value
  .map(m => ({ ...m, sum: sumSince(m.days, to.value, span.value), last: lastUsed(m.days) }))
  .sort((a, b) => b.sum[metric.value] - a.sum[metric.value]))
const rankedGroups = computed(() => {
  const rows = new Map(props.groups?.map(g => [g.id, { ...g, count: 0, total: 0 }]))
  for (const m of people.value) {
    const row = rows.get(m.group_id!)
    if (row) {
      row.count++
      row.total += m.sum[metric.value]
    }
  }
  return [...rows.values()].sort((a, b) => b.total - a.total)
})
const person = computed(() => chosen.value.length === 1 ? people.value.find(m => m.id === chosen.value[0]) : undefined)
const shown = computed(() => person.value ?? group.value)
const labels = computed(() => curveLabels(group.value.hours.length, to.value, span.value))
const lines = computed(() => {
  const line = (name: string, use: { days: UsageDay[]; hours: UsageHour[] }, i: number) =>
    ({ name, color: color(i), values: curve(use, to.value, span.value).map(d => d[metric.value]) })
  const picked = chosen.value.flatMap(id => people.value.find(m => m.id === id) ?? [])
  return picked.length ? picked.map((m, i) => line(m.name, m, i)) : [line(scope.value, group.value, 0)]
})
function select(id: number) {
  chosen.value = chosen.value.includes(id) ? chosen.value.filter(n => n !== id) : [...chosen.value.slice(-4), id]
}
</script>

<template>
  <div v-loading="loading" class="overview">
    <el-alert v-if="failure" :title="failure" type="error" :closable="false" />
    <template v-if="data">
      <el-alert v-if="!data.members" title="成员用量暂不可用，请稍后刷新" type="warning" :closable="false" />
      <el-alert v-else-if="data.incomplete" title="部分成员的用量无法核对，仅统计已核对的成员" type="warning" :closable="false" />
      <template v-if="data.members">
        <div class="usage-summary">
          <el-card class="squares-card" shadow="never">
            <UsageSums :days="shown.days" :to="to" :unpriced="shown.unpriced" :who="person?.name" headline />
            <UsageActivity :title="person ? person.name + '的 Token 活动' : scope + ' Token 活动'" :days="shown.days" :to="to">
              <template v-if="person" #title><el-button size="small" @click="chosen = []">看全组</el-button></template>
            </UsageActivity>
          </el-card>
          <el-card class="ring-card" shadow="never"><ModelShares :models="shown.models" :names="names" /></el-card>
        </div>
        <div class="pair">
          <el-card class="trend" shadow="never">
            <div class="controls">
              <h2>用量趋势</h2>
              <el-radio-group v-model="metric" aria-label="用量指标">
                <el-radio-button value="tokens">Token</el-radio-button>
                <el-radio-button value="cost">费用</el-radio-button>
              </el-radio-group>
              <el-radio-group v-model="span" aria-label="趋势范围">
                <el-radio-button v-for="[n, name] in spans" :key="n" :value="n">{{ name }}</el-radio-button>
              </el-radio-group>
            </div>
            <UsagePlot :labels="labels" :metric="metric" :lines="lines" fill title="用量趋势" />
            <div class="legend">
              <button v-for="(id, i) in chosen" :key="id" type="button" :aria-label="'不再对比' + lines[i]?.name" @click="select(id)">
                <i :style="{ background: color(i) }" />{{ lines[i]?.name }}<span aria-hidden="true">×</span>
              </button>
              <span v-if="!chosen.length"><i :style="{ background: color(0) }" />{{ scope }}</span>
            </div>
          </el-card>
          <el-card v-if="site" class="rank-card" shadow="never">
            <h2>课题组排名 <small>{{ rankedGroups.length }} 组</small></h2>
            <div class="rank groups">
              <button v-for="(g, i) in rankedGroups" :key="g.id" type="button" @click="groupId = g.id">
                <small>{{ i + 1 }}</small>
                <span class="who"><b>{{ g.name }}</b><small>{{ g.count }} 人</small></span>
                <strong>{{ value(g.total) }}</strong>
                <el-icon aria-hidden="true"><ArrowRight /></el-icon>
              </button>
            </div>
            <el-empty v-if="!rankedGroups.length" description="暂无课题组" />
          </el-card>
          <el-card v-else class="rank-card" shadow="never">
            <h2>成员排名 <small>最多对比 5 人</small></h2>
            <el-empty v-if="!people.length" description="暂无成员" />
            <div class="rank">
              <button v-for="m in people" :key="m.id" type="button" :aria-pressed="chosen.includes(m.id)"
                :aria-label="m.name + '，' + value(m.sum[metric])" @click="select(m.id)">
                <i :style="{ background: chosen.includes(m.id) ? color(chosen.indexOf(m.id)) : '' }" />
                <span class="who"><b>{{ m.name }}</b><small>{{ metric === 'cost' && m.unpriced ? m.unpriced.toLocaleString('zh-CN') + ' 次未计价' : m.last }}</small></span>
                <QuotaMeter v-if="m.quota" class="limit" :quota="m.quota" />
                <small v-else class="limit">未设额度</small>
                <strong>{{ value(m.sum[metric]) }}</strong>
              </button>
            </div>
          </el-card>
        </div>
      </template>
      <el-card class="pool-card" shadow="never"><AIAccountPool :accounts="data.accounts" :as-of="data.as_of" /></el-card>
    </template>
  </div>
</template>

<style scoped>
.overview { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; min-height: 200px; container-type: inline-size; font-variant-numeric: tabular-nums; }
small { font-size: var(--lab-caption); color: var(--lab-text-3); font-weight: normal; }
h2 { display: flex; align-items: center; gap: 8px; min-height: 32px; font-size: var(--lab-subhead); font-weight: 600; margin: 0 0 12px; }
.pair { display: grid; grid-template-columns: minmax(0, 1.85fr) minmax(348px, 1fr); gap: 16px; }
.trend { display: flex; flex-direction: column; }
.trend :deep(.el-card__body) { flex: 1; display: flex; flex-direction: column; min-height: 0; }
.controls { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; margin-bottom: 12px; }
.controls h2 { margin: 0 auto 0 0; }
.legend { display: flex; justify-content: center; flex-wrap: wrap; gap: 4px; min-height: 36px; font-size: var(--lab-caption); }
.legend > * { display: flex; align-items: center; gap: 8px; padding: 6px 10px; }
.legend button span { color: var(--lab-text-3); }
i:not(.el-icon) { width: 10px; height: 10px; border-radius: 50%; background: var(--lab-bg-hover); flex: none; }
:is(.rank, .legend) button { border: 0; background: none; font: inherit; color: inherit; cursor: pointer; border-radius: var(--lab-radius); }
:is(.rank, .legend) button:hover { background: var(--lab-bg-subtle); }
:is(.rank, .legend) button:focus-visible { outline: 2px solid var(--lab-selected-fg); outline-offset: -2px; }
.rank { max-height: 336px; overflow-y: auto; margin: 0 -10px; }
.rank button { display: grid; grid-template-columns: 10px minmax(0, 1fr) minmax(0, 110px) 72px; align-items: center; gap: 14px; box-sizing: border-box; width: 100%; padding: 8px 10px; min-height: 56px; text-align: left; }
.who { display: grid; line-height: 20px; min-width: 0; }
.who b { font-weight: 500; overflow-wrap: anywhere; }
.who small { white-space: nowrap; }
.limit { gap: 5px; font-size: var(--lab-caption); }
.rank strong { text-align: right; }
.rank.groups button { grid-template-columns: 20px minmax(0, 1fr) auto auto; gap: 10px; }
.groups :is(small, .el-icon) { color: var(--lab-text-2); }
.rank button[aria-pressed="true"] { background: var(--lab-selected-bg); color: var(--lab-selected-fg); }
.pool-card :deep(.pool) { padding: 0; }
.pool-card :deep(.accounts) { padding: 0; border: 0; }
@container (max-width: 940px) {
  .pair { grid-template-columns: minmax(0, 1fr); }
  .rank { max-height: none; }
  .rank button { grid-template-columns: 10px 126px minmax(0, 1fr) 84px; }
}
@container (max-width: 480px) {
  .rank button { grid-template-columns: 10px minmax(0, 1fr) auto; row-gap: 6px; padding-block: 12px; }
  .limit { grid-row: 2; grid-column: 2 / -1; }
}
@media (max-width: 360px) { .controls :deep(.el-radio-button__inner) { padding-inline: 8px; } }
</style>
