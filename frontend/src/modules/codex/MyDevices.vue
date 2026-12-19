<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowDown, ArrowRight, Delete, EditPen, Monitor, Refresh } from '@element-plus/icons-vue'
import { ApiError } from '@/api/client'
import FormDialog from '@/components/FormDialog.vue'
import IconButton from '@/components/IconButton.vue'
import { useAuthStore } from '@/stores/auth'
import { formatTime } from '@/utils/format'
import { showActionError } from '@/utils/errors'
import DeviceTask from './DeviceTask.vue'
import { devices, type Device } from './api'
import { takeHandoff } from './handoff'

defineProps<{ windows?: boolean }>()
const emit = defineEmits<{ draft: [text: string] }>()
const auth = useAuthStore()
const owner = auth.user!
const rows = ref<Device[]>([])
const selected = ref('')
const panels = ref<InstanceType<typeof DeviceTask>[]>([])
const panel = computed(() => panels.value[0])
const saving = ref(false)
const error = ref(false)
const open = ref(false)
const name = ref('')
const rename = ref<Device>()
let invitation: ReturnType<typeof takeHandoff>
let waiting: { id: string; until: number } | undefined
let active = true
let timer: number | undefined
let controller: AbortController | undefined

function reset() {
  if (selected.value && panel.value?.draft.trim() && auth.user?.id === owner.id) emit('draft', panel.value.draft)
  selected.value = ''
}

async function refresh() {
  if (!active) return
  clearTimeout(timer)
  controller?.abort()
  const req = controller = new AbortController()
  const timeout = window.setTimeout(() => req.abort(), 8000)
  let retry = true
  try {
    const data = await devices.list(req.signal)
    if (controller !== req || !active) return
    if (!Array.isArray(data) || req.signal.aborted) throw new Error()
    if (selected.value && !data.some(d => d.id === selected.value)) reset()
    rows.value = data
    error.value = false
    if (waiting && data.some(d => d.id === waiting?.id)) {
      waiting = undefined
      ElMessage.success('已绑定电脑')
    }
  } catch (err) {
    if (controller !== req || !active) return
    if (err instanceof ApiError && [401, 403, 404].includes(err.status)) {
      retry = false
      reset()
      rows.value = []
    }
    error.value = true
  } finally {
    clearTimeout(timeout)
    if (controller === req && active && retry && !document.hidden) {
      if (waiting && waiting.until <= Date.now()) {
        waiting = undefined
        ElMessage.warning('电脑未完成连接，请重新打开助手')
      }
      if (waiting || rows.value.length || error.value) timer = window.setTimeout(refresh, waiting ? 2500 : 30000)
    }
  }
}

async function toggle(row: Device) {
  if (panel.value?.busy) return
  if (panel.value?.draft.trim() && !await ElMessageBox.confirm('未发送的文字将被清除。', '关闭当前任务视图', {
    confirmButtonText: '清除', cancelButtonText: '留下',
  }).then(() => true, () => false)) return
  if (active && !panel.value?.busy && rows.value.some(d => d.id === row.id))
    selected.value = selected.value === row.id ? '' : row.id
}

function edit(row?: Device) {
  const incoming = row ? undefined : takeHandoff()
  if (saving.value || open.value || (!row && !incoming)) return
  invitation = incoming
  rename.value = row
  name.value = row?.label ?? ''
  open.value = true
}

async function save() {
  const label = name.value.trim()
  if (!label || saving.value || auth.user?.id !== owner.id) return
  saving.value = true
  try {
    if (rename.value) {
      await devices.rename(rename.value.id, label)
    } else if (invitation && invitation.until > Date.now()) {
      const { id } = await devices.authorize(invitation.challenge, label, owner.id)
      if (!active) return
      waiting = { id, until: Date.now() + 120_000 }
      ElMessage.success('已授权，请回到助手完成连接')
    } else {
      ElMessage.warning('授权请求已过期，请从助手重新发起')
    }
    open.value = false
    void refresh()
  } catch (err) {
    if (active) showActionError(err)
  } finally {
    saving.value = false
  }
}

async function revoke(row: Device) {
  if (!await ElMessageBox.confirm('助手独立启动的任务可能中断，已接续的桌面任务仍在电脑上。重新连接需要再次授权。', '撤销「' + row.label + '」的授权', {
    type: 'warning', confirmButtonText: '撤销授权', cancelButtonText: '取消',
  }).then(() => true, () => false) || !active || saving.value) return
  saving.value = true
  try {
    await devices.revoke(row.id)
    if (!active) return
    if (selected.value === row.id) reset()
    rows.value = rows.value.filter(d => d.id !== row.id)
    void refresh()
  } catch (err) {
    if (active) showActionError(err)
  } finally {
    saving.value = false
  }
}

function authorize() { edit() }
function visible() { if (!document.hidden) void refresh() }
onMounted(() => {
  window.addEventListener('phase-handoff', authorize)
  document.addEventListener('visibilitychange', visible)
  authorize()
  void refresh()
})
onBeforeUnmount(() => {
  active = false
  reset()
  controller?.abort()
  clearTimeout(timer)
  window.removeEventListener('phase-handoff', authorize)
  document.removeEventListener('visibilitychange', visible)
})
</script>

<template>
  <el-card v-if="rows.length || error" class="my-devices" shadow="never">
    <section aria-label="我的设备">
      <div class="bar">
        <h2>我的设备</h2>
        <IconButton :icon="Refresh" label="刷新设备" @click="refresh" />
      </div>
      <el-alert v-if="error" type="warning" :closable="false" title="无法更新设备列表，请刷新重试" />
      <div v-for="row in rows" :key="row.id" class="device">
        <div class="bar">
          <button class="pick" type="button" :aria-expanded="row.id === selected" :disabled="panel?.busy"
            :aria-label="row.label" @click="toggle(row)">
            <el-icon class="monitor"><Monitor /></el-icon>
            <span>{{ row.label }}</span>
            <el-tag class="status-tag" :type="row.online ? 'success' : 'info'">{{ row.online ? '在线' : '离线' }}</el-tag>
            <el-icon><ArrowDown v-if="row.id === selected" /><ArrowRight v-else /></el-icon>
          </button>
          <IconButton :icon="EditPen" :label="'重命名' + row.label" :disabled="saving" @click="edit(row)" />
          <IconButton :icon="Delete" :label="'撤销' + row.label + '的授权'" :disabled="saving" @click="revoke(row)" />
        </div>
        <template v-if="row.id === selected">
          <div v-if="!row.online" class="seen">
            {{ row.seen_at ? '上次在线 ' + formatTime(row.seen_at) : '等待电脑连接' }}
          </div>
          <DeviceTask ref="panels" :device="row" @refresh="refresh" />
        </template>
      </div>
    </section>
  </el-card>

  <FormDialog v-model="open" :title="rename ? '重命名设备' : '授权电脑远程连接'" size="sm"
    :confirm-text="rename ? '保存' : '授权连接'" :loading="saving" :disabled="!name.trim()" @submit="save">
    <template v-if="!rename" #before>
      <p><strong>{{ owner.name }}（{{ owner.username }}）</strong> · {{ owner.group?.name }}</p>
      <p>仅当你刚在自己的电脑上开启远程连接时授权。这个账号能接续所选目录中的任务、发起新任务和审批操作。已有任务沿用电脑上的执行权限。</p>
    </template>
    <el-form-item label="设备名称" required>
      <el-input v-model="name" maxlength="32" clearable placeholder="例如，实验室电脑" :disabled="saving" />
    </el-form-item>
  </FormDialog>
</template>

<style scoped>
.bar, .pick { display: flex; align-items: center; gap: 8px; }
h2 { flex: 1; margin: 0; font-size: var(--el-font-size-large); font-weight: 600; }
.device { margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--lab-border); }
.pick {
  flex: 1; min-width: 0; min-height: 44px; padding: 4px 8px; background: transparent; color: inherit; border: 0;
  text-align: left; font: inherit; cursor: pointer; border-radius: var(--lab-radius);
}
.pick:hover { background: var(--lab-bg-subtle); }
.pick > span:first-of-type { flex: 1; overflow-wrap: anywhere; font-weight: 500; }
.pick .el-icon { flex: none; color: var(--lab-text-3); }
.monitor { font-size: var(--el-font-size-extra-large); }
.seen, p { overflow-wrap: anywhere; line-height: 1.6; margin: 8px 0 16px; }
.seen { font-size: var(--el-font-size-small); color: var(--lab-text-3); }
@media (max-width: 768px) {
  .my-devices { order: -1; }
}
@media (max-width: 520px) {
  .monitor { display: none; }
  .bar { gap: 4px; }
}
</style>
