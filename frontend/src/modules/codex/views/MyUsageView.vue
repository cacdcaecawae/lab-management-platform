<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowRight, Clock, Histogram, List, Refresh, TrendCharts, Wallet } from '@element-plus/icons-vue'
import dayjs from 'dayjs'
import IconButton from '@/components/IconButton.vue'
import ModelShares from '@/components/ModelShares.vue'
import PageHeader from '@/components/PageHeader.vue'
import PageToolbar from '@/components/PageToolbar.vue'
import QuotaMeter from '@/components/QuotaMeter.vue'
import UsageActivity from '@/components/UsageActivity.vue'
import UsagePlot from '@/components/UsagePlot.vue'
import UsageSums from '@/components/UsageSums.vue'
import { curve, curveLabels, spans } from '@/components/usageActivity'
import type { UsageMetric } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { errorMessage } from '@/utils/errors'
import { effortNames, formatTime, formatTokens, formatUSD, modelColor, modelLabel as label } from '@/utils/format'
import { modelNames } from '@/modules/assistant/api'
import FastBolt from '../FastBolt.vue'
import { codex, type MyActivity, type MyUsage } from '../api'

const auth = useAuthStore()
const route = useRoute()
const back = computed(() => (!auth.showModule('ai') || (route.query.from === 'codex' && auth.showModule('codex'))) ? 'codex' : 'ai')
const day = ref('') // picked on the squares; empty: the last 30 days
const model = ref('')
const page = ref(1)
const refresh = ref(0)
const loading = ref(false)
const failure = ref('')
const data = ref<MyUsage>()
const dataDay = ref('') // the day `data` is of
const activity = ref<MyActivity | null>() // null: could not be read
const span = ref(30)
const metric = ref<UsageMetric>('tokens')
// A picked day is drawn by the hour, from the same answer as its records.
const recent = computed(() => {
  if (day.value && failure.value) return { labels: [], points: [] } // not another range in place of the picked day
  if (dataDay.value) return data.value?.trend ?? { labels: [], points: [] }
  if (!activity.value) return { labels: [], points: [] }
  const points = curve(activity.value, activity.value.to, span.value)
  return { labels: curveLabels(points.length, activity.value.to, span.value), points }
})
const lines = computed(() => [{ name: metric.value === 'cost' ? '估算费用' : 'Token', color: 'var(--lab-chart-1)', values: recent.value.points.map(d => d[metric.value]) }])
const quota = computed(() => data.value?.quota)
const dayLabel = (date: string) => dayjs(date).format('M 月 D 日')
const nothing = computed(() => model.value ? '没有符合条件的使用记录' : dataDay.value ? '这一天没有使用' : '暂无使用记录')
const entries = ref<HTMLElement>()
const local = (n: number | null) => n == null ? '—' : n.toLocaleString('zh-CN')
const duration = (n: number | null) => n == null ? '—' : n < 1000 ? n + ' ms' : (n / 1000).toFixed(2) + ' s'
const names = ref(new Map<string, string>())
if (auth.showModule('ai')) void modelNames().then(map => { names.value = map })
const models = ref<string[]>([])
const modelLabel = (model: string) => label(model, names.value, models.value)
function inputTotal(row: MyUsage['results'][number], includeOutput = false) {
  return row.cache_read == null || row.cache_write == null ? null : row.input + row.cache_read + row.cache_write + (includeOutput ? row.output : 0)
}
watch(refresh, async (_, __, cleanup) => {
  const controller = new AbortController()
  cleanup(() => controller.abort())
  // The records stay readable without the squares.
  try {
    const next = await codex.activity(controller.signal)
    if (!controller.signal.aborted) activity.value = next
  } catch { if (!controller.signal.aborted) activity.value = null }
}, { immediate: true })
watch([model, day, refresh], () => { page.value = 1 })
const trend = ref<HTMLElement>()
watch(day, async picked => {
  if (!picked) return
  await nextTick()
  trend.value?.scrollIntoView?.({ block: 'start', behavior: 'smooth' })
})
watch([day, model, page, refresh], async (_, previous, cleanup) => {
  const controller = new AbortController()
  cleanup(() => controller.abort())
  loading.value = true
  failure.value = ''
  try {
    const next = await codex.usage(day.value, model.value, page.value, controller.signal)
    if (controller.signal.aborted) return
    if (page.value > 1 && !next.results.length) { page.value = 1; return }
    // A filtered response only knows the selected model. Keep its peers for switching and disambiguation.
    if (!model.value || day.value !== dataDay.value || !data.value) models.value = next.models
    data.value = next
    dataDay.value = day.value
    const sameFilter = previous[0] === day.value && previous[1] === model.value && previous[3] === refresh.value
    if (sameFilter && previous[2] !== page.value) {
      await nextTick()
      entries.value?.scrollIntoView?.({ block: 'start' })
    }
  } catch (error) {
    if (!controller.signal.aborted) {
      data.value = undefined
      dataDay.value = ''
      failure.value = errorMessage(error)
    }
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}, { immediate: true })
</script>

<template>
  <div class="personal-usage" v-loading="loading || activity === undefined">
    <el-card shadow="never">
      <template #header>
        <PageHeader title="我的用量" :back="{ name: back }">
          <IconButton label="刷新用量" :icon="Refresh" :loading="loading" @click="refresh++" />
        </PageHeader>
      </template>
      <el-result v-if="failure" icon="warning" title="用量暂不可用" :sub-title="failure">
        <template #extra><el-button @click="model = ''; refresh++">重试</el-button></template>
      </el-result>
      <div v-if="quota" class="budget">
        <div>
          <el-icon class="usage-icon" aria-hidden="true"><Histogram /></el-icon>
          <span>{{ quota.since ? '重置后已用' : quota.period === 'week' ? '本周已用' : '本月已用' }}</span>
          <QuotaMeter :quota="quota" />
        </div>
        <div>
          <el-icon class="usage-icon balance" aria-hidden="true"><Wallet /></el-icon>
          <span>剩余额度</span>
          <b>{{ formatUSD(quota.used == null ? null : Math.max(0, quota.amount - quota.used)) }}</b>
        </div>
        <div>
          <el-icon class="usage-icon reset" aria-hidden="true"><Clock /></el-icon>
          <span>下次重置</span>
          <b>{{ formatTime(quota.reset).slice(5) || '—' }}</b>
        </div>
      </div>
    </el-card>
    <el-alert v-if="activity === null && !failure" title="Token 活动暂不可用，请稍后刷新" type="warning" :closable="false" />
    <el-card v-if="activity" shadow="never"><UsageSums :days="activity.days" :to="activity.to" :unpriced="activity.unpriced" /></el-card>
    <div v-if="activity" class="pair">
      <el-card class="squares-card" shadow="never">
        <UsageActivity v-model:day="day" title="Token 活动" :days="activity.days" :to="activity.to" pickable />
      </el-card>
      <el-card class="ring-card" shadow="never"><ModelShares :models="activity.models" :names="names" /></el-card>
    </div>
    <el-card v-if="activity" shadow="never">
      <div ref="trend" class="tools trend">
        <h2><el-icon class="usage-icon small" style="--usage-color: var(--lab-chart-3)" aria-hidden="true"><TrendCharts /></el-icon>用量趋势 <small v-if="dataDay">{{ dayLabel(dataDay) }}，按小时{{ model && '，' + modelLabel(model) }}</small></h2>
        <el-radio-group v-model="metric" aria-label="用量指标">
          <el-radio-button value="tokens">Token</el-radio-button>
          <el-radio-button value="cost">费用</el-radio-button>
        </el-radio-group>
        <el-radio-group :model-value="day ? 0 : span" aria-label="趋势范围" @update:model-value="day = ''; span = Number($event)">
          <el-radio-button v-for="[n, name] in spans" :key="n" :value="n">{{ name }}</el-radio-button>
        </el-radio-group>
      </div>
      <el-empty v-if="!recent.labels.length" :image-size="56" :description="data?.count === 0 ? nothing : '趋势暂不可用'" />
      <UsagePlot v-else :labels="recent.labels" :metric="metric" :lines="lines" :height="220" title="用量趋势" />
    </el-card>
    <el-card v-if="!failure && activity !== undefined" shadow="never">
      <div class="tools records">
        <h2><el-icon class="usage-icon small" style="--usage-color: var(--lab-chart-2)" aria-hidden="true"><List /></el-icon>使用记录 <el-tag v-if="day" class="picked" closable @close="day = ''">{{ dayLabel(day) }}</el-tag><small v-else>近 30 天</small></h2>
        <PageToolbar :foldable="false">
          <el-select v-model="model" aria-label="筛选模型" placeholder="全部模型" clearable @clear="model = ''">
            <el-option v-for="name in models" :key="name" :value="name" :label="modelLabel(name)" />
          </el-select>
        </PageToolbar>
      </div>
      <template v-if="data">
        <div class="totals" aria-live="polite">
          <span><b>{{ local(data.count) }}</b> 次调用</span>
          <span><b>{{ formatTokens(data.tokens) }}</b> Token</span>
          <span>估算 <b>{{ formatUSD(data.cost) }}</b></span>
          <span v-if="data.unpriced" class="unpriced">{{ local(data.unpriced) }} 次未计价</span>
        </div>
        <el-empty v-if="!data.results.length" :description="nothing" />
        <div v-else :key="refresh + '/' + day + '/' + page + '/' + model" ref="entries" class="entries">
          <div class="head" aria-hidden="true">
            <span>时间</span><span>来源</span><span>模型</span><span>思考深度</span><span>首响</span><span>总耗时</span><span>输入</span>
            <span>输出</span><span>缓存读</span><span>缓存写</span><span>估算费用</span>
          </div>
          <details v-for="(row, i) in data.results" :key="i">
            <summary>
              <span class="time"><small>时间</small>{{ dayjs(row.time).format('MM/DD HH:mm:ss') }}</span>
              <span class="source">
                <small>来源</small>
                <span class="usage-chip" :class="row.web ? 'web' : 'local'">{{ row.web ? '网页' : '本地' }}</span>
              </span>
              <b class="model" :title="row.model">
                <span class="usage-chip" :style="{ '--usage-color': modelColor(row.model) }">{{ modelLabel(row.model) }}</span>
                <FastBolt v-if="row.fast" class="fast" role="img" aria-label="Fast 加速" />
                <el-tag v-if="!row.ok" class="status-tag" type="danger">失败</el-tag>
              </b>
              <span class="effort">
                <small>思考深度</small>
                <span v-if="row.effort" class="usage-chip" :data-effort="row.effort">{{ effortNames[row.effort] ?? row.effort }}</span>
                <template v-else>—</template>
              </span>
              <span class="first"><small>首响</small>{{ duration(row.first) }}</span>
              <span class="duration"><small>总耗时</small>{{ duration(row.duration) }}</span>
              <span class="input"><small>输入</small>{{ local(row.input) }}</span>
              <span class="output"><small>输出</small>{{ local(row.output) }}</span>
              <span class="read"><small>缓存读</small>{{ local(row.cache_read) }}</span>
              <span class="write"><small>缓存写</small>{{ local(row.cache_write) }}</span>
              <b class="cost"><small>估算费用</small>{{ formatUSD(row.cost) }}</b>
              <el-icon><ArrowRight /></el-icon>
            </summary>
            <div class="extra">
              <span><small>状态</small>{{ row.ok ? '成功' : '失败' }}</span>
              <span><small>首段文字</small>{{ duration(row.text) }}</span>
              <span><small>输入合计（含缓存）</small>{{ local(inputTotal(row)) }}</span>
              <span><small>Token 合计</small>{{ local(inputTotal(row, true)) }}</span>
            </div>
          </details>
        </div>
        <el-pagination v-if="data.count > 20" v-model:current-page="page" class="pager" :page-size="20" :total="data.count"
          :disabled="loading" layout="total, prev, pager, next" />
      </template>
    </el-card>
  </div>
</template>

<style scoped>
.personal-usage { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; font-variant-numeric: tabular-nums; }
/* The tip of the top row reaches over the card's edge. */
.squares-card, .squares-card :deep(.el-card__body) { overflow: visible; }
.ring-card { display: flex; flex-direction: column; }
.ring-card :deep(.el-card__body) { flex: 1; }
.pair { display: grid; grid-template-columns: minmax(0, 1.85fr) minmax(380px, 1fr); gap: 16px; }
/* The same columns as the four sums below: the meter takes two. */
.budget { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 20px 24px; }
.budget > div:first-child { grid-column: span 2; padding-right: 24px; }
.budget > div { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 2px 12px; align-content: start; overflow-wrap: anywhere; }
.budget > div > * { grid-column: 2; }
.budget > div > .usage-icon { grid-column: 1; grid-row: 1 / 3; }
.budget > div > span { color: var(--lab-text-3); font-size: var(--lab-caption); }
.budget :deep(b) { font-size: var(--lab-display); line-height: 1.25; }
.balance { --usage-color: var(--lab-chart-2); }
.reset { --usage-color: var(--lab-chart-3); }
.web { --usage-color: var(--lab-chart-2); }
.local { --usage-color: var(--lab-chart-3); }
.tools, .totals { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; }
.tools h2 { display: flex; align-items: center; gap: 8px; font-size: var(--lab-heading); margin: 0 auto 0 0; }
.tools h2 small { font-weight: normal; }
.tools :deep(.page-toolbar) { margin: 0; }
.trend { scroll-margin-top: 88px; }
.tools .el-select { width: 192px; max-width: 100%; }
.totals { padding: 16px 0; gap: 8px 20px; }
.unpriced { color: var(--el-color-warning); }
.fast { width: 1em; flex-shrink: 0; color: var(--lab-selected-fg); }
.model { display: flex; align-items: center; flex-wrap: wrap; gap: 4px; min-width: 0; }
[data-effort="max"], [data-effort="persistent"] { --usage-color: var(--lab-chart-4); }
[data-effort="xhigh"] { --usage-color: var(--lab-chart-5); }
[data-effort="high"] { --usage-color: var(--lab-chart-3); }
[data-effort="low"] { --usage-color: var(--lab-chart-6); }
[data-effort="minimal"], [data-effort="none"] { --usage-color: var(--lab-chart-8); }
.entries { container-type: inline-size; scroll-margin: 12px; color: var(--lab-text); }
.head, summary {
  /* px, not em: the header's smaller text must not shift the columns */
  display: grid; grid-template-columns: 96px 48px minmax(164px, 1.25fr) minmax(88px, .7fr) repeat(6, minmax(56px, .8fr)) minmax(88px, 1fr) 16px;
  gap: 8px; align-items: center; text-align: right; overflow-wrap: anywhere; padding: 12px;
}
/* Plain header over the records, as in a native list: a rule, not a grey band. */
.head { border-bottom: 1px solid var(--lab-border); font-weight: 500; }
.head, small { color: var(--lab-text-3); font-size: var(--lab-caption); }
.time { font-size: var(--lab-caption); }
.head span:nth-child(-n+4), .time, .source, .model, .effort { text-align: left; }
summary { list-style: none; cursor: pointer; min-height: 48px; box-sizing: border-box; }
summary::-webkit-details-marker { display: none; }
summary small { position: absolute; clip-path: inset(50%); width: 1px; height: 1px; overflow: hidden; }
details + details { border-top: 1px solid var(--lab-border); }
summary:focus-visible { outline: 2px solid var(--lab-selected-fg); border-radius: var(--lab-radius); }
summary:hover, details[open] { background: var(--lab-bg-subtle); border-radius: var(--lab-radius); }
details[open] .el-icon { transform: rotate(90deg); }
.extra { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; padding: 8px 16px 16px; overflow-wrap: anywhere; }
.extra > span { display: grid; gap: 4px; }
@container (max-width: 950px) {
  .head { display: none; }
  summary { grid-template-columns: repeat(4, minmax(0,1fr)) 16px; gap: 12px 4px; text-align: left; padding: 16px 0; }
  summary span small { display: block; position: static; clip-path: none; width: auto; height: auto; }
  .model { grid-area: 1 / 1 / 2 / 3; }
  .cost { grid-area: 1 / 3 / 2 / 5; text-align: right; }
  .el-icon { grid-area: 1 / 5; }
  .time { grid-area: 2 / 1 / 3 / 3; }
  .source { grid-area: 2 / 3; }
  .effort { grid-area: 2 / 4 / 3 / 6; }
  .first { grid-area: 3 / 1; }
  .duration { grid-area: 3 / 2; }
  .input { grid-area: 3 / 3; }
  .output { grid-area: 3 / 4 / 4 / 6; }
  .read { grid-area: 4 / 1; }
  .write { grid-area: 4 / 2; }
  .extra { grid-template-columns: repeat(2, minmax(0,1fr)); padding-inline: 0; }
}
/* A phone shows what a record was and cost. The rest opens with it. */
@container (max-width: 620px) {
  details:not([open]) :is(.first, .duration, .input, .output, .read, .write, summary small) { display: none; }
  details:not([open]) summary { row-gap: 8px; }
}
@media (max-width: 420px) {
  .budget, .budget > div { column-gap: 8px; }
  .budget .usage-icon { width: 28px; height: 28px; border-radius: 9px; font-size: 16px; }
  .budget > div > b { white-space: nowrap; }
}
@media (max-width: 360px) { .trend :deep(.el-radio-button__inner) { padding-inline: 8px; } }
/* The date of the reset stays on one line. */
@media (max-width: 1320px) { .budget :deep(b) { font-size: var(--lab-usage-value); } }
@media (max-width: 1160px) {
  .pair { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 768px) {
  .budget { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 20px 16px; }
  .budget > div:first-child { padding-right: 0; }
  .tools :deep(.page-toolbar) { width: 100%; }
  .tools .el-select { width: 100%; }
  .totals { font-size: var(--lab-caption); gap: 8px 12px; }
}
</style>
