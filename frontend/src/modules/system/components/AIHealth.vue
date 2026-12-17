<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { ChatDotRound, Monitor, Refresh, Setting, VideoPause, VideoPlay } from '@element-plus/icons-vue'
import { ApiError } from '@/api/client'
import FormDialog from '@/components/FormDialog.vue'
import IconButton from '@/components/IconButton.vue'
import AIHealthCard from '@/components/AIHealthCard.vue'
import { showActionError } from '@/utils/errors'
import { latency, resultLabel } from '@/utils/aiStatus'
import { systemApi, type AIService } from '../api'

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
const card = ref<InstanceType<typeof AIHealthCard>>()
const conflict = ref(false)
const busy = ref(false)
const dialog = ref(false)
const manual = ref(false)
const interval = ref(15)
const model = ref('')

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
      await card.value?.refresh()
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
  <AIHealthCard ref="card" :read="systemApi.health" :revision="panel.revision" :conflict="conflict"
    @stale="conflict = true" @reload="emit('reload')">
    <IconButton v-if="canProbe" label="试问一次" :icon="Refresh" :disabled="busy || conflict" @click="open(true)" />
    <IconButton v-if="canProbe" :label="options.interval ? '调整' : '开启检测'" :icon="options.interval ? Setting : VideoPlay"
      :disabled="busy || conflict" @click="open(false)" />
    <IconButton v-if="options.interval" label="停止检测" :icon="VideoPause" :disabled="busy || conflict" @click="run(true)" />
  </AIHealthCard>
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
</template>

<style scoped>
.line, h3 { display: flex; align-items: center; gap: 8px; }
.line { flex-wrap: wrap; }
h3 { margin: 0; font-size: var(--el-font-size-medium); font-weight: 600; }
h3 .el-icon { color: var(--el-color-primary); font-size: var(--el-font-size-large); }
p { margin: 12px 0 0; line-height: 1.5; overflow-wrap: anywhere; }
.hint { color: var(--lab-text-2); font-size: var(--el-font-size-small); overflow-wrap: anywhere; }
.access { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 24px; padding: 24px 0; }
.access.shared { grid-template-columns: 1fr; }
.info { border-top: 1px solid var(--lab-border); padding-top: 16px; justify-content: space-between; }
@media (max-width: 720px) {
  .access { grid-template-columns: minmax(0, 1fr); }
}
</style>
