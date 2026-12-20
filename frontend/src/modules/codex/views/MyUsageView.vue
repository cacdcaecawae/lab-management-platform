<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowRight, Clock, Histogram, Refresh, Wallet } from '@element-plus/icons-vue'
import dayjs from 'dayjs'
import type { UsageMetric, UsagePeriod } from '@/api/types'
import IconButton from '@/components/IconButton.vue'
import PageHeader from '@/components/PageHeader.vue'
import PageToolbar from '@/components/PageToolbar.vue'
import QuotaMeter from '@/components/QuotaMeter.vue'
import UsagePlot from '@/components/UsagePlot.vue'
import { useAuthStore } from '@/stores/auth'
import { errorMessage } from '@/utils/errors'
import { effortNames, formatTime, formatUSD } from '@/utils/format'
import { modelColor, modelLabel as label, modelNames } from '@/modules/assistant/api'
import FastBolt from '../FastBolt.vue'
import { codex, type MyUsage } from '../api'

const auth = useAuthStore()
const route = useRoute()
const back = computed(() => (!auth.showModule('ai') || (route.query.from === 'codex' && auth.showModule('codex'))) ? 'codex' : 'ai')
const period = ref<UsagePeriod>('7d')
const metric = ref<UsageMetric>('cost')
const model = ref('')
const page = ref(1)
const refresh = ref(0)
const loading = ref(false)
const failure = ref('')
const data = ref<MyUsage>()
const quota = computed(() => data.value?.quota)
const lines = computed(() => [{
  name: metric.value === 'cost' ? '估算费用' : 'Token', color: model.value ? modelColor(model.value) : 'var(--lab-chart-1)',
  values: data.value?.trend?.points.map(point => point[metric.value]) ?? [],
}])
const entries = ref<HTMLElement>()
const local = (n: number | null) => n == null ? '—' : n.toLocaleString('zh-CN')
const duration = (n: number | null) => n == null ? '—' : n < 1000 ? n + ' ms' : (n / 1000).toFixed(2) + ' s'
const names = ref(new Map<string, string>())
if (auth.showModule('ai')) void modelNames().then(map => { names.value = map })
const modelLabel = (model: string) => label(model, names.value, data.value?.models ?? [])
function inputTotal(row: MyUsage['results'][number], includeOutput = false) {
  return row.cache_read == null || row.cache_write == null ? null : row.input + row.cache_read + row.cache_write + (includeOutput ? row.output : 0)
}
watch([model, period, refresh], () => { page.value = 1 })
watch([period, model, page, refresh], async (_, previous, cleanup) => {
  const controller = new AbortController()
  cleanup(() => controller.abort())
  loading.value = true
  failure.value = ''
  try {
    const next = await codex.usage(period.value, model.value, page.value, controller.signal)
    if (controller.signal.aborted) return
    if (page.value > 1 && !next.results.length) { page.value = 1; return }
    data.value = next
    const sameFilter = previous[0] === period.value && previous[1] === model.value && previous[3] === refresh.value
    if (sameFilter && previous[2] !== page.value) {
      await nextTick()
      entries.value?.scrollIntoView?.({ block: 'start' })
    }
  } catch (error) {
    if (!controller.signal.aborted) {
      data.value = undefined
      failure.value = errorMessage(error)
    }
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}, { immediate: true })
</script>

<template>
  <div class="personal-usage" v-loading="loading">
    <el-card shadow="never">
      <template #header>
        <PageHeader title="我的用量" :back="{ name: back }">
          <IconButton label="刷新用量" :icon="Refresh" :disabled="loading" @click="refresh++" />
        </PageHeader>
      </template>
      <el-result v-if="failure" icon="warning" title="用量暂不可用" :sub-title="failure">
        <template #extra><el-button @click="model = ''; refresh++">重试</el-button></template>
      </el-result>
      <div v-if="quota" class="budget">
        <div>
          <el-icon class="usage-icon" aria-hidden="true"><Histogram /></el-icon>
          <span>{{ quota.period === 'week' ? '本周' : '本月' }}已用</span>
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
    <el-card v-if="!failure" shadow="never">
      <div class="tools">
        <h2>使用记录</h2>
        <el-radio-group v-if="data?.trend" v-model="metric" aria-label="用量指标">
          <el-radio-button value="cost">费用</el-radio-button>
          <el-radio-button value="tokens">Token</el-radio-button>
        </el-radio-group>
        <PageToolbar :foldable="false">
          <el-radio-group v-model="period" aria-label="记录范围">
            <el-radio-button value="today">今日</el-radio-button>
            <el-radio-button value="7d">近 7 天</el-radio-button>
            <el-radio-button value="30d">近 30 天</el-radio-button>
          </el-radio-group>
          <el-select v-model="model" aria-label="筛选模型" placeholder="全部模型" clearable @clear="model = ''">
            <el-option v-for="name in data?.models" :key="name" :value="name" :label="modelLabel(name)" />
          </el-select>
        </PageToolbar>
      </div>
      <template v-if="data">
        <div class="totals" aria-live="polite">
          <span><b>{{ local(data.count) }}</b> 次调用</span>
          <span><b>{{ local(data.tokens) }}</b> Token</span>
          <span>估算 <b>{{ formatUSD(data.cost) }}</b></span>
          <span v-if="data.unpriced" class="unpriced">{{ local(data.unpriced) }} 次未计价</span>
          <span v-if="data.count && !data.trend">趋势暂不可用</span>
        </div>
        <UsagePlot v-if="data.trend" class="trend" title="个人用量趋势" :labels="data.trend.labels" :lines="lines" :metric="metric" />
        <el-empty v-if="!data.results.length" :description="model ? '没有符合条件的使用记录' : '暂无使用记录'" />
        <div v-else :key="refresh + '/' + period + '/' + page + '/' + model" ref="entries" class="entries">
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
.budget { display: grid; grid-template-columns: 1.6fr 1fr 1fr; gap: 20px; }
.budget > div { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 4px 12px; align-content: start; overflow-wrap: anywhere; }
.budget > div > span { color: var(--lab-text-2); font-size: var(--lab-caption); }
.budget .usage-icon { grid-row: span 2; }
.budget > div + div { border-left: 1px solid var(--lab-border); padding-left: 20px; }
.budget :deep(b) { font-size: var(--lab-usage-value); }
.balance, .web { --usage-color: var(--lab-chart-2); }
.reset, .local { --usage-color: var(--lab-chart-3); }
.tools, .totals { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; }
.tools h2 { font-size: var(--lab-heading); margin: 0 auto 0 0; }
.tools :deep(.page-toolbar) { margin: 0; }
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
.trend { margin: 0 0 16px; }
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
@media (max-width: 960px) {
  .budget > div:not(:first-child) { grid-template-columns: minmax(0, 1fr); }
  .budget > div:not(:first-child) .usage-icon { grid-row: auto; }
}
@media (max-width: 768px) {
  .budget { grid-template-columns: 1fr 1fr; gap: 16px 8px; }
  .budget > div:first-child { grid-column: 1 / -1; }
  .budget > div:nth-child(2) { border: 0; padding: 0; }
  .budget > div:last-child { padding-left: 12px; }
  .tools :deep(.page-toolbar) { width: 100%; }
  .tools .el-select { width: 100%; }
  .totals { font-size: var(--lab-caption); gap: 8px 12px; }
  .el-radio-button :deep(.el-radio-button__inner) { padding-inline: 12px; }
}
</style>
