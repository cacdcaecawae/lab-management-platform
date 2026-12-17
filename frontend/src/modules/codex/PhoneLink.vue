<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Cellphone, CopyDocument, Download, Plus, Refresh } from '@element-plus/icons-vue'
import FormDialog from '@/components/FormDialog.vue'
import IconButton from '@/components/IconButton.vue'
import { ApiError } from '@/api/client'
import { useUnsavedGuard } from '@/composables/useUnsavedGuard'
import { showActionError } from '@/utils/errors'
import { codex, handoffs, type Device } from './api'
import { command, readTask, secret, takeHandoff, type Action, type Task } from './handoff'

const emit = defineEmits<{ draft: [text: string] }>()
const initial = takeHandoff()
const incoming = ref(!!initial)
const devices = ref<Device[]>([])
const selected = ref(initial?.id ?? '')
const current = computed(() => devices.value.find(d => d.id === selected.value))
const keyring = new Map<string, string>()
if (initial) keyring.set(initial.id, initial.secret)
const task = ref<Task>()
const log = ref<HTMLElement>()
const question = ref('')
const turn = computed(() => task.value?.turn ?? task.value?.revision)
let draftTurn: string | undefined
watch(question, text => {
  if (!text.trim()) draftTurn = undefined
  else draftTurn ??= turn.value
}, { flush: 'sync' })
const label = ref('')
const adding = ref(false)
const saving = ref(false)
const pairCode = ref('')
const qr = ref('')
const showQR = ref(false)
const error = ref('')
const states = { waiting: '等待提问', running: '正在处理', command: '等待审批', file: '等待审批', attention: '等待确认', done: '已完成', stopped: '已中断', failed: '任务失败' }
const approval = computed(() => task.value?.state === 'command' || task.value?.state === 'file')
const pending = ref<{ id: string; text: string; request: AbortController }>()
const status = computed(() => {
  if (error.value) return '连接异常'
  if (!current.value?.paired) return '等待配对'
  if (!current.value.online) return '电脑离线'
  return task.value ? states[task.value.state] : '已连接'
})
let controller: AbortController | undefined
let timer: number | undefined
let receiptTimer: number | undefined
let active = true
let version = ''
useUnsavedGuard({}, () => true, () => !!question.value.trim() || !!pending.value)

function scanned() {
  const link = takeHandoff()
  if (!link) return
  if (saving.value || pending.value) return ElMessage.info('请在当前操作结束后重新扫码')
  keyring.set(link.id, link.secret)
  incoming.value = true
  if (link.id === selected.value) void refresh()
  else if (question.value.trim()) void choose(link.id)
  else select(link.id)
}

function clearPending() {
  clearTimeout(receiptTimer)
  pending.value?.request.abort()
  pending.value = undefined
}

async function choose(id: string) {
  if (question.value.trim() && !await ElMessageBox.confirm('这条未发送的补充要求将被清除。', current.value ? '切换电脑' : '清除草稿', {
    confirmButtonText: current.value ? '切换' : '清除', cancelButtonText: '留下',
  }).then(() => true, () => false)) return
  if (active && !pending.value && (!id || devices.value.some(d => d.id === id))) select(id)
}

function select(id: string, keepDraft = false) {
  task.value = undefined
  clearPending()
  if (!keepDraft) question.value = ''
  pairCode.value = qr.value = ''
  showQR.value = false
  selected.value = id
  void refresh()
}

async function refresh() {
  if (!active) return
  clearTimeout(timer)
  controller?.abort()
  const request = new AbortController()
  controller = request
  const { signal } = request
  const timeout = window.setTimeout(() => request.abort(), 8000)
  const id = selected.value
  let retry = true
  try {
    const key = keyring.get(id)
    const rows = await codex.devices(key ? id : '', task.value ? version : '', signal)
    if (signal.aborted || !Array.isArray(rows) || rows.some(row => !row?.id)) throw new Error('未收到完整设备列表')
    devices.value = rows
    error.value = ''
    if (id && !current.value) {
      keyring.delete(id)
      ElMessage.info('这台电脑的连接已结束，或当前账号无法访问')
      if (question.value.trim()) return select('', true)
    }
    if (!current.value && !question.value.trim() && (id || rows.length)) return select(rows[0]?.id ?? '')
    if (current.value?.paired) pairCode.value = ''
    const packet = current.value?.snapshot
    if (packet && key) {
      const view = await readTask(key, id, packet)
      if (signal.aborted) return
      version = current.value!.version
      const el = log.value
      task.value = view
      if (el && el.scrollHeight - el.scrollTop - el.clientHeight < 96) {
        void nextTick(() => { el.scrollTop = el.scrollHeight })
      }
      const op = pending.value
      const note = op?.id === view.receipt ? view.note : view.receipts?.find(r => r.id === op?.id)?.note
      if (op && note) {
        if (note === '已补充到当前任务' && op.text === question.value.trim()) question.value = ''
        ElMessage.info(note)
        clearPending()
      }
    }
  } catch (e) {
    if (active && controller === request) {
      task.value = undefined
      retry = !(e instanceof ApiError && [401, 403, 404].includes(e.status))
      error.value = '无法读取连接，请检查网络、登录状态或重新扫码。'
    }
  } finally {
    clearTimeout(timeout)
    if (retry && active && controller === request && (devices.value.length || id) && !document.hidden)
      timer = window.setTimeout(refresh, 2000)
  }
}
function onVisible() { if (!document.hidden) void refresh() }
onMounted(() => {
  document.addEventListener('visibilitychange', onVisible)
  window.addEventListener('phase-handoff', scanned)
  void refresh()
})
onBeforeUnmount(() => {
  if (question.value.trim()) emit('draft', question.value)
  active = false
  controller?.abort()
  clearTimeout(timer)
  document.removeEventListener('visibilitychange', onVisible)
  window.removeEventListener('phase-handoff', scanned)
  clearPending()
  keyring.clear()
})

async function add() {
  if (saving.value || !label.value.trim()) return
  saving.value = true
  try {
    const key = secret()
    const { id, ticket } = await codex.pair(label.value.trim())
    if (!active) return
    keyring.set(id, key)
    select(id)
    pairCode.value = location.origin + handoffs + id + '/agent/#' + ticket + '.' + key
    label.value = ''
    adding.value = false
  } catch (err) {
    showActionError(err)
  } finally {
    saving.value = false
  }
}

async function copyPair() {
  try {
    await navigator.clipboard.writeText(pairCode.value)
    ElMessage.success('配对码已复制，请只粘贴到自己的连接程序中')
  } catch {
    ElMessage.warning('请允许此站点写入剪贴板后再试')
  }
}

async function displayQR() {
  const id = selected.value
  const key = keyring.get(id)
  if (!key) return
  try {
    const { default: QRCode } = await import('qrcode')
    const image = await QRCode.toDataURL(location.origin + '/codex#phase=' + id + '.' + key, { width: 276, margin: 4 })
    if (active && id === selected.value) {
      qr.value = image
      showQR.value = true
    }
  } catch (err) {
    showActionError(err)
  }
}

async function act(kind: Action | 'disconnect') {
  const id = selected.value
  const revision = task.value?.revision
  if (kind === 'steer' && draftTurn !== turn.value && !await ElMessageBox.confirm(
    '这段补充写于上一轮。要发送到电脑当前的任务吗？', '电脑已开始新任务',
    { type: 'warning', confirmButtonText: '发送到当前任务', cancelButtonText: '保留草稿' },
  ).then(() => true, () => false)) return
  if (kind !== 'steer') {
    const heading = { disconnect: '断开这台电脑', stop: '停止当前任务', decline: '拒绝本次请求' }[kind]
    const hint = kind === 'disconnect' ? '手机将停止接收内容，电脑上的任务可以继续。' :
      '这会影响电脑上正在处理的任务。'
    if (!await ElMessageBox.confirm(hint, heading, {
      type: 'warning', confirmButtonText: heading, cancelButtonText: '取消',
    }).then(() => true, () => false)) return
  }
  if (saving.value || !active || id !== selected.value) return
  saving.value = true
  try {
    if (kind === 'disconnect') {
      await codex.disconnect(id)
      keyring.delete(id)
      if (selected.value === id) select('', true)
      return
    }
    const key = keyring.get(id)
    const text = kind === 'steer' ? question.value.trim() : ''
    if (!key || !revision || revision !== task.value?.revision || pending.value || !current.value?.online || error.value) {
      ElMessage.warning('电脑状态已变化，请重新核对')
      return
    }
    const op = { id: crypto.randomUUID(), kind, revision, text }
    const packet = await command(key, id, op)
    if (active && id === selected.value && revision === task.value?.revision) {
      const request = new AbortController()
      pending.value = { id: op.id, text, request }
      receiptTimer = window.setTimeout(() => {
        clearPending()
        ElMessage.warning('电脑尚未确认，请先核对任务再操作')
      }, 14000)
      try {
        await codex.send(id, packet, request.signal)
      } catch (err) {
        if (!active || pending.value?.id !== op.id) return
        if (err instanceof ApiError && err.status < 500) {
          clearPending()
          throw err
        }
        ElMessage.warning('未收到提交结果，正在等待电脑确认，请勿重复发送')
      }
    }
  } catch (err) {
    showActionError(err)
  } finally {
    saving.value = false
    void refresh()
  }
}
</script>

<template>
  <el-card shadow="never" :class="{ landing: incoming }">
    <section aria-label="手机接续">
      <div class="bar">
        <el-icon class="mark"><Cellphone /></el-icon>
        <h2>手机接续</h2>
        <IconButton :icon="Refresh" label="刷新连接" @click="refresh" />
        <el-button v-if="!incoming" :icon="Plus" :disabled="devices.length >= 4 || !!pending || !!question.trim()" @click="adding = true">连接电脑</el-button>
      </div>
      <el-alert v-if="error" type="warning" :title="error" :closable="false" />
      <template v-if="(!current?.online || !task || error) && question.trim()">
        <p>下方是还没确认发送的补充要求，可以选中复制。</p>
        <el-input type="textarea" aria-label="保留的草稿" readonly :model-value="question" :autosize="{ minRows: 2, maxRows: 6 }" />
        <el-button v-if="!current" text type="danger" @click="choose(devices[0]?.id ?? '')">清除草稿</el-button>
      </template>
      <el-empty v-else-if="!current && !error" :image-size="56" description="在电脑上开启一条 Phase 任务，离开时用手机查看进度、补充要求。" />
      <template v-if="current && !error">
        <div class="bar narrow">
          <el-select :model-value="selected" aria-label="选择电脑" :disabled="saving || !!pending" @change="choose">
            <el-option v-for="d in devices" :key="d.id" :value="d.id" :label="d.label" />
          </el-select>
          <el-tag class="status-tag" :type="current.online && !error ? 'success' : 'info'" role="status">{{ status }}</el-tag>
        </div>
        <template v-if="pairCode">
          <p>在电脑运行连接程序，按提示粘贴配对码。核对电脑上显示的本人账号和目录，确认后再发起任务。</p>
          <el-button type="primary" :icon="CopyDocument" @click="copyPair">复制配对码</el-button>
        </template>
        <p v-else-if="!current.paired">请在生成配对码的电脑页面完成连接。</p>
        <p v-else-if="!keyring.has(selected)">请用手机扫描连接电脑页面上的二维码，并登录本人账号。</p>
        <p v-else-if="!current.online">等待电脑重新连接。超过一分钟未恢复，本次共享将结束。</p>
        <p v-else-if="!task">正在同步电脑状态…</p>
        <template v-else>
          <p v-if="task.state === 'waiting'">等待电脑发出消息。请保持这次打开的 Codex 命令行运行。</p>
          <div v-else ref="log" class="thread" role="log" aria-label="当前任务">
            <div v-if="task.question" class="bubble">{{ task.question }}</div>
            <div class="answer">{{ task.answer || (task.state === 'running' ? '正在处理…' : '') }}</div>
          </div>
          <el-alert v-if="approval" type="warning" show-icon :closable="false"
            :title="task.state === 'file' ? '电脑上有文件修改请求' : '电脑上有命令执行请求'"
            :description="(task.approvals > 1 ? '共 ' + task.approvals + ' 项，当前为第一项。' : '') + '请在电脑核对内容并批准。手机只能拒绝。'" />
          <el-alert v-else-if="task.state === 'attention'" type="warning" show-icon :closable="false"
            title="Codex 需要你在电脑上确认或回答问题" />
          <el-input v-else-if="task.state === 'running' || question" v-model="question" type="textarea" aria-label="补充要求"
            :readonly="saving || !!pending" :autosize="{ minRows: 2, maxRows: 6 }" :maxlength="800" placeholder="给当前任务补充要求…" />
          <div v-if="approval || task.state === 'attention' || task.state === 'running'" class="bar actions">
            <el-button text type="danger" :disabled="!!pending || saving" @click="act('stop')">停止任务</el-button>
            <span v-if="pending" role="status">等待电脑确认…</span>
            <el-button v-else-if="approval" :disabled="saving" @click="act('decline')">拒绝请求</el-button>
            <el-button v-else-if="task.state === 'running'" type="primary" :disabled="!question.trim() || saving" @click="act('steer')">发送补充</el-button>
          </div>
          <el-alert v-else-if="task.state === 'failed'" type="error" :closable="false" title="任务失败，请在电脑上查看原因。" />
          <p v-else-if="task.state !== 'waiting'">显示最近一轮的文字节选。请在电脑上开始下一轮。</p>
        </template>
        <div class="bar actions">
          <small>{{ current.paired ? '共享' : '配对码' }}至 {{ new Date(current.expires_at).toLocaleTimeString('zh-CN') }}</small>
          <el-button v-if="!incoming && keyring.has(selected) && current.paired" type="primary" link @click="displayQR">手机扫码</el-button>
          <el-button link type="danger" :disabled="saving" @click="act('disconnect')">断开</el-button>
        </div>
      </template>
    </section>
  </el-card>

  <FormDialog v-model="adding" title="连接这台电脑" size="sm" confirm-text="生成配对码" :loading="saving"
    :disabled="!label.trim()" @submit="add">
    <template #before>
      <p>请先配置本地 Codex 和 Node.js 24 或更高版本。Windows 使用官方桌面版。macOS 和 Linux 请在终端确认能运行 <code>codex --version</code>。</p>
      <el-button tag="a" href="/phase-handoff.mjs" download="phase-handoff.mjs" :icon="Download">下载连接程序</el-button>
      <p>在你信任的工作目录打开终端，输入 <code>node </code>，把下载的文件拖进终端后回车。等程序提示配对时，再生成两分钟有效的配对码。</p>
    </template>
    <el-form-item label="设备名称" required>
      <el-input v-model="label" maxlength="32" placeholder="例如，实验室电脑" />
    </el-form-item>
    <template #after>
      <p>仅接续本次命令行的第一条任务，最长 4 小时。请保留当前页面，刷新或关闭后需重新扫码。不要转发配对码或二维码。</p>
    </template>
  </FormDialog>
  <FormDialog v-model="showQR" title="在手机上接续" size="sm" readonly>
    <template #after>
      <img class="qr" :src="qr" alt="使用本人手机扫码接续当前电脑" />
      <p>请用本人手机浏览器扫码，登录同一个 Phase 账号。请勿截图或转发。</p>
    </template>
  </FormDialog>
</template>

<style scoped>
.landing { order: -1; }
.bar { display: flex; align-items: center; gap: 8px; }
.bar .el-button { margin: 0; }
h2 { margin: 0; font-size: var(--el-font-size-large); font-weight: 600; flex: 1; }
.mark { color: var(--lab-text-3); font-size: var(--el-font-size-extra-large); }
.narrow, .actions { margin-top: 16px; }
.narrow .el-select { max-width: 260px; min-width: 0; }
.actions { justify-content: space-between; flex-wrap: wrap; }
small, .actions span, p { color: var(--lab-text-3); line-height: 1.6; }
small { flex: 1; font-size: var(--el-font-size-small); }
p { margin: 12px 0; }
.thread { display: grid; gap: 12px; max-height: 42dvh; overflow: auto; margin: 20px 0; line-height: 1.7; white-space: pre-wrap; overflow-wrap: anywhere; }
.bubble { justify-self: end; max-width: 90%; background: var(--lab-selected-bg); border-radius: var(--lab-radius-lg); padding: 8px 12px; }
.answer:empty { display: none; }
.qr { display: block; max-width: 100%; margin: auto; }
@media (max-width: 520px) {
  .mark { display: none; }
}
</style>
