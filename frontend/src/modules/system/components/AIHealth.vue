<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { ChatDotRound, Monitor, Timer } from '@element-plus/icons-vue'
import { ApiError } from '@/api/client'
import FormDialog from '@/components/FormDialog.vue'
import { errorMessage, showActionError } from '@/utils/errors'
import { formatTime } from '@/utils/format'
import { phone } from '@/layouts/phone'
import { systemApi, type AIService, type AIHealth } from '../api'
import { latency, resultLabel } from '../aiStatus'

const props = defineProps<{ panel: AIService }>()
const emit = defineEmits<{ saved: [data: AIService]; reload: [] }>()
const options = props.panel.options
const canProbe = props.panel.has_web_key && options.models.length > 0
const services = options.unified ? [
  { label: '可用模型', key: 'shared', icon: Monitor, groups: options.web_groups, models: options.models, configured: props.panel.has_admin_key },
] : [
  { label: '网页 AI', key: 'ai', icon: ChatDotRound, groups: options.web_groups, models: options.models, configured: props.panel.has_web_key },
  { label: '本地 Codex', key: 'codex', icon: Monitor, groups: options.codex_groups, models: options.codex_models, configured: props.panel.has_admin_key },
]
const health = ref<AIHealth>()
const failure = ref('')
const conflict = ref(false)
const busy = ref(false)
const dialog = ref(false)
const history = ref(false)
const manual = ref(false)
const interval = ref(15)
const model = ref('')
const samples = computed(() => health.value?.samples ?? [])
const latest = computed(() => samples.value.at(-1))
const success = computed(() => samples.value.filter(p => p.status === 'ok').length)
const rate = computed(() => {
  const count = samples.value.length
  if (!count) return '—'
  return +(success.value * 100 / count).toFixed(1) + '%'
})
const status = computed(() => {
  if (!options.interval) return canProbe ? '未开启' : '待配置'
  if (!health.value || failure.value || conflict.value) return '状态待确认'
  if (health.value.late) return '检测逾期'
  return latest.value ? resultLabel(latest.value.status) : '等待首次检测'
})
const tone = computed(() => {
  if (!options.interval || !health.value) return 'info'
  if (failure.value || conflict.value || health.value.late) return 'warning'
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
  if (refreshing || document.hidden) return
  refreshing = true
  try {
    const data = await systemApi.health()
    if (data.revision !== props.panel.revision) conflict.value = true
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

function open(once: boolean) {
  model.value = options.monitor_model || options.models[0] || ''
  interval.value = options.interval || 15
  manual.value = once
  dialog.value = true
}

async function run(stop = false) {
  if (busy.value || conflict.value) return
  busy.value = true
  const request = { revision: props.panel.revision, model: model.value, confirm: !stop }
  try {
    if (!stop && manual.value) {
      const result = await systemApi.probe(request)
      dialog.value = false
      if (result.status === 'ok') ElMessage.success('试问成功 · ' + latency(result.latency_ms))
      else ElMessage.warning(resultLabel(result.status))
      await refresh()
    } else {
      const next = await systemApi.schedule({ ...request, interval: stop ? 0 : interval.value })
      emit('saved', next)
      ElMessage.success(stop ? '已停止持续检测' : '已保存持续检测设置')
    }
  } catch (e) {
    if (e instanceof ApiError && e.status === 409) {
      dialog.value = false
      conflict.value = true
    } else showActionError(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <el-alert v-if="conflict || failure" :closable="false" type="warning" :title="conflict ? '设置已变化，请重新加载' : failure">
    <el-button link type="primary" @click="emit('reload')">重新加载</el-button>
  </el-alert>
  <section class="health" aria-label="持续检测">
    <div class="line">
      <h3><el-icon><Timer /></el-icon>持续检测</h3>
      <el-tag class="status-tag" :type="tone" role="status">{{ status }}</el-tag>
      <div v-if="canProbe || options.interval" class="actions">
        <el-button v-if="canProbe" :disabled="busy || conflict" @click="open(true)">试问一次</el-button>
        <el-button v-if="canProbe" :disabled="busy || conflict" @click="open(false)">
          {{ options.interval ? '调整' : '开启检测' }}
        </el-button>
        <el-button v-if="options.interval" type="danger" link :disabled="busy || conflict" @click="run(true)">停止检测</el-button>
      </div>
    </div>
    <p v-if="options.interval" class="hint">
      {{ options.monitor_model }} · 每 {{ options.interval }} 分钟
      <span v-if="health?.next_at" class="time" :title="formatTime(health.next_at)"> · 下次 {{ formatTime(health.next_at).slice(-5) }}</span>
    </p>
    <p v-if="health?.late" class="warn">服务端未按时发起检测，请检查后端的 monitor_ai 进程。</p>
    <template v-if="options.interval || samples.length">
      <dl>
        <div><dt>24 小时成功率</dt><dd>{{ rate }}</dd></div>
        <div><dt>最近耗时</dt><dd>{{ latest ? latency(latest.latency_ms) : '—' }}</dd></div>
        <div><dt>成功 / 总次数</dt><dd>{{ success }} / {{ samples.length }}</dd></div>
      </dl>
      <div class="timeline" aria-label="过去 24 小时，每格 1 小时">
        <span v-for="(hour, i) in hours" :key="i" role="img" :class="hour.kind" :title="hour.label" :aria-label="hour.label" />
      </div>
      <div class="line legend">
        <span>24 小时前</span>
        <span>现在</span>
      </div>
      <div class="line legend">
        <span class="key ok">全部成功</span><span class="key failed">有失败</span><span class="key empty">无记录</span>
        <el-button v-if="samples.length" link type="primary" @click="history = true">检测记录</el-button>
      </div>
      <p v-if="latest" class="hint">上次检测 {{ formatTime(latest.started_at).slice(5) }} · {{ resultLabel(latest.status) }}</p>
    </template>
    <p v-if="health?.manual" class="hint" role="status">
      上次试问 {{ formatTime(health.manual.started_at).slice(5) }}
      <template v-if="!options.interval || health.manual.model !== options.monitor_model"> · {{ health.manual.model }}</template>
      <span class="time"> · {{ resultLabel(health.manual.status) }} · {{ latency(health.manual.latency_ms) }}</span>
    </p>
  </section>
  <section class="access" aria-label="服务配置" :class="{ shared: options.unified }">
    <div v-for="s in services" :key="s.key">
      <div class="line">
        <h3><el-icon><component :is="s.icon" /></el-icon>{{ s.label }}</h3>
        <el-tag class="status-tag" type="info">
          {{ !s.configured || !s.models.length ? '待配置' : panel.enabled && !panel.enabled.some(k => k === s.key || s.key === 'shared' && ['ai', 'codex'].includes(k)) ? '全站关闭'
            : !s.groups.length ? '未开放' : s.groups.length + ' 个课题组' }}
        </el-tag>
      </div>
      <p v-if="s.models.length">{{ s.models.join('、') }}</p>
      <p v-if="s.key !== 'codex'" class="hint">联网搜索{{ options.search ? '已启用' : '未启用' }} · 文档预览{{ panel.documents ? '已配置' : '未配置' }}</p>
      <p v-if="s.key !== 'ai'" class="hint">{{ options.pool ? '已指定账号组' : '未限制账号组' }} · 手机接续{{ (!panel.enabled || panel.enabled.includes('handoff')) && options.handoff_groups.length ? '已配置' : '未开放' }}</p>
    </div>
  </section>
  <div class="line info">
    <span class="hint">{{ options.url }}</span>
    <router-link :to="{ name: 'system-modules' }">功能管理</router-link>
  </div>

  <FormDialog v-model="dialog" size="sm" :title="manual ? '试问一次' : '持续检测'" :loading="busy"
    :confirm-text="manual ? '发送试问' : options.interval ? '保存' : '开启检测'" :disabled="!model || conflict"
    :close-on-click-modal="false" :before-close="(done: () => void) => { if (!busy) done() }" @submit="run()">
    <el-form-item label="检测模型">
      <el-select v-model="model" :disabled="busy" filterable>
        <el-option v-for="m in options.models" :key="m" :value="m" />
      </el-select>
    </el-form-item>
    <el-form-item v-if="!manual" label="检测间隔（分钟）">
      <el-radio-group v-model="interval" aria-label="检测间隔（分钟）" :disabled="busy">
        <el-radio-button v-for="n in panel.intervals" :key="n" :value="n">{{ n }}</el-radio-button>
      </el-radio-group>
    </el-form-item>
    <p>{{ manual ? '发送 1 次试问' : '预计每天发送 ' + 1440 / interval + ' 次试问' }}，消耗{{ options.unified ? '检测' : '网页调用' }}密钥的额度。</p>
  </FormDialog>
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
.line, h3, .actions, .key { display: flex; align-items: center; gap: 8px; }
.line, .actions { flex-wrap: wrap; }
h3 { margin: 0; font-size: var(--el-font-size-medium); font-weight: 600; }
h3 .el-icon { color: var(--el-color-primary); font-size: var(--el-font-size-large); }
.actions { margin-left: auto; }
.actions .el-button + .el-button { margin: 0; }
p { margin: 12px 0 0; line-height: 1.5; overflow-wrap: anywhere; }
.hint, .legend, dt { color: var(--lab-text-3); font-size: var(--el-font-size-small); overflow-wrap: anywhere; }
.warn { color: var(--el-color-warning); }
.time { display: inline-block; }
dl { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin: 24px 0 16px; }
dd { margin: 4px 0 0; font-size: var(--el-font-size-extra-large); font-weight: 600; font-variant-numeric: tabular-nums; }
.timeline { display: flex; gap: 4px; }
.timeline span { flex: 1; border-radius: 4px; height: 28px; background: var(--fill); }
.ok { --fill: var(--el-color-success-light-3); }
.failed { --fill: var(--el-color-danger); }
.empty { --fill: var(--lab-border); }
.legend { margin-top: 8px; }
.legend > :last-child:not(.key) { margin-left: auto; }
.key { gap: 4px; }
.key::before { content: ''; width: 8px; height: 8px; background: var(--fill); border-radius: 50%; }
.access { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 24px; padding: 24px 0; }
.access.shared { grid-template-columns: 1fr; }
.info { border-top: 1px solid var(--lab-border); padding-top: 16px; justify-content: space-between; }
@media (max-width: 720px) {
  .health { padding: 16px; }
  .access { grid-template-columns: minmax(0, 1fr); }
  .actions { margin: 4px 0 0; width: 100%; }
  .timeline { gap: 2px; }
  dd { font-size: var(--el-font-size-medium); }
}
</style>
