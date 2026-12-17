<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Clock, Timer } from '@element-plus/icons-vue'
import { phone } from '@/layouts/phone'
import { latency, resultLabel, type AIHealth } from '@/utils/aiStatus'
import { errorMessage } from '@/utils/errors'
import { formatTime } from '@/utils/format'
import IconButton from './IconButton.vue'

const props = defineProps<{ read: () => Promise<AIHealth>; revision?: number; conflict?: boolean }>()
const emit = defineEmits<{ stale: []; reload: [] }>()
const history = ref(false)
const health = ref<AIHealth>()
const failure = ref('')
const samples = computed(() => health.value?.samples ?? [])
const latest = computed(() => samples.value.at(-1))
const success = computed(() => samples.value.filter(p => p.status === 'ok').length)
const rate = computed(() => {
  const count = samples.value.length
  if (!count) return '—'
  return +(success.value * 100 / count).toFixed(1) + '%'
})
const status = computed(() => {
  if (failure.value || props.conflict) return '状态待确认'
  if (!health.value) return '读取中'
  if (!health.value.interval) return health.value.configured ? '未开启' : '待配置'
  if (health.value.late) return '检测逾期'
  return latest.value ? resultLabel(latest.value.status) : '等待首次检测'
})
const tone = computed(() => {
  if (!health.value?.interval) return 'info'
  if (failure.value || props.conflict || health.value.late) return 'warning'
  return !latest.value ? 'info' : latest.value.status === 'ok' ? 'success' : 'danger'
})

// Rolling hours from the server clock. An hour with a failed sample must never look fully healthy.
const hours = computed(() => {
  const end = Date.parse(health.value?.as_of ?? '')
  const bins = Array.from({ length: 24 }, () => ({ total: 0, failed: 0 }))
  for (const sample of samples.value) {
    const i = Math.max(0, Math.min(23, 23 - Math.floor((end - Date.parse(sample.started_at)) / 3600000)))
    const bin = bins[i]!
    bin.total++
    if (sample.status !== 'ok') bin.failed++
  }
  return bins.map((b, i) => ({
    kind: !b.total ? 'empty' : b.failed ? 'failed' : 'ok',
    label: (24 - i) + ' 至 ' + (23 - i) + ' 小时前，' + (b.total ? '检测 ' + b.total + ' 次，失败 ' + b.failed + ' 次' : '未检测'),
  }))
})

let timer: number
let refreshing = false
async function refresh() {
  if (refreshing || document.hidden || props.conflict) return
  refreshing = true
  try {
    const data = await props.read()
    if (props.revision != null && data.revision !== props.revision) emit('stale')
    else health.value = data
    failure.value = ''
  } catch (e) {
    failure.value = errorMessage(e)
  } finally {
    refreshing = false
  }
}
onMounted(() => {
  void refresh()
  timer = window.setInterval(refresh, 30000)
  document.addEventListener('visibilitychange', refresh)
})
onBeforeUnmount(() => {
  window.clearInterval(timer)
  document.removeEventListener('visibilitychange', refresh)
})
defineExpose({ refresh })
</script>

<template>
  <el-alert v-if="conflict || failure" :closable="false" type="warning" :title="conflict ? '设置已变化，请重新加载' : failure">
    <el-button link type="primary" @click="conflict ? emit('reload') : refresh()">重新加载</el-button>
  </el-alert>
  <section class="health" aria-label="模型健康">
    <div class="line">
      <h3><el-icon><Timer /></el-icon>模型健康</h3>
      <el-tag class="status-tag" :type="tone" role="status">{{ status }}</el-tag>
      <div v-if="$slots.default || samples.length" class="actions">
        <slot />
        <IconButton v-if="samples.length" :icon="Clock" label="检测记录" @click="history = true" />
      </div>
    </div>
    <p v-if="health && (health.interval || samples.length)" class="target">
      <span>{{ health.model }}</span>
      <span v-if="health.interval">每 {{ health.interval }} 分钟</span>
      <span v-if="health.next_at" :title="formatTime(health.next_at)">下次 {{ formatTime(health.next_at).slice(-5) }}</span>
    </p>
    <p v-if="health?.late && revision != null" class="warn">后台未按时检测，请检查 monitor_ai 进程。</p>
    <template v-if="health?.interval || samples.length">
      <dl>
        <div><dt><span class="period">24 小时</span>成功率</dt><dd>{{ rate }}</dd></div>
        <div><dt>最近耗时</dt><dd>{{ latest ? latency(latest.latency_ms) : '—' }}</dd></div>
        <div><dt>成功 / 总数</dt><dd>{{ success }} / {{ samples.length }}</dd></div>
      </dl>
      <div class="timeline" aria-label="过去 24 小时，每格 1 小时">
        <span v-for="(hour, i) in hours" :key="i" role="img" :class="hour.kind" :title="hour.label" :aria-label="hour.label" />
      </div>
      <div class="line legend">
        <span>24 小时前</span>
        <span class="keys"><span class="key ok">成功</span><span class="key failed">异常</span><span class="key empty">无记录</span></span>
        <span>现在</span>
      </div>
      <p v-if="latest" class="result">上次检测 {{ formatTime(latest.started_at).slice(5) }} · {{ resultLabel(latest.status) }}</p>
    </template>
    <p v-if="health?.manual" class="result" role="status">
      上次试问 {{ formatTime(health.manual.started_at).slice(5) }}
      <template v-if="!health.interval || health.manual.model !== health.model"> · {{ health.manual.model }}</template>
      <span class="time"> · {{ resultLabel(health.manual.status) }} · {{ latency(health.manual.latency_ms) }}</span>
    </p>
  </section>
  <el-dialog v-model="history" title="最近 24 小时的检测记录" width="min(560px, 95vw)" :fullscreen="phone">
    <el-table :data="[...samples].reverse()" empty-text="暂无检测记录" max-height="60vh">
      <el-table-column label="时间" min-width="152"><template #default="{ row }">{{ formatTime(row.started_at) }}</template></el-table-column>
      <el-table-column label="结果" min-width="120"><template #default="{ row }">{{ resultLabel(row.status) }}</template></el-table-column>
      <el-table-column label="耗时" width="96"><template #default="{ row }">{{ latency(row.latency_ms) }}</template></el-table-column>
    </el-table>
  </el-dialog>
</template>

<style scoped>
.health { border-radius: var(--lab-radius-lg); background: var(--lab-bg-subtle); padding: 20px; }
.line, h3, .actions, .key, .keys { display: flex; align-items: center; gap: 8px; }
.line, .actions { flex-wrap: wrap; }
h3 { margin: 0; font-size: var(--el-font-size-medium); font-weight: 600; }
h3 .el-icon { color: var(--el-color-primary); font-size: var(--el-font-size-large); }
.actions { margin-left: auto; gap: 4px; }
p { margin: 12px 0 0; line-height: 1.5; overflow-wrap: anywhere; }
.result, .legend, dt { color: var(--lab-text-2); font-size: var(--el-font-size-small); overflow-wrap: anywhere; }
.warn { color: var(--el-color-warning); }
.time { display: inline-block; }
.target { display: flex; align-items: center; column-gap: 12px; flex-wrap: wrap; }
.target span { min-width: 0; }
dl { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin: 24px 0 16px; }
dd { margin: 4px 0 0; font-size: var(--el-font-size-extra-large); font-weight: 600; font-variant-numeric: tabular-nums; }
.timeline { display: flex; gap: 4px; }
.timeline span { flex: 1; border-radius: 5px; height: 36px; background: var(--fill); }
.ok { --fill: var(--el-color-success-light-3); }
.failed { --fill: var(--el-color-danger); }
.empty { --fill: var(--lab-border); }
.legend { margin-top: 8px; justify-content: space-between; }
.key { gap: 4px; }
.key::before { content: ''; width: 8px; height: 8px; background: var(--fill); border-radius: 50%; }
@media (max-width: 720px) {
  .health { padding: 16px; }
  .timeline { gap: 2px; }
  .timeline span { border-radius: 3px; }
  dd { font-size: var(--el-font-size-medium); }
}
@media (max-width: 480px) {
  .keys { order: 3; flex-basis: 100%; justify-content: center; }
  .target span:first-child { width: 100%; font-weight: 500; }
}
@media (max-width: 380px) {
  .period { display: none; }
  dt { font-size: var(--lab-caption); }
}
</style>
