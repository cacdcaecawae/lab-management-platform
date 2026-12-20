<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Calendar, Histogram, Wallet } from '@element-plus/icons-vue'
import { errorMessage } from '@/utils/errors'
import { formatUSD } from '@/utils/format'
import type { UsageMetric, UsagePeriod } from '@/api/types'
import UsagePlot from '@/components/UsagePlot.vue'
import { useAuthStore } from '@/stores/auth'
import { assistant, modelColor, modelLabel, modelNames, type Dashboard } from './api'
import AccountPool from './AccountPool.vue'

const props = defineProps<{ reload: number }>()
const period = ref<UsagePeriod>('7d')
const metric = ref<UsageMetric>('cost')
const loading = ref(false)
const failure = ref('')
const data = ref<Dashboard>()
const periods = {
  today: { name: '今日', icon: Calendar },
  month: { name: '本月', icon: Histogram },
  total: { name: '累计', icon: Wallet },
}
const unit = computed(() => metric.value === 'cost' ? '费用' : ' Token ')
const count = (n: number) => n.toLocaleString('zh-CN')
const value = (n: number) => metric.value === 'cost' ? formatUSD(n) : count(n)
const color = (i: number) => 'var(--lab-chart-' + (i + 1) + ')'
const names = ref(new Map<string, string>())
if (useAuthStore().showModule('ai')) void modelNames().then(map => { names.value = map })

watch([period, () => props.reload], async (_, __, cleanup) => {
  const controller = new AbortController()
  cleanup(() => controller.abort())
  failure.value = ''
  loading.value = true
  data.value = undefined
  try {
    const result = await assistant.dashboard(period.value, controller.signal)
    if (!controller.signal.aborted) data.value = result
  } catch (err) {
    if (!controller.signal.aborted) failure.value = errorMessage(err)
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}, { immediate: true })

const trend = computed(() => data.value?.trend)
const labels = computed(() => trend.value?.labels ?? [])
const range = computed(() => period.value === 'today' ? '今日' : labels.value[0] + ' – ' + labels.value.at(-1))
const members = computed(() => (trend.value?.members ?? []).slice().sort((a, b) => b[metric.value] - a[metric.value]))
const unpriced = computed(() => metric.value === 'cost' && members.value.some(m => m.unpriced))
const group = computed(() => members.value.some(r => !r.points) ? null : [{
  name: '全组', color: color(0), values: labels.value.map((_, i) =>
    members.value.reduce((sum, m) => sum + m.points![i]![metric.value], 0)),
}])
const total = computed(() => members.value.reduce((sum, m) => sum + m[metric.value], 0))
const shares = computed(() => {
  let start = 0
  return (trend.value?.models ?? []).slice().sort((a, b) => b[metric.value] - a[metric.value]).map(model => {
    const pct = total.value ? model[metric.value] / total.value * 100 : 0
    const tint = modelColor(model.model)
    // Adjacent models can share a hue. Keep a thin divider even for small slices.
    const edge = start + (pct < 100 ? Math.min(0.4, pct / 4) : 0)
    const stop = `var(--lab-bg-card) ${start}% ${edge}%, ${tint} ${edge}% ${start + pct}%`
    start += pct
    return { ...model, pct, tint, stop }
  })
})

const chosen = ref<number[]>([])
watch(members, rows => { chosen.value = rows.filter(m => m.points).slice(0, 3).map(m => m.id) }, { immediate: true })
const lines = computed(() => chosen.value.map((id, i) => {
  const m = members.value.find(row => row.id === id)!
  return { name: m.name, color: color(i), values: m.points!.map(p => p[metric.value]) }
}))
function select(id: number) {
  chosen.value = chosen.value.includes(id) ? chosen.value.filter(n => n !== id) : [...chosen.value.slice(-4), id]
}
</script>

<template>
  <div v-loading="loading" class="overview">
    <el-alert v-if="failure" :title="failure" type="error" :closable="false" />
    <template v-if="data">
      <el-alert v-if="data.incomplete" title="部分成员的用量无法核对，仅统计已核对的成员" type="warning" :closable="false" />
      <section class="stats">
        <div v-for="({ name, icon }, k) in periods" :key="k">
          <el-icon class="usage-icon" :class="k" aria-hidden="true"><component :is="icon" /></el-icon>
          <div>
            {{ name }}估算费用
            <strong>{{ formatUSD(data.spend[k]?.cost) }}</strong>
            <small v-if="data.spend[k]">{{ count(data.spend[k]!.calls) }} 次调用</small>
            <small v-else>暂不可用</small>
            <small v-if="data.spend[k]?.unpriced" class="warn">部分未计价</small>
          </div>
        </div>
      </section>
    </template>
    <div class="controls">
      <el-radio-group v-model="metric" aria-label="用量指标">
        <el-radio-button value="cost">费用</el-radio-button>
        <el-radio-button value="tokens">Token</el-radio-button>
      </el-radio-group>
      <el-radio-group v-model="period" aria-label="趋势范围">
        <el-radio-button value="today">今日</el-radio-button>
        <el-radio-button value="7d">近 7 天</el-radio-button>
        <el-radio-button value="30d">近 30 天</el-radio-button>
      </el-radio-group>
    </div>
    <template v-if="data">
      <el-empty v-if="!members.length" :image-size="72" :description="trend ? '这段时间暂无用量' : '趋势暂不可用'" />
      <div v-else class="pair">
        <section>
          <h2>全组{{ unit }}趋势 <small v-if="unpriced" class="warn">部分未计价</small></h2>
          <UsagePlot v-if="group" :labels="labels" :metric="metric" :lines="group" title="全组趋势" />
          <el-empty v-else :image-size="56" description="部分成员的分时数据暂不可用" />
        </section>
        <section>
          <h2>模型{{ unit }}占比 <small>{{ range }}</small></h2>
          <el-empty v-if="!shares.length" :image-size="56" description="模型分布暂不可用" />
          <div v-else class="shares">
            <div class="ring" :style="{ background: total ? 'conic-gradient(' + shares.map(s => s.stop).join() + ')' : undefined }">
              <div><small>合计</small><b>{{ value(total) }}</b></div>
            </div>
            <div class="models">
              <div v-for="m in shares" :key="m.model" class="entry" :style="{ '--usage-color': m.tint }">
                <i />
                <span :title="m.model">
                  <span class="usage-chip">{{ modelLabel(m.model, names, shares.map(s => s.model)) }}</span>
                  <small>{{ +m.pct.toFixed(1) }}%</small>
                </span>
                <b>{{ value(m[metric]) }}</b>
              </div>
            </div>
          </div>
        </section>
      </div>
      <AccountPool :accounts="data.accounts" :as-of="data.as_of" />
      <div v-if="members.length" class="pair compare">
        <section>
          <h2>成员{{ unit }}趋势 <small>{{ range }}</small></h2>
          <UsagePlot v-if="lines.length" :labels="labels" :metric="metric" :lines="lines" title="成员趋势" />
          <el-empty v-else :image-size="56" description="从排名选择成员" />
          <div class="legend">
            <button v-for="(m, i) in lines" :key="chosen[i]" type="button"
              :aria-label="'隐藏' + m.name" @click="select(chosen[i]!)">
              <i :style="{background:m.color}" />{{ m.name }}
            </button>
          </div>
        </section>
        <section>
          <h2>成员排名 <small>最多对比 5 人</small></h2>
          <div class="rank">
            <button v-for="m in members" :key="m.id" type="button" class="entry" :disabled="!m.points"
              :aria-pressed="chosen.includes(m.id)" @click="select(m.id)">
              <i :style="{ background: chosen.includes(m.id) ? color(chosen.indexOf(m.id)) : '' }" />
              <span>{{ m.name }}</span>
              <small>{{ m.points ? count(m.calls) + ' 次调用' : '暂无曲线' }}</small>
              <b>{{ value(m[metric]) }}</b>
            </button>
          </div>
        </section>
      </div>
    </template>
  </div>
</template>

<style scoped>
.overview { min-height: 200px; container-type: inline-size; font-variant-numeric: tabular-nums; }
.stats { display: grid; grid-template-columns: repeat(3, minmax(0,1fr)); padding: 12px 0 20px; border-bottom: 1px solid var(--lab-border); }
.stats > div { display: flex; align-items: flex-start; gap: 12px; padding-right: 8px; }
.stats > div > div { display: grid; gap: 4px; min-width: 0; overflow-wrap: anywhere; font-size: var(--lab-caption); color: var(--lab-text-2); }
.stats .month { --usage-color: var(--lab-chart-3); }
.stats .total { --usage-color: var(--lab-chart-2); }
.stats > div + div { border-left: 1px solid var(--lab-border); padding-left: 3cqw; }
.stats strong { font-size: clamp(var(--lab-heading), 4cqw, var(--lab-display)); color: var(--lab-text); }
small { font-size: var(--lab-caption); color: var(--lab-text-3); font-weight: normal; }
.warn { color: var(--el-color-warning-dark-2); }
.controls, h2, .legend, .shares, .entry, button { display: flex; align-items: center; gap: 8px; }
.controls, h2 { justify-content: space-between; flex-wrap: wrap; }
.controls { margin: 16px 0; }
h2 { font-size: var(--lab-heading); margin: 0 0 12px; }
.pair { display: grid; grid-template-columns: minmax(0, 1.7fr) minmax(310px, 1fr); gap: 24px; }
.pair > section + section { border-left: 1px solid var(--lab-border); padding-left: 20px; }
.pair > section { min-width: 0; }
.pair:not(.compare) { padding-bottom: 16px; border-bottom: 1px solid var(--lab-border); }
.shares { min-height: 184px; flex-wrap: wrap; justify-content: center; gap: 16px; }
.ring, .ring div { display: grid; place-items: center; border-radius: 50%; }
.ring { background: var(--lab-bg-hover); width: 132px; height: 132px; }
.ring div { width: 80%; height: 80%; background: var(--lab-bg-card); align-content: center; gap: 4px; }
.ring b { max-width: 96px; overflow-wrap: anywhere; text-align: center; }
.models { flex: 1 1 200px; min-width: 0; }
.models small { display: block; margin-top: 4px; }
.entry { box-sizing: border-box; width: 100%; padding: 12px 4px; font-size: var(--lab-caption); overflow-wrap: anywhere; }
.entry + .entry { border-top: 1px solid var(--lab-border); }
.entry > span { flex: 1; text-align: left; min-width: 0; }
.rank .entry small { flex-shrink: 0; }
.entry b { max-width: 42%; text-align: right; }
.rank { max-height: 300px; overflow-y: auto; }
.legend { justify-content: center; flex-wrap: wrap; }
button { border: none; background: none; font: inherit; color: inherit; cursor: pointer; min-height: 36px; overflow-wrap: anywhere; }
button:hover:enabled { background: var(--lab-bg-subtle); }
button:disabled { cursor: default; }
.entry i, .legend i { width: 10px; height: 10px; border-radius: 50%; background: var(--usage-color, var(--lab-bg-hover)); flex-shrink: 0; }
@container (max-width: 720px) {
  .stats > div { flex-direction: column; gap: 8px; }
  .pair { grid-template-columns: minmax(0,1fr); }
  .pair > section + section { border: 0; padding: 0; }
  .shares { min-height: auto; }
}
@container (max-width: 380px) {
  .controls :deep(.el-radio-button__inner) { padding-inline: 9px; }
  .shares { gap: 12px; }
  .ring { width: 116px; height: 116px; }
  .stats { grid-template-columns: 1fr; gap: 8px; }
  .stats > div, .stats > div + div { flex-direction: row; align-items: center; padding: 0; border: none; }
  .stats > div > div { flex: 1; grid-template-columns: 1fr auto; align-items: center; }
  .stats strong { grid-column: 2; grid-row: 1 / 3; max-width: 45cqw; text-align: right; }
  .stats .warn { grid-column: 1 / -1; }
}
@container (max-width: 310px) {
  .controls { justify-content: center; }
}
</style>
