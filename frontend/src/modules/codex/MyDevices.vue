<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowRight, Delete, EditPen, Monitor, Refresh, Setting } from '@element-plus/icons-vue'
import { ApiError } from '@/api/client'
import FormDialog from '@/components/FormDialog.vue'
import IconButton from '@/components/IconButton.vue'
import { useAuthStore } from '@/stores/auth'
import { formatTime } from '@/utils/format'
import { showActionError } from '@/utils/errors'
import DeviceTask from './DeviceTask.vue'
import { devices, type Device } from './api'
import { takeHandoff, takeHistoryRequest } from './handoff'

defineProps<{ assistant?: string | undefined }>()
const emit = defineEmits<{ draft: [text: string] }>()
const auth = useAuthStore()
const owner = auth.user!
const rows = ref<Device[]>([])
const online = computed(() => rows.value.filter(row => row.online))
const showing = ref(false)
// Once opened, the remote view stays loaded (connection, list, read conversations) until this page closes.
const opened = ref(false)
const prefer = ref('')
const manage = ref(false)
const guide = ref(false)
const panel = ref<InstanceType<typeof DeviceTask>>()
let requested = false
const saving = ref(false)
const asked = ref(false) // refreshed by hand; the timer stays silent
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
  if (opened.value && panel.value?.draft.trim() && auth.user?.id === owner.id) emit('draft', panel.value.draft)
  showing.value = opened.value = false
}

// One history entry for each step into the remote view, all with the same address: back closes the file, then the
// conversation, then the list, instead of leaving the page. The entries know their depth, also after a reload.
const route = useRoute(), router = useRouter()
const depth = () => Number(history.state?.remote) || 0
const level = computed(() => showing.value ? panel.value?.level : 0) // undefined: the view is still being set up
const restore = ref(0) // the depth to come back to after a reload, until the computers are known
let stepping = false
async function follow() {
  if (stepping || !active || level.value === undefined) return
  stepping = true
  try {
    while (active && depth() < level.value) {
      const from = depth()
      await router.push({ path: route.path, query: route.query, force: true, state: { remote: from + 1 } })
      if (depth() !== from + 1) return
    }
    if (active && depth() > level.value) {
      const arrived = new Promise<void>(resolve => { window.addEventListener('popstate', () => resolve(), { once: true }); setTimeout(resolve, 1000) })
      history.go(level.value - depth())
      await arrived
    }
  } finally { stepping = false }
  if (active && depth() !== level.value) void nextTick(follow)
}
watch(level, () => void follow(), { flush: 'post' })
watch(panel, view => { if (view) restore.value = 0 }, { flush: 'post' })
function stepped() {
  if (stepping || !active || restore.value) return
  const to = depth()
  if (showing.value) {
    if (to) panel.value?.show(to)
    else closeHistory()
  } else if (to && opened.value) { // forward: as it was left, on the computer it was left on
    showing.value = true
    void nextTick(() => panel.value?.resume())
  } else if (to && online.value.length) openDevice()
  void nextTick(follow)
}

function openDevice(id = online.value[0]?.id ?? '') {
  prefer.value = online.value.length > 1 ? id : ''
  opened.value = showing.value = true
  void nextTick(() => panel.value?.resume())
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
    if (opened.value && !rows.value.some(row => data.some(d => d.id === row.id))) reset()
    rows.value = data
    await nextTick() // the view must know which computer went offline before the next request is planned
    if (controller !== req || !active) return
    if (requested && !open.value) {
      requested = false
      if (online.value.length) openDevice()
      else ElMessage.info('暂无在线电脑，请在助手中开启远程连接')
    }
    if (restore.value) {
      // The reader may have gone back meanwhile, or the computer may be off: then there is nothing to come back to.
      if (!opened.value && depth() && online.value.length) {
        restore.value = depth()
        openDevice()
      } else {
        restore.value = 0
        void follow()
      }
    }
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
    if (controller === req) asked.value = false
    if (controller === req && active && retry && !document.hidden) {
      if (waiting && waiting.until <= Date.now()) {
        waiting = undefined
        ElMessage.warning('电脑未完成连接，请重新打开助手')
      }
      // A computer that changed network is usually back in seconds, with its conversation still open here.
      const delay = waiting ? 2500 : showing.value && panel.value?.offline ? 5000 : 30000
      if (waiting || rows.value.length || error.value) timer = window.setTimeout(refresh, delay)
    }
  }
}

// Hiding keeps drafts and the list; the open conversation is released so the desktop app can continue it.
function closeHistory() {
  if (panel.value?.busy) return ElMessage.info('正在等待电脑确认，请稍候')
  panel.value?.pause()
  showing.value = false
}

function openHistory() {
  if (takeHistoryRequest()) { requested = true; void refresh() }
}

function edit(row?: Device) {
  if (saving.value || open.value) return
  const incoming = row ? undefined : takeHandoff()
  if (!row && !incoming) return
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
  window.addEventListener('phase-history', openHistory)
  requested = takeHistoryRequest()
  window.addEventListener('popstate', stepped)
  restore.value = depth()
  document.addEventListener('visibilitychange', visible)
  authorize()
  void refresh()
})
onBeforeUnmount(() => {
  active = false
  reset()
  controller?.abort()
  clearTimeout(timer)
  window.removeEventListener('popstate', stepped)
  window.removeEventListener('phase-handoff', authorize)
  window.removeEventListener('phase-history', openHistory)
  document.removeEventListener('visibilitychange', visible)
})
</script>

<template>
  <el-card v-if="rows.length || error" class="my-devices" shadow="never">
    <template #header>
      <div class="bar">
        <h2>我的设备</h2>
        <IconButton v-if="rows.length" :icon="Setting" label="管理设备" :aria-expanded="manage" @click="manage = !manage" />
        <IconButton :icon="Refresh" label="刷新设备" :loading="asked" @click="asked = true; refresh()" />
      </div>
    </template>
    <el-alert v-if="error" type="warning" :closable="false" title="无法更新设备列表，请刷新重试" />
    <button v-for="pc in online" :key="pc.id" type="button" class="pick bar" :aria-label="'打开' + pc.label + '的 Codex 对话'"
      @click="openDevice(pc.id)">
      <img src="@/assets/phase-codex.svg" alt="" width="36" height="36" />
      <strong class="grow">{{ pc.label }}</strong>
      <el-tag type="success" round effect="light">在线</el-tag>
      <el-icon><ArrowRight /></el-icon>
    </button>
    <template v-if="manage || rows.some(row => !row.online)">
      <div v-for="row in rows.filter(row => manage || !row.online)" :key="row.id" class="bar device">
        <span class="grow">{{ row.label }}
          <small v-if="!row.online && row.seen_at">最后在线 {{ formatTime(row.seen_at) }}</small>
        </span>
        <el-tag :type="row.online ? 'success' : 'info'" round effect="light">{{ row.online ? '在线' : '离线' }}</el-tag>
        <IconButton :icon="EditPen" :label="'重命名' + row.label" :disabled="saving" @click="edit(row)" />
        <IconButton :icon="Delete" :label="'撤销' + row.label + '的授权'" :disabled="saving" @click="revoke(row)" />
      </div>
    </template>
  </el-card>
  <el-card v-else-if="assistant" class="my-devices device-guide" shadow="never">
    <button type="button" class="pick bar" :aria-expanded="guide" @click="guide = !guide">
      <el-icon class="monitor"><Monitor /></el-icon>
      <span class="grow"><strong>远程连接</strong><small>在手机或另一台电脑上继续本机对话</small></span>
      <el-icon :class="{ expanded: guide }"><ArrowRight /></el-icon>
    </button>
    <ol v-if="guide">
      <li>打开 {{ assistant }}。只用个人订阅时，首次选「只用远程」。</li>
      <li>核对站点，打开「远程连接」。在网页授权后，回到助手确认账号和设备。</li>
      <li>要继续桌面上的对话，先保存工作，再点「重启 ChatGPT」。</li>
      <li>在「我的设备」点开这台电脑。</li>
    </ol>
  </el-card>

  <el-dialog v-if="opened" :model-value="showing" fullscreen class="codex-history" title="远程对话" :show-close="false"
    :close-on-click-modal="false" :before-close="() => panel?.dismiss()">
    <DeviceTask ref="panel" :devices="rows" :owner="owner.id" :prefer="prefer" :restore="restore" @refresh="refresh" @close="closeHistory" />
  </el-dialog>

  <FormDialog v-model="open" :title="rename ? '重命名设备' : '授权电脑远程连接'" size="sm"
    :confirm-text="rename ? '保存' : '授权连接'" :loading="saving" :disabled="!name.trim()" @submit="save">
    <template v-if="!rename" #before>
      <p><strong>{{ owner.name }}（{{ owner.username }}）</strong> · {{ owner.group?.name }}</p>
      <p>仅在你刚开启远程连接时授权。此账号可查看和继续这台电脑上当前用户的全部 Codex 对话，包括个人订阅的历史。已有对话沿用本机权限，可发起任务、审批命令和文件修改。电脑端允许后，可预览和下载对话工作目录内的相关文件，也可为单条对话选择完全访问，读写文件、执行命令无需逐次批准。</p>
    </template>
    <el-form-item label="设备名称" required>
      <el-input v-model="name" maxlength="32" clearable placeholder="例如，实验室电脑" :disabled="saving" />
    </el-form-item>
  </FormDialog>
</template>

<style scoped>
.bar { display: flex; align-items: center; gap: 8px; }
h2 { flex: 1; margin: 0; font-size: var(--el-font-size-large); font-weight: 600; }
.grow { min-width: 0; flex: 1; overflow-wrap: anywhere; }
.device { padding: 12px 0; }
.device + .device, .pick + .device { margin-top: 8px; border-top: 1px solid var(--lab-border); }
.pick { width: 100%; min-height: 48px; padding: 4px 8px; background: transparent; color: inherit; border: 0;
  text-align: left; font: inherit; cursor: pointer; border-radius: var(--lab-radius); }
.pick:hover { background: var(--lab-bg-subtle); }
.pick .el-icon { flex: none; color: var(--lab-text-3); }
.pick .monitor { padding: 8px; font-size: var(--el-font-size-extra-large); color: var(--lab-selected-fg);
  background: var(--lab-selected-bg); border-radius: 12px; }
.expanded { transform: rotate(90deg); }
small, p, ol { overflow-wrap: anywhere; line-height: 1.6; }
small { display: block; margin-top: 4px; font-size: var(--lab-caption); color: var(--lab-text-3); }
ol { margin: 12px 0 0; padding-left: 20px; }
@media (max-width: 768px) {
  .my-devices { order: -1; }
  .device-guide { order: 3; }
}
</style>

<style>
.el-dialog.codex-history.is-fullscreen { padding: 0; height: 100dvh; overflow: hidden; }
.el-dialog.codex-history > .el-dialog__header { display: none; }
.el-dialog.codex-history > .el-dialog__body { height: 100%; padding: 0; overflow: hidden; }
</style>
