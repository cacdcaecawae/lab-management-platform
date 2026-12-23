<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Monitor, Refresh, Setting, VideoPause, VideoPlay } from '@element-plus/icons-vue'
import { ApiError } from '@/api/client'
import FormDialog from '@/components/FormDialog.vue'
import IconButton from '@/components/IconButton.vue'
import AIHealthCard from '@/components/AIHealthCard.vue'
import { showActionError } from '@/utils/errors'
import { latency, resultLabel } from '@/utils/aiStatus'
import { systemApi, type AIService } from '../api'
import AIModelCheck from './AIModelCheck.vue'

const props = defineProps<{ panel: AIService }>()
const emit = defineEmits<{ saved: [data: AIService]; reload: [] }>()
const options = props.panel.options
const canProbe = props.panel.has_web_key && options.models.length > 0
const enabled = !props.panel.enabled || props.panel.enabled.some(k => k === 'ai' || k === 'codex')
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
  <AIModelCheck />
  <section class="access" aria-label="服务配置">
    <div class="line">
      <h3><el-icon><Monitor /></el-icon>网页与本地 Codex</h3>
      <el-tag class="status-tag" type="info">
        {{ !panel.has_admin_key ? '待配置' : !enabled ? '全站关闭' : !options.groups.length ? '未开放' : options.groups.length + ' 个课题组' }}
      </el-tag>
    </div>
    <p class="hint">联网搜索{{ options.search ? '已启用' : '未启用' }} · 文档预览{{ panel.documents ? '已配置' : '未配置' }}</p>
    <p class="hint">{{ options.pool ? '已指定账号组' : '未限制账号组' }} · 远程连接{{ (!panel.enabled || panel.enabled.includes('handoff')) && options.handoff_groups.length ? '已配置' : '未开放' }}</p>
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
    <p>{{ manual ? '发送 1 次试问' : '预计每天发送 ' + 1440 / interval + ' 次试问' }}，消耗检测密钥的额度。</p>
  </FormDialog>
</template>

<style scoped>
.line, h3 { display: flex; align-items: center; gap: 8px; }
.line { flex-wrap: wrap; }
h3 { margin: 0; font-size: var(--el-font-size-medium); font-weight: 600; }
h3 .el-icon { color: var(--el-color-primary); font-size: var(--el-font-size-large); }
p { margin: 12px 0 0; line-height: 1.5; overflow-wrap: anywhere; }
.hint { color: var(--lab-text-2); font-size: var(--el-font-size-small); overflow-wrap: anywhere; }
.access { padding: 24px 0; }
.info { border-top: 1px solid var(--lab-border); padding-top: 16px; justify-content: space-between; }
</style>
