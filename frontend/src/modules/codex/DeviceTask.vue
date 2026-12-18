<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { FolderOpened, Promotion, Refresh, VideoPause } from '@element-plus/icons-vue'
import { ApiError } from '@/api/client'
import IconButton from '@/components/IconButton.vue'
import { useUnsavedGuard } from '@/composables/useUnsavedGuard'
import { devices, type Device } from './api'
import { command, readTask, sources, states, type Action, type Task } from './handoff'

const props = defineProps<{ device: Device }>()
const emit = defineEmits<{ refresh: [] }>()
const id = props.device.id
const task = ref<Task>()
const thread = ref<HTMLElement>()
const problem = ref('')
const draft = ref('')
const confirming = ref(false)
const pending = ref<{ id: string; text: string }>()
const busy = computed(() => confirming.value || !!pending.value)
defineExpose({ draft, busy })
useUnsavedGuard({}, () => true, () => !!draft.value.trim() || !!pending.value)

const multiple = computed(() => task.value?.source === 'multiple')
const mode = computed(() => {
  if (multiple.value) return
  const state = task.value?.state
  if (state === 'running') return 'steer'
  if (state && ['waiting', 'done', 'stopped', 'failed'].includes(state)) return 'start'
})
const scope = computed(() => [task.value?.source, mode.value, task.value?.turn || task.value?.revision].join('/'))
let draftTurn: string | undefined
watch(draft, text => {
  if (!text.trim()) draftTurn = undefined
  else draftTurn ??= scope.value
}, { flush: 'sync' })
const needsReview = computed(() => task.value?.state === 'command' || task.value?.state === 'file')
const approval = computed(() => {
  const a = task.value?.approval
  if (!multiple.value && needsReview.value && a && typeof a.id === 'string' && a.id) return a
})
const canAccept = computed(() => {
  const a = approval.value
  return a?.canAccept === true && typeof a.cwd === 'string' && !!a.cwd && typeof a.detail === 'string' && !!a.detail.trim()
})

let controller: AbortController | undefined
let link: { socket: WebSocket; key: string } | undefined
let timer: number | undefined
let wait: number | undefined

function update(view: Task) {
  const el = thread.value
  const follow = !el || el.scrollHeight - el.scrollTop - el.clientHeight < 96
  task.value = view
  if (follow) void nextTick(() => { if (thread.value) thread.value.scrollTop = thread.value.scrollHeight })
  const op = pending.value
  if (!op) return
  const receipt = op.id === view.receipt ? view : view.receipts?.find(r => r.id === op.id)
  if (!receipt) return
  clearTimeout(wait)
  pending.value = undefined
  if (receipt.ok && op.text && draft.value.trim() === op.text) draft.value = ''
  if (receipt.note) ElMessage.info(receipt.note)
}

function close() {
  clearTimeout(timer)
  controller?.abort()
  controller = undefined
  link?.socket.close()
  link = undefined
  task.value = undefined
}

function lost(invalid = false) {
  close()
  problem.value = invalid ? '无法访问这台电脑' : '连接中断，正在重连…'
  emit('refresh')
  if (!invalid) timer = window.setTimeout(connect, 4000)
}

async function connect() {
  close()
  problem.value = ''
  if (!props.device.online || document.hidden) return
  const req = controller = new AbortController()
  timer = window.setTimeout(lost, 12000)
  try {
    const { ticket, key } = await devices.connect(id, req.signal)
    if (req.signal.aborted) return
    const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
    const socket = new WebSocket(protocol + '//' + location.host + '/ws/codex/' + id + '/')
    link = { socket, key }
    socket.onopen = () => { if (!req.signal.aborted) socket.send(JSON.stringify({ ticket })) }
    socket.onclose = e => { if (!req.signal.aborted) lost(e.code === 4403) }
    // Keep async decryption in wire order so a stale approval cannot replace a later one.
    let queue = Promise.resolve()
    let ready = false
    socket.onmessage = e => {
      queue = queue.then(async () => {
        if (req.signal.aborted) return
        if (typeof e.data !== 'string' || e.data.length > 96 * 1024) throw new Error()
        const data = JSON.parse(e.data)
        if (!ready && data.ready === true) { ready = true; return }
        if (!ready || typeof data.snapshot !== 'string') throw new Error()
        const view = await readTask(key, id, data.snapshot)
        if (!req.signal.aborted) {
          clearTimeout(timer)
          update(view)
        }
      }).catch(() => { if (!req.signal.aborted) lost(true) })
    }
  } catch (err) {
    if (!req.signal.aborted) lost(err instanceof ApiError && [401, 403, 404].includes(err.status))
  }
}

function confirm(message: string, title: string, action: string) {
  return ElMessageBox.confirm(message, title, {
    type: 'warning', confirmButtonText: action, cancelButtonText: '取消',
  }).then(() => true, () => false)
}

async function act(kind: Action) {
  const current = link
  const view = task.value
  const review = approval.value
  const text = kind === 'start' || kind === 'steer' ? draft.value.trim() : ''
  if (!current || !view || busy.value || (kind === 'accept' && !canAccept.value)) return
  confirming.value = true
  try {
    if (text && draftTurn !== scope.value &&
      !await confirm('这段文字写于上一轮，仍要发送吗？', '电脑上的任务已变化', '发送')) return
    if (kind === 'stop' && !await confirm('电脑会中断正在处理的任务。', '停止任务', '停止')) return
    if (kind === 'accept' || kind === 'decline') {
      if (!review) return
      const action = kind === 'accept' ? '允许一次' : '拒绝'
      const object = view.state === 'command' ? '执行命令' : '修改文件'
      if (!await confirm('这只会处理「' + props.device.label + '」的当前请求。', action + ' · ' + object, action)) return
    }
    const op = { id: crypto.randomUUID(), revision: view.revision, kind, text,
      approval: kind === 'accept' || kind === 'decline' ? review?.id : undefined }
    const encrypted = await command(current.key, id, op)
    if (current !== link || current.socket.readyState !== WebSocket.OPEN || encrypted.length > 12 * 1024 ||
      task.value?.revision !== view.revision || task.value.source !== view.source ||
      task.value.state !== view.state || task.value.turn !== view.turn ||
      (op.approval && (review?.id !== approval.value?.id || review?.detail !== approval.value?.detail ||
        review?.cwd !== approval.value?.cwd || review?.reason !== approval.value?.reason || (kind === 'accept' && !canAccept.value)))) {
      ElMessage.warning('任务状态已变化，请重新核对')
      return
    }
    current.socket.send(JSON.stringify({ command: encrypted }))
    pending.value = op
    wait = window.setTimeout(() => {
      pending.value = undefined
      ElMessage.warning('电脑尚未确认，请核对任务后再操作')
      void connect()
    }, 21000)
  } catch {
    ElMessage.warning('无法发送，请核对电脑连接')
  } finally {
    confirming.value = false
  }
}

watch(() => props.device.online, connect)
onMounted(() => {
  document.addEventListener('visibilitychange', connect)
  void connect()
})
onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', connect)
  clearTimeout(wait)
  close()
})
</script>

<template>
  <section v-if="task" class="remote" aria-label="当前任务">
    <div class="bar">
      <el-icon><FolderOpened /></el-icon>
      <details class="grow" :key="task.cwd">
        <summary :title="task.cwd">{{ task.cwd.split(/[\\/]/).pop() || task.cwd }}</summary>
        <code>{{ task.cwd }}</code>
      </details>
      <el-tag v-if="!multiple" class="status-tag" role="status"
        :type="needsReview || task.state === 'attention' ? 'warning' : task.state === 'failed' ? 'danger' : 'info'">
        {{ states[task.state] }}
      </el-tag>
      <IconButton v-if="mode !== 'start' && !multiple" :icon="VideoPause" :disabled="busy" label="停止任务" @click="act('stop')" />
    </div>
    <strong role="status">{{ sources[task.source] }}</strong>

    <div v-if="task.question || task.answer" ref="thread" class="thread" tabindex="0">
      <div v-if="task.question" class="bubble">{{ task.question }}</div>
      <div v-if="task.answer">{{ task.answer }}</div>
    </div>
    <section v-if="approval" class="review" :key="approval.id" aria-label="审批详情">
      <div class="bar">
        <strong class="grow">{{ task.state === 'command' ? '执行命令' : '修改文件' }}</strong>
        <span v-if="task.approvals > 1">待审批 {{ task.approvals }} 项</span>
      </div>
      <code>{{ approval.cwd }}</code>
      <div v-if="canAccept && approval.reason">{{ approval.reason }}</div>
      <pre v-if="approval.detail" dir="ltr">{{ approval.detail }}</pre>
      <div v-if="!canAccept" role="status">请回到电脑核对完整请求。</div>
      <div class="bar actions">
        <el-button :disabled="busy" @click="act('decline')">拒绝</el-button>
        <el-button v-if="canAccept" type="primary" :disabled="busy" @click="act('accept')">允许一次</el-button>
      </div>
    </section>
    <el-alert v-else-if="!multiple && (needsReview || task.state === 'attention')" type="warning" :closable="false" title="请在电脑上确认请求" />
    <div v-if="mode || draft" class="bar">
      <el-input v-model="draft" type="textarea" :readonly="busy || !mode" :autosize="{ minRows: 2, maxRows: 6 }"
        :aria-label="!mode ? '保留的草稿' : mode === 'start' ? '新问题' : '补充要求'" maxlength="800"
        :placeholder="mode === 'steer' ? '给当前任务补充要求…' : task.source === 'waiting' ? '在这台电脑上发起任务…' : '继续这条任务…'" />
      <IconButton v-if="mode" :icon="Promotion" :label="mode === 'start' ? '发送问题' : '发送补充'"
        :disabled="busy || !draft.trim()" @click="act(mode)" />
    </div>
  </section>
  <template v-else>
    <div v-if="device.online" class="bar" role="status">
      <span class="grow">{{ problem || '正在连接…' }}</span>
      <IconButton v-if="problem" :icon="Refresh" label="重新连接" @click="connect" />
    </div>
    <el-input v-if="draft" type="textarea" aria-label="保留的草稿" readonly :model-value="draft"
      :autosize="{ minRows: 2, maxRows: 6 }" />
  </template>
  <span v-if="pending" role="status">等待电脑确认…</span>
</template>

<style scoped>
.remote, .review, .thread { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; overflow-wrap: anywhere; line-height: 1.6; }
.remote { margin: 12px 0; }
.bar { display: flex; align-items: center; gap: 8px; }
.grow { flex: 1; min-width: 0; }
code, pre { font-family: var(--lab-mono); font-size: var(--el-font-size-small); }
.review { background: var(--lab-bg-subtle); padding: 16px; border-radius: var(--lab-radius-lg); }
summary { cursor: pointer; }
.actions { justify-content: flex-end; }
.actions .el-button { margin: 0; }
.thread { max-height: 38dvh; overflow-y: auto; white-space: pre-wrap; }
.bubble { justify-self: end; max-width: 90%; background: var(--lab-selected-bg); border-radius: var(--lab-radius-lg); padding: 8px 12px; }
pre { white-space: pre-wrap; margin: 0; padding: 12px; border-radius: var(--lab-radius); background: var(--lab-bg-card); }
</style>
