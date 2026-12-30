<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, shallowReactive, shallowRef, watch } from 'vue'
import { ElMessage, ElMessageBox, type DropdownInstance, type InputInstance } from 'element-plus'
import IconButton from '@/components/IconButton.vue'
import ModelPicker from '@/components/ModelPicker.vue'
import { useUnsavedGuard } from '@/composables/useUnsavedGuard'
import { phone } from '@/layouts/phone'
import type { Device } from './api'
import { connectComputer, type Computer } from './computer'
import { assemble, states, type Access, type Action, type Manage, type Operation, type Packet, type RemoteModel, type Task, type Thread, type ThreadFile, type Turn } from './handoff'
import { loadDrafts, saveDrafts, type Draft } from './drafts'
import { duration } from './duration'
import AccessPicker from './AccessPicker.vue'
import FastBolt from './FastBolt.vue'
import PaneEdge from './PaneEdge.vue'
import { Back, ChevronDown, Close, Compose, Computer as Monitor, Down, Files, More, Refresh, Sidebar, Stop, Up } from './icons'
import ProjectPicker from './ProjectPicker.vue'
import QuestionCard from './QuestionCard.vue'
import ThreadTurns from './ThreadTurns.vue'
import ThreadFiles from './ThreadFiles.vue'
import ThreadHeading from './ThreadHeading.vue'
import ThreadList from './ThreadList.vue'

const props = defineProps<{ devices: Device[]; owner: number; prefer?: string; restore?: number }>()
const emit = defineEmits<{ refresh: []; close: [] }>()
const links = shallowReactive(new Map<string, Computer>())
const online = computed(() => props.devices.filter(d => d.online))
const filter = ref(props.prefer ?? '')
// Conversations already read in this visit, shown at once while the computer sends the current page.
const seen = new Map<string, { turns: Turn[]; top?: number; scope: string }>()
// Hidden (the view stays loaded between visits): keep the list, release the open conversation.
const paused = ref(false)
const query = ref('')
const listOpen = ref(phone.value)
const collapsed = ref(false)
// Widths the reader has chosen for the panes beside the conversation, kept in this browser.
const chosen = (name: string) => Number(localStorage.getItem('lab.codex.' + name)) || undefined
const widths = reactive({ list: chosen('list'), file: chosen('file') })
watch(widths, () => { for (const [name, px] of Object.entries(widths)) localStorage.setItem('lab.codex.' + name, String(px ?? '')) })
const root = ref<HTMLElement>()
const list = ref<InstanceType<typeof ThreadList>>()
const more = ref<DropdownInstance>()
const active = ref<{ pc: string; thread: string; title: string; project?: string; selection: string }>()
const fresh = computed(() => active.value?.thread === '')
const creating = ref(false)
const device = computed(() => props.devices.find(d => d.id === active.value?.pc))
const computer = computed(() => active.value && links.get(active.value.pc))
// The live row first: the computer can rename the chat, and a search leaves only its hits in rows.
const listed = computed(() => active.value?.thread ? [...computer.value?.state.rows ?? [], ...computer.value?.state.recent ?? []]
  .find(row => row.id === active.value!.thread) : undefined)
const title = computed(() => listed.value?.title || active.value?.title || '远程对话')
const task = shallowRef<Task>()
const access = ref<Access>()
const models = shallowRef<RemoteModel[]>([])
// Edits apply to the next full turn. Streaming snapshots and a steer leave them alone.
const choice = ref<Partial<Task['settings']>>()
const model = computed(() => choice.value?.model ?? task.value?.settings?.model ?? '')
const current = computed(() => models.value.find(m => m.id === model.value))
const fullModel = computed(() => current.value?.name.replace(/-astra$/i, ' Astra'))
const shortModel = computed(() => fullModel.value?.replace(/^GPT[- ](?=\d)/i, ''))
const strength: Record<string, string> = { none: '无', minimal: '最低', low: '低', medium: '中', high: '高', xhigh: '极高', max: 'Max', ultra: 'Ultra' }
const effort = computed({
  get: () => choice.value?.effort ?? task.value?.settings?.effort ?? '',
  set(value: string) { choice.value = { ...choice.value, effort: value } },
})
const fast = computed(() => current.value?.fast &&
  (choice.value?.serviceTier === undefined ? task.value?.settings?.serviceTier : choice.value.serviceTier) === 'priority')

const unknownTier = computed(() => choice.value?.serviceTier === undefined && task.value?.settings?.serviceTier === undefined)
const fastStatus = computed(() => unknownTier.value ? 'Fast 待确认' : fast.value ? 'Fast 已开启' : 'Fast 已关闭')
const fastLabel = computed(() => {
  if (fast.value) return '关闭 Fast · 下一轮生效'
  return unknownTier.value ? '接续时确认 Fast · 点击开启' : '开启 Fast · 下一轮生效，用量增加'
})

function selectModel(id: string) {
  const item = models.value.find(m => m.id === id)
  if (!item) return
  choice.value = { model: id, effort: item.defaultEffort ?? '',
    serviceTier: item.fast ? choice.value?.serviceTier : null }
}
function toggleFast() {
  choice.value = { ...choice.value, serviceTier: fast.value ? null : 'priority' }
}
const turns = shallowRef<Turn[]>([])
const inspector = ref<InstanceType<typeof ThreadFiles>>()
// On the document: after a click on an empty part the focus is on the dialog around this view, and on the body once
// the list has folded with its button. A dialog on top of the view keeps its keys.
function focusSearch(event: KeyboardEvent) {
  if (!['k', 'K'].includes(event.key) || !(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey ||
    paused.value || inspector.value?.shown) return
  const from = event.target as Node
  if (!from.contains(root.value!) && !root.value!.contains(from)) return
  event.preventDefault()
  collapsed.value = false
  listOpen.value = true
  void nextTick(() => list.value?.focusSearch())
}
function dismissMenu(event: KeyboardEvent) {
  // Escape can arrive before the dropdown has taken focus, while the full-screen dialog still owns it.
  if ((event.currentTarget as HTMLElement).getAttribute('aria-expanded') !== 'true') return
  event.stopPropagation()
  more.value?.handleClose()
}
const files = computed(() => [...new Map(turns.value.flatMap(t => t.files || []).map(f => [f.id, f])).values()])
function preview(file: ThreadFile) {
  if (!inspector.value) return ElMessage.info('正在连接电脑，请稍后再打开文件')
  inspector.value.open(file)
}
const older = ref(false)
const loadingOlder = ref('')
const chat = ref<HTMLElement>()
const above = ref(false)
let readingTop = 0
let placed = false // the reader's place in the conversation on screen is known
function measure() {
  const el = chat.value
  if (!el?.clientHeight || !turns.value.length) return
  // A phone hides the chat before a new selection. Hidden elements report scrollTop zero.
  placed = true
  readingTop = el.scrollTop
  above.value = el.scrollHeight - readingTop - el.clientHeight > 64
}
// Opening something at the end pushes the end away without a scroll: the reader is no longer there.
function settle() { window.setTimeout(measure) }
function jump(index?: number) {
  const el = chat.value
  if (!el) return
  const anchor = index !== undefined ? el.querySelectorAll<HTMLElement>('.question')[index]
    : el.querySelector<HTMLElement>('.review, .question-card')
  if (anchor) el.scrollTop += anchor.getBoundingClientRect().top - el.getBoundingClientRect().top - 12
  else el.scrollTop = el.scrollHeight
  measure()
}
// Width changes can move a paragraph by several screens. Keep the visible block in place.
// A dropped connection only takes the closed panel away: no width change, nothing to restore.
watch([collapsed, () => !!inspector.value?.shown, () => widths.list, () => widths.file], () => {
  const el = chat.value
  if (!el?.clientHeight || phone.value) return
  const top = el.getBoundingClientRect().top
  const block = [...el.querySelectorAll<HTMLElement>('.question, .answer > *, .cards, .review')]
    .find(child => child.getBoundingClientRect().bottom > top)
  const before = block?.getBoundingClientRect().top
  const follow = !above.value && el.scrollTop > 0
  void nextTick(() => {
    if (el !== chat.value) return
    if (follow) el.scrollTop = el.scrollHeight
    else if (block?.isConnected && before !== undefined) el.scrollTop += block.getBoundingClientRect().top - before
    measure()
  })
})
// What the running turn is doing. Text that stopped growing means Codex is thinking again.
const writing = ref(false)
watch(() => {
  const last = task.value?.state === 'running' ? task.value.latest?.items.at(-1) : undefined
  return last?.role === 'assistant' ? last.text : ''
}, (text, _, cleanup) => {
  writing.value = !!text
  const timer = window.setTimeout(() => { writing.value = false }, 2500)
  cleanup(() => clearTimeout(timer))
})
const doing = computed(() => {
  if (task.value?.retrying) return task.value.retrying === 'network' ? '正在等待网络恢复' : '正在重新连接模型服务'
  if (writing.value) return '正在回答'
  const step = task.value?.latest?.items.filter(item => item.status === 'inProgress').at(-1)
  return step ? '正在执行 · ' + (step.text === '执行命令' ? '终端命令' : step.text) : '正在思考'
})
const problem = ref('')
type Pending = { id: string; text: string; key: string; kind: Action; turn?: string; count: number }
const pending = ref<Pending>()
// A successful steer can be acknowledged before the computer sends its text.
const outgoing = ref<Pending[]>([])
const confirming = ref(false)
const removing = computed(() => {
  const op = computer.value?.state.managing
  return !!op && op.thread === active.value?.thread && (op.kind === 'delete' || op.kind === 'archive')
})
const busy = computed(() => !!pending.value || confirming.value || removing.value)
const saved = loadDrafts(props.owner, props.devices.map(d => d.id))
const drafts = reactive(saved.drafts)
// restore: how deep the reader was before the reload. A phone at its list stays there.
if (props.restore && saved.open?.thread && (!phone.value || props.restore > 1) &&
  props.devices.some(d => d.online && d.id === saved.open!.pc)) {
  active.value = { ...saved.open, title: '', selection: '' }
  if (props.prefer) filter.value = saved.open.pc
  listOpen.value = false
}
watch([drafts, () => active.value?.pc, () => active.value?.thread], ([, pc, thread]) =>
  saveDrafts(props.owner, drafts, pc && thread ? { pc, thread } : undefined))
const draftKey = computed(() => active.value ? active.value.pc + '/' + active.value.thread : '')
const prefix = (q: string) => q ? '> ' + q + '\n\n' : ''
const message = (d?: Draft) => d ? (prefix(d.quote) + d.text).trim() : ''
const held = computed(() => [...drafts].map(([key, d]) =>
  (d.label || props.devices.find(pc => key.startsWith(pc.id + '/'))?.label) + '\n' + message(d)).join('\n\n'))
const listBusy = computed(() => busy.value || [...links.values()].some(link => link.state.managing))
// Another page of the site keeps the drafts, closing the browser tab or logging out does not.
// An answer to a question of Codex is kept nowhere else.
const fragile = () => listBusy.value || [...drafts.values()].some(d => d.quote) ||
  [...answering.values()].some(given => Object.values(given).some(a => a.typed.trim()))
useUnsavedGuard({}, () => true, fragile)
useUnsavedGuard({}, () => true, () => !!held.value && !fragile(), '/codex')
// A disabled PDF paging button can drop focus to the body, so Escape reaches the outer dialog.
function dismiss() {
  if (inspector.value?.shown) inspector.value.close()
  else emit('close')
}
const offline = computed(() => !!active.value && !paused.value && !device.value?.online)
// How deep the reader is, for the phone's back gesture: the list, a conversation, a file.
const level = computed(() => !phone.value ? 1 : inspector.value?.shown ? 3 : listOpen.value || !active.value ? 1 : 2)
function show(to: number) {
  if (to < 3) inspector.value?.close()
  listOpen.value = to < 2
}
defineExpose({ draft: held, busy: listBusy, offline, level, show, pause, resume, dismiss })
const mode = computed(() => {
  const state = task.value?.state
  if (state === 'running') return 'steer'
  if (state && ['waiting', 'done', 'stopped', 'failed', 'saved'].includes(state)) return 'start'
})
// Send only the final position of a drag. A new chat has no thread to update until its first send.
watch([choice, busy, mode], ([value, saving, action], _, cleanup) => {
  if (!value || saving || !action || !task.value?.thread) return
  const timer = window.setTimeout(() => void act('settings'), 240)
  cleanup(() => clearTimeout(timer))
})
// What a text was written for. A reconnect hands out new handles for the same turn, so only its own id counts.
const scope = computed(() => task.value ? [task.value.thread || task.value.project, mode.value, task.value.latest?.id].join('/')
  : fresh.value ? [active.value?.project, 'start', ''].join('/') : '')
const UNSURE = 'unsure' // sent once, without an answer
// While the page reconnects, new text belongs to what is on screen.
let lastScope = ''
const waiting = computed(() => !task.value && !problem.value && (!!turns.value.length || fresh.value))
const input = ref<InputInstance>()
const selected = ref('')
const quoted = computed(() => drafts.get(draftKey.value)?.quote || '')
// An older helper refuses more than 800. Unknown while connecting: what this computer said last.
const limit = ref(800)
watch(task, view => { if (view) limit.value = view.maxText ?? 800 })
const size = computed(() => message(drafts.get(draftKey.value)).length)
const tooLong = computed(() => size.value > limit.value)
function updateDraft(text: string, quote = quoted.value) {
  const key = draftKey.value
  if (unsure?.key === key) unsure = undefined
  if (!text && !quote) drafts.delete(key)
  else if (key) drafts.set(key, { text, quote, scope: drafts.get(key)?.scope || scope.value || lastScope,
    label: device.value?.label + ' · ' + active.value!.title, access: fresh.value ? access.value : undefined })
}
const draft = computed(() => drafts.get(draftKey.value)?.text || '')
function selectText() {
  selected.value = ''
  const selection = window.getSelection()
  if (!selection?.rangeCount || selection.isCollapsed || !mode.value) return
  const node = selection.getRangeAt(0).commonAncestorContainer
  const answer = (node instanceof Element ? node : node.parentElement)?.closest('.answer')
  if (answer && chat.value?.contains(answer)) selected.value = selection.toString().trim()
}
function quote(text: string) {
  if (!mode.value || busy.value) return
  const room = Math.min(320, limit.value - draft.value.length - 4)
  if (room < 2) return ElMessage.warning('草稿已接近字数上限，请先精简内容')
  const excerpt = text.trim().replace(/\s+/g, ' ')
  const short = excerpt.slice(0, room - 1).replace(/[\uD800-\uDBFF]$/, '')
  updateDraft(draft.value, excerpt.length > room ? short + '…' : excerpt)
  window.getSelection()?.removeAllRanges()
  selected.value = ''
  void nextTick(() => input.value?.focus())
}
const needsReview = computed(() => task.value?.state === 'command' || task.value?.state === 'file')
const approval = computed(() => {
  const a = task.value?.approval
  if (needsReview.value && a && typeof a.id === 'string' && a.id) return a
})
const canAccept = computed(() => {
  const a = approval.value
  return a?.canAccept === true && typeof a.cwd === 'string' && !!a.cwd && typeof a.detail === 'string' && !!a.detail.trim()
})
// A card that has just appeared, or replaced another under the finger, must not take a tap meant for something else.
const armed = ref(false)
watch(() => approval.value?.id ?? task.value?.question?.id, (id, _, cleanup) => {
  armed.value = false
  const timer = id ? window.setTimeout(() => { armed.value = true }, 600) : undefined
  cleanup(() => clearTimeout(timer))
}, { immediate: true })

// By the computer's clock, which can differ from the phone's.
const elapsed = ref(0)
let began = 0
const clock = () => { elapsed.value = began ? performance.now() - began : 0 }
watch(() => task.value?.state === 'running', (running, _, cleanup) => {
  const timer = running ? window.setInterval(clock, 1000) : undefined
  clock()
  cleanup(() => clearInterval(timer))
}, { immediate: true })
// The last turn is not over, also while the page reconnects and cannot tell.
const working = ref(false)
// What is being answered survives a dropped connection and a look at another conversation. The request comes back
// with another id then, so its words are the key.
const answering = reactive(new Map<string, Record<string, { picked: string; typed: string }>>())
const answerKey = computed(() => task.value?.question && draftKey.value + '/' + JSON.stringify(task.value.question.items.map(q => [q.id, q.text])))
function answersFor(key: string, items: { id: string }[]) {
  if (!answering.has(key)) answering.set(key, Object.fromEntries(items.map(q => [q.id, { picked: '', typed: '' }])))
  return answering.get(key)!
}
let wait: number | undefined, opening: number | undefined, searching: number | undefined
let stopped = false

// A receipt can get lost although the question arrived. Recognize it in the conversation, from the turn that was the
// last one when it was sent. Not recognized, the text stays and asks before it goes out again.
let unsure: Pending | undefined
const said = (turn: Turn | undefined, text: string) => turn?.items.filter(i => i.role === 'user' && i.text === text).length ?? 0
function unconfirmed() {
  const op = pending.value
  if (!op) return
  const saved = drafts.get(op.key)
  if (op.text && active.value?.thread) unsure = op
  if (op.text && saved) saved.scope = UNSURE
  pending.value = undefined
  ElMessage.warning('电脑尚未确认，请核对任务后再操作')
}
function arrived({ text, turn, count }: Pending) {
  const at = turn === undefined ? 0 : turns.value.findIndex(t => t.id === turn)
  return turns.value.slice(at).some(t => said(t, text) > (t.id === turn ? count : 0))
}
function failed(id: string, note: string) {
  outgoing.value = outgoing.value.filter(m => m.id !== id)
  ElMessage.warning(note)
}

function remember() {
  const target = active.value
  if (!target?.thread || !turns.value.length) return
  const key = target.pc + '/' + target.thread
  seen.delete(key)
  seen.set(key, { turns: turns.value, top: above.value ? readingTop : undefined, scope: scope.value || lastScope })
  if (seen.size > 20) seen.delete(seen.keys().next().value!)
}

function closeSelection(message = '') {
  creating.value = false
  clearTimeout(opening)
  clearTimeout(wait)
  remember()
  above.value = placed = working.value = false
  lastScope = ''
  selected.value = ''
  unconfirmed()
  outgoing.value = []
  task.value = undefined
  models.value = []
  // A new chat exists only here. Losing its 只读 on a reconnect would send the question with write access.
  if (!fresh.value) access.value = choice.value = undefined
  turns.value = []
  older.value = false
  loadingOlder.value = ''
  problem.value = message
  if (active.value) active.value.selection = ''
}

function receive(pc: string, packet: Packet) {
  const target = active.value
  if (!target || target.pc !== pc || packet.kind === 'catalog') return
  if (packet.kind === 'file') return inspector.value?.receive(packet)
  if (packet.kind === 'error') {
    inspector.value?.receive(packet)
    if (packet.request === target.selection) closeSelection(packet.note)
    else if (packet.request === loadingOlder.value) {
      loadingOlder.value = ''
      ElMessage.warning(packet.note)
    } else if (packet.request === pending.value?.id) {
      clearTimeout(wait)
      if (pending.value?.kind === 'settings') choice.value = undefined
      pending.value = undefined
      failed(packet.request, packet.note)
    }
    return
  }
  if (!packet.selection || packet.selection !== target.selection) return
  if (packet.kind === 'unavailable') {
    if (!removing.value) return closeSelection(packet.note)
    closeSelection()
    seen.delete(pc + '/' + target.thread)
    active.value = undefined
    return
  }
  if (packet.kind === 'view' && packet.patch) {
    const latest = assemble(task.value?.latest, packet.patch)
    if (!latest) return openCurrent() // Something in between is missing: ask for the whole of it.
    packet = { ...packet, task: { ...packet.task, latest } }
  }
  const el = chat.value
  const offset = el ? el.scrollHeight - el.scrollTop : 0
  if (packet.kind === 'earlier') {
    loadingOlder.value = ''
    older.value = packet.more
    // A page kept from before a reconnect comes back with working files: replace it where it stands.
    const fresh = new Map(packet.history.map(t => [t.id, t]))
    const kept = turns.value.map(t => {
      const turn = fresh.get(t.id) ?? t
      fresh.delete(t.id)
      return turn
    })
    turns.value = [...fresh.values(), ...kept]
    if (!fresh.size && packet.more) loadOlder()
    void nextTick(() => {
      if (el && el === chat.value) el.scrollTop = el.scrollHeight - offset
      measure()
    })
    return
  }

  const view = packet.task
  if (view.thread) access.value = undefined
  else if (access.value && !view.access?.options.includes(access.value)) {
    access.value = undefined
    ElMessage.warning('电脑上可用的权限已变化，请重新选择')
  }
  if (!target.thread && target.project && view.project !== target.project) return closeSelection('电脑未确认项目，请重新选择')
  if (target.thread && target.thread !== view.thread) return closeSelection('对话已变化，请重新打开')
  if (!target.thread && view.thread) {
    const key = draftKey.value, saved = drafts.get(key)
    target.thread = view.thread
    target.title = pending.value?.text.slice(0, 60) || '新对话'
    // Codex can create the thread but fail to start its first turn.
    if (saved) {
      drafts.delete(key)
      drafts.set(draftKey.value, saved)
      if (pending.value?.key === key) pending.value.key = draftKey.value
    }
    computer.value?.list()
  }
  clearTimeout(opening)
  const savedTop = !placed ? seen.get(draftKey.value)?.top : undefined
  let follow = !placed || !el || !above.value
  began = packet.now && view.latest?.at ? performance.now() - (packet.now - view.latest.at) : 0
  clock()
  if (packet.models) models.value = packet.models
  if (!view.thread && choice.value?.model && !models.value.some(m => m.id === choice.value?.model)) {
    choice.value = undefined
    ElMessage.warning('电脑上已没有所选的模型，请重新选择')
  }
  const before = task.value?.settings
  if (choice.value && before && !busy.value && (before.model !== view.settings?.model ||
      before.effort !== view.settings.effort || before.serviceTier !== view.settings.serviceTier)) choice.value = undefined
  // Cached pages stay so the reading place holds, without the file handles of the previous selection.
  let history = task.value ? turns.value : turns.value.map(({ files, ...turn }) => !files ? turn : { ...turn,
    items: turn.items.map(({ ref, ...item }) => ref ? { ...item, note: '点「查看更早的消息」后可打开' } : item) })
  task.value = view
  working.value = ['running', 'command', 'file', 'attention', 'readonly'].includes(view.state)
  if (!view.question) for (const key of [...answering.keys()]) if (key.startsWith(draftKey.value + '/')) answering.delete(key)
  problem.value = ''
  older.value = packet.more
  if (packet.history) {
    const first = packet.history[0]?.id
    const at = history.findIndex(t => t.id === first)
    history = at < 0 ? packet.history : [...history.slice(0, at), ...packet.history]
  }
  const latest = view.latest
  if (!latest && !view.turn) turns.value = []
  else if (latest) {
    const at = history.findIndex(turn => turn.id === latest.id)
    turns.value = [...(at < 0 ? history : history.slice(0, at)), latest]
  }
  const typed = drafts.get(draftKey.value)
  if (typed && !typed.scope) typed.scope = scope.value
  if (outgoing.value.length) outgoing.value = outgoing.value.filter(m => !arrived(m))
  if (unsure?.key === draftKey.value && message(typed) === unsure.text && arrived(unsure)) {
    drafts.delete(draftKey.value)
    unsure = undefined
    ElMessage.success('刚才的内容已经送达')
  }
  const op = pending.value
  void nextTick(() => {
    if (active.value !== target || !chat.value) return
    if (follow) chat.value.scrollTop = savedTop ?? chat.value.scrollHeight
    measure()
  })
  if (!op) return
  const receipt = op.id === view.receipt ? view : view.receipts?.find(r => r.id === op.id)
  if (!receipt) return
  clearTimeout(wait)
  pending.value = undefined
  if (op.kind === 'start' || op.kind === 'settings') choice.value = undefined
  if (receipt.ok && op.text && message(drafts.get(op.key)) === op.text) drafts.delete(op.key)
  // What you just sent comes into view, wherever you were reading.
  if (receipt.ok && op.text) follow = true
  if (!receipt.ok) failed(op.id, receipt.note || '操作未确认，请核对电脑')
}

function openCurrent() {
  const current = active.value, link = computer.value
  if (!current || paused.value || busy.value || !link?.state.ready) return
  clearTimeout(opening)
  const id = current.selection = crypto.randomUUID()
  problem.value = ''
  const fail = () => { if (active.value?.selection === id) closeSelection('无法打开这条对话，请重试') }
  opening = window.setTimeout(fail, 24000)
  void link.send({ id, kind: current.thread ? 'open' : 'new', thread: current.thread,
    project: current.thread ? undefined : current.project, patches: true }).catch(fail)
}

// A computer still connecting is fine: the conversation opens once it is ready (see the watch below).
function choose(pc: string, row?: Thread, project?: string) {
  if (busy.value || !links.get(pc)) return
  if (active.value?.selection && active.value.pc !== pc) {
    void computer.value?.send({ kind: 'leave', id: crypto.randomUUID(), selection: active.value.selection }).catch(() => {})
  }
  closeSelection()
  access.value = choice.value = undefined
  active.value = { pc, thread: row?.id || '', title: row?.title || '新对话', project, selection: '' }
  // A text written for 只读 must not go out with write access because the project changed or the page was reloaded.
  const kept = drafts.get(draftKey.value)?.access
  if (!row && kept !== 'full') access.value = kept
  showSeen()
  listOpen.value = false
  openCurrent()
}

// What was read before, at the place it was left, until the computer answers.
function showSeen() {
  const known = seen.get(draftKey.value)
  turns.value = known?.turns ?? []
  lastScope = known?.scope ?? ''
  if (known) void nextTick(() => {
    if (!chat.value?.clientHeight || placed || turns.value !== known.turns) return
    chat.value.scrollTop = known.top ?? chat.value.scrollHeight
    measure()
  })
}

function pause() {
  if (listBusy.value || paused.value) return
  paused.value = true
  const target = active.value
  if (target?.selection) void computer.value?.send({ kind: 'leave', id: crypto.randomUUID(), selection: target.selection }).catch(() => {})
  closeSelection()
}

function resume() {
  if (!paused.value) return
  paused.value = false
  if (active.value?.thread) showSeen()
  for (const link of links.values()) link.list(query.value.trim())
  openCurrent()
}

const rows = computed(() => {
  const result = []
  const term = query.value.trim().toLowerCase()
  for (const pc of online.value) {
    if (filter.value && pc.id !== filter.value) continue
    const state = links.get(pc.id)?.state
    if (!state) continue
    // App Server searches messages. Device names and folder labels are local to this view.
    const found = new Map<string, Thread>()
    if (term) {
      for (const row of state.recent) {
        if ([pc.label, row.project, row.group ?? '', row.title].some(name => name.toLowerCase().includes(term))) found.set(row.id, row)
      }
    }
    if (state.query === query.value.trim()) for (const row of state.rows) found.set(row.id, row)
    for (const row of found.values()) result.push({ pc, row })
  }
  return result.sort((a, b) => b.row.updated - a.row.updated)
})

function newThread(pc?: string, project?: string, create = false) {
  const id = pc || filter.value || (active.value && computer.value?.state.ready && active.value.pc)
    || rows.value[0]?.pc.id || online.value.find(d => links.get(d.id)?.state.ready)?.id
  if (!id || busy.value) return
  if (filter.value && pc) filter.value = pc
  choose(id, undefined, project)
  creating.value = create
}

function loadOlder() {
  if (!older.value || loadingOlder.value || !active.value?.selection || !computer.value) return
  const id = loadingOlder.value = crypto.randomUUID()
  void computer.value.send({ id, kind: 'earlier', selection: active.value.selection }).catch(() => {
    if (id === loadingOlder.value) {
      loadingOlder.value = ''
      ElMessage.warning('无法读取更早的消息')
    }
  })
}

// A dropped connection keeps what was read on screen until the computer sends it again (the selection is released).
// forget: another account on the computer, or an invalid or offline device, so nothing read before may show.
function disconnect(id: string, message: string, forget: boolean) {
  if (active.value?.pc === id) {
    const shown = turns.value, known = scope.value || lastScope, reading = placed, busyTurn = working.value
    closeSelection(forget ? message : '')
    if (forget) active.value.title = ''
    else {
      turns.value = shown
      lastScope = known
      placed = reading
      working.value = busyTurn
      measure()
    }
  }
  if (forget) for (const key of seen.keys()) if (key.startsWith(id + '/')) seen.delete(key)
}

// A look at another window (Chrome hides a covered one too) keeps the connection; after five minutes away it is let go.
let away: number | undefined
function reconcile() {
  for (const [id, link] of links) {
    if (online.value.some(d => d.id === id)) continue
    link.stop()
    links.delete(id)
    disconnect(id, '', true)
  }
  if (stopped) return
  if (document.hidden) {
    away ??= window.setTimeout(() => {
      for (const [id, link] of links) {
        link.suspend()
        disconnect(id, '', false)
      }
    }, 5 * 60_000)
    return
  }
  clearTimeout(away)
  away = undefined
  if (active.value && !device.value?.online) problem.value = '电脑已离线'
  if (!online.value.some(d => d.id === filter.value)) filter.value = ''
  for (const { id } of online.value) {
    const known = links.get(id)
    if (known) {
      known.wake()
      known.check()
      continue
    }
    const link = connectComputer(id, packet => receive(id, packet), (message, forget) => {
      disconnect(id, message, forget)
      emit('refresh')
    })
    links.set(id, link)
    link.list(query.value.trim())
  }
}

watch(online, reconcile, { immediate: true })
watch(() => !busy.value && computer.value?.state.ready, ready => {
  if (ready && active.value && !active.value.selection) openCurrent()
})
watch(() => [...links.values()].some(link => link.state.loading) ? undefined : rows.value[0], first => {
  if (!active.value && first && !phone.value && !query.value.trim()) choose(first.pc.id, first.row)
}, { flush: 'post' })
watch(query, value => {
  clearTimeout(searching)
  searching = window.setTimeout(() => {
    for (const link of links.values()) link.list(value.trim())
  }, 300)
})

function changeDevice(id: string) {
  if (busy.value) return
  filter.value = id
  if (active.value && id && active.value.pc !== id) {
    const next = rows.value[0]
    if (next && !phone.value) choose(next.pc.id, next.row)
    else {
      void computer.value?.send({ kind: 'leave', id: crypto.randomUUID(), selection: active.value.selection }).catch(() => {})
      closeSelection()
      active.value = undefined
    }
  }
}

watch(() => props.prefer, id => { if (id !== undefined && id !== filter.value) changeDevice(id) })
// Where the open conversation runs: its folder, and the computer only when several are online.
const where = computed(() => {
  const folder = listed.value?.group || (task.value ? task.value.cwd.split(/[\\/]/).pop() || task.value.cwd : '')
  return [online.value.length > 1 ? device.value?.label : '', folder].filter(Boolean).join(' · ')
})

function reload() {
  const link = computer.value
  if (!link) return emit('refresh')
  if (busy.value) return
  if (!link.state.ready) return void link.connect()
  closeSelection()
  link.list(query.value.trim())
  openCurrent()
}

function confirm(message: string, title: string, action: string, danger = false) {
  return ElMessageBox.confirm(message, title, {
    type: 'warning', confirmButtonText: action, cancelButtonText: '取消',
    confirmButtonType: danger ? 'danger' : 'primary', autofocus: !danger,
  }).then(() => true, () => false)
}

async function manage(pc: string, row: Thread, kind: Manage) {
  const link = links.get(pc)
  if (!link?.state.ready || listBusy.value) return
  const viewer = link.viewer
  if (kind === 'delete' && !await confirm('删除后无法恢复，电脑上的 ChatGPT 里也会一起删除。', '删除「' + row.title + '」', '删除')) return
  if (link.viewer !== viewer || links.get(pc) !== link) return
  try {
    await link.manage(kind, row.id)
  } catch {
    ElMessage.warning('电脑连接已变化，请重试')
  }
}

async function setAccess(value: Access) {
  const view = task.value, target = active.value, selection = target?.selection
  if (busy.value || !view?.access?.options.includes(value) || mode.value !== 'start' || !selection) return
  if (value === 'full') {
    confirming.value = true
    const ok = await confirm('这条对话可以在「' + device.value?.label +
      '」上执行命令、读写工作区以外的文件和访问网络，无需逐次批准。', '允许完全访问？', '允许完全访问', true)
    confirming.value = false
    if (!ok || stopped || active.value?.selection !== selection || task.value?.revision !== view.revision) return
  }
  if (view.thread) return act('access', { access: value })
  access.value = value
  const typed = drafts.get(draftKey.value)
  if (typed) typed.access = value
}

async function act(kind: Action, more: Pick<Operation, 'access' | 'answers'> = {}) {
  const link = computer.value, target = active.value, view = task.value, review = approval.value, ask = task.value?.question
  const text = (kind === 'start' || kind === 'steer') && draft.value.trim() ? message(drafts.get(draftKey.value)) : ''
  if (!link?.state.ready || !view || !target?.selection || busy.value ||
    (kind === 'accept' && !canAccept.value) || (['start', 'steer'].includes(kind) && (!text || tooLong.value || kind !== mode.value))) return
  const selection = target.selection, key = draftKey.value
  confirming.value = true
  try {
    if (text && drafts.get(key)?.scope === UNSURE) {
      if (!await confirm('这段文字可能已经送到电脑，请先核对对话和列表。', '上次发送没有得到确认', '再发一次')) return
    } else if (text && drafts.get(key)?.scope !== scope.value &&
      !await confirm('这段文字写于上一轮，仍要发送吗？', '电脑上的任务已变化', '发送')) return
    if (kind === 'stop' && !await confirm('电脑会中断正在处理的任务。', '停止任务', '停止')) return
    const deciding = ['accept', 'decline', 'answer'].includes(kind)
    if (deciding && (!armed.value || !(review ?? ask))) return
    const op: Operation = { id: crypto.randomUUID(), kind, selection, revision: view.revision, text, ...more,
      approval: deciding ? (review ?? ask)?.id : undefined }
    if (kind === 'start' && !view.thread) {
      const initial = view.access?.current
      op.access = access.value ?? (initial === 'ask' || initial === 'review' ? initial : undefined)
    }
    if (op.access === 'full') op.confirmed = true
    if (kind === 'start' || kind === 'settings') {
      op.serviceTier = fast.value ? 'priority' : null
      if (current.value) {
        op.model = current.value.id
        op.effort = effort.value || undefined
        if (choice.value?.serviceTier !== undefined) op.tierChosen = true
      }
    }
    await link.send(op, () => !stopped && active.value?.selection === selection &&
      task.value?.revision === view.revision && task.value.thread === view.thread && task.value.cwd === view.cwd &&
      task.value.state === view.state && task.value.turn === view.turn &&
      (!op.approval || (ask ? ask.id === task.value.question?.id : review?.id === approval.value?.id && review?.detail === approval.value?.detail &&
        review?.cwd === approval.value?.cwd && review?.reason === approval.value?.reason && (kind !== 'accept' || canAccept.value))))
    const turn = turns.value.at(-1)
    pending.value = { id: op.id, text, key, kind, turn: turn?.id, count: 0 }
    if (text) {
      pending.value.count = said(turn, text) + outgoing.value.filter(m => m.turn === turn?.id && m.text === text).length
      outgoing.value.push(pending.value)
      void nextTick(() => jump())
    }
    wait = window.setTimeout(() => {
      disconnect(target.pc, '', false)
      void link.connect()
    }, 21000)
  } catch {
    if (kind === 'settings' && active.value?.selection === selection) choice.value = undefined
    ElMessage.warning('任务状态或连接已变化，请重新核对')
  } finally {
    confirming.value = false
  }
}

function enter(e: Event) {
  if (!(e instanceof KeyboardEvent) || e.isComposing || e.shiftKey || phone.value || !mode.value) return
  e.preventDefault()
  void act(mode.value)
}

let resized: ResizeObserver | undefined
onMounted(() => {
  document.addEventListener('visibilitychange', reconcile)
  window.addEventListener('online', reconcile)
  // The keyboard or a growing input takes room from the conversation. Whoever was at its end stays there.
  if ('ResizeObserver' in window) {
    resized = new ResizeObserver(() => { if (chat.value && placed && !above.value && !selected.value) chat.value.scrollTop = chat.value.scrollHeight })
    resized.observe(chat.value!)
  }
  document.addEventListener('selectionchange', selectText)
  document.addEventListener('keydown', focusSearch)
})
onBeforeUnmount(() => {
  stopped = true
  document.removeEventListener('visibilitychange', reconcile)
  window.removeEventListener('online', reconcile)
  resized?.disconnect()
  document.removeEventListener('selectionchange', selectText)
  document.removeEventListener('keydown', focusSearch)
  clearTimeout(searching)
  clearTimeout(opening)
  clearTimeout(wait)
  clearTimeout(away)
  for (const link of links.values()) link.stop()
})
</script>

<template>
  <section ref="root" class="workspace" :class="{ 'show-list': listOpen || !active, collapsed: collapsed && !phone }" aria-label="远程 Codex"
    :style="{ '--list': widths.list && widths.list + 'px', '--file': widths.file && widths.file + 'px' }">
    <ThreadList ref="list" :inert="inspector?.wide" v-model:query="query" :filter="filter" :computers="online" :links="links" :rows="rows" :active="active" :busy="listBusy"
      @filter="changeDevice" @choose="choose" @new="newThread" @manage="manage" @close="emit('close')" @collapse="collapsed = true" />
    <section class="pane" :inert="phone ? inspector?.shown : inspector?.wide" aria-label="当前对话">
      <PaneEdge v-if="!phone && !collapsed" v-model="widths.list" label="调整历史对话宽度" side="left" :min="240" :max="520" :pane="() => list!.$el" />
      <PaneEdge v-if="!phone && inspector?.shown" v-model="widths.file" label="调整文件预览宽度" side="right" :min="320" :max="2400" :pane="() => inspector!.$el" />
      <header class="bar">
        <IconButton v-if="phone" :icon="Back" label="打开历史对话" @click="listOpen = true" />
        <IconButton v-else-if="collapsed" :icon="Sidebar" label="展开历史对话" @click="collapsed = false" />
        <ThreadHeading v-if="active && !fresh" :key="active.selection" :title="title" :task="task"
          :turns="turns" :device="device?.label" :where="where" @jump="jump"
          :connecting="!task && turns.length && !problem ? (computer?.state.ready ? '正在读取' : '连接中') : ''" />
        <div v-else class="grow" />
        <div class="bar tools">
          <IconButton v-if="task && files.length && !phone" :icon="Files" label="对话文件" :aria-pressed="!!inspector?.shown"
            @click="inspector?.open()" />
          <el-dropdown v-if="computer && !paused" ref="more" trigger="click" placement="bottom-end" :show-arrow="false">
            <el-button class="icon-only" text circle :icon="More" aria-label="更多操作" @keydown.esc="dismissMenu" />
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item v-if="!fresh" :icon="Compose" :disabled="busy" @click="newThread()">新对话</el-dropdown-item>
                <el-dropdown-item v-if="phone && task && files.length" :icon="Files" @click="inspector?.open()">对话文件</el-dropdown-item>
                <el-dropdown-item :icon="Refresh" :disabled="busy" @click="reload">刷新对话</el-dropdown-item>
                <el-dropdown-item v-if="phone" divided :icon="Close" @click="emit('close')">关闭远程视图</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
          <IconButton v-if="!phone || !computer" :icon="Close" label="关闭远程视图" @click="emit('close')" />
        </div>
      </header>
      <div ref="chat" class="history" @scroll.passive="measure" @click="settle" :class="{ welcome: fresh && !problem }" tabindex="0" aria-label="对话记录">
        <div v-if="problem" class="blank">
          <p role="status">{{ problem }}</p>
          <el-button @click="reload">重新连接</el-button>
        </div>
        <div v-else-if="!active" class="blank">
          <img src="@/assets/phase-codex.svg" width="52" height="52" alt="" />
          <p>{{ rows.length ? '选择一条对话' : '在电脑上使用 Codex' }}</p>
          <el-button type="primary" :disabled="!online.length" @click="newThread()">新对话</el-button>
        </div>
        <div v-else-if="!task && !turns.length && !fresh" class="blank" role="status">正在读取对话…</div>
        <div v-else class="conversation">
          <div v-if="older" class="earlier">
            <el-button text :loading="!!loadingOlder" @click="loadOlder">查看更早的消息</el-button>
          </div>
          <ThreadTurns v-if="turns.length || outgoing.length" :key="active.pc + '/' + active.thread" :turns="turns" :covers="inspector?.covers"
            :outgoing="outgoing" :sending="pending?.id"
            :live="task?.state === 'running'" :reading="above"
            :working="working" :can-quote="!!mode && !busy" @quote="quote" @preview="preview" />
          <div v-else class="blank">
            <img src="@/assets/phase-codex.svg" width="52" height="52" alt="" />
            <h2>{{ fresh ? '今天想研究什么？' : '暂无消息' }}</h2>
          </div>
          <p v-if="task?.state === 'running'" class="doing"><span role="status">{{ doing }}</span><small v-if="elapsed >= 10_000" aria-hidden="true">已用时 {{ duration(elapsed) }}</small></p>
          <p v-else-if="task?.state === 'stopped' || (task?.state === 'failed' && !task.latest?.error)" class="doing" :class="task.state" role="status">{{ states[task.state] }}</p>
          <section v-if="approval" class="review" :key="approval.id" aria-label="审批详情">
            <div class="bar">
              <strong class="grow">{{ (approval.child ? '子任务 · ' : '') + (task?.state === 'command' ? '执行命令' : '修改文件') }}</strong>
              <span class="where">{{ [device?.label, (task?.approvals ?? 0) > 1 ? '待审批 ' + task?.approvals + ' 项' : ''].filter(Boolean).join(' · ') }}</span>
            </div>
            <code>{{ approval.cwd }}</code>
            <div v-if="canAccept && approval.reason">{{ approval.reason }}</div>
            <pre v-if="approval.detail" dir="ltr">{{ approval.detail }}</pre>
            <div v-if="!canAccept" role="status">请回到电脑核对完整请求。</div>
            <div class="actions">
              <el-button :disabled="busy || !armed" @click="act('decline')">拒绝</el-button>
              <el-button v-if="canAccept" type="primary" :disabled="busy || !armed" @click="act('accept')">允许一次</el-button>
            </div>
          </section>
          <QuestionCard v-else-if="task?.question" :key="task.question.id" class="question-card" :ask="task.question" :device="device?.label"
            :given="answersFor(answerKey!, task.question.items)"
            :disabled="busy || !armed" :max="limit" @answer="answers => act('answer', { answers })" @refuse="act('decline')" />
          <el-alert v-else-if="needsReview || task?.state === 'attention'" type="warning" :closable="false" title="请在电脑上确认请求" />
          <el-alert v-else-if="task?.state === 'readonly'" type="info" :closable="false" title="原任务由另一个客户端处理，当前只能查看" />
          <el-alert v-else-if="task?.occupied" type="warning" :closable="false"
            title="这条对话正在电脑的其他窗口里打开。先保存工作，再在助手里点「重启 ChatGPT」" />
        </div>
      </div>
      <div v-if="turns.length && (above || selected)" class="back">
        <el-button v-if="selected && mode && !busy" round @pointerdown.prevent @click="quote(selected)">引用选中内容</el-button>
        <el-button v-else-if="approval || task?.question" round :icon="Down" @click="jump()">{{ approval ? '前往审批' : '前往提问' }}</el-button>
        <IconButton v-else :icon="Down" label="回到最新" @click="jump()" />
      </div>
      <div v-if="task || draft || quoted || fresh || waiting" class="foot">
        <div v-if="waiting && computer?.state.stuck" class="stuck bar" role="status">
          <span class="grow">{{ computer.state.problem || '暂时连不上电脑，正在重试…' }}</span>
          <el-button text @click="reload">重新连接</el-button>
        </div>
        <div v-if="fresh && active && device" class="location bar">
          <label class="device" :title="device.label">
            <el-icon><Monitor /></el-icon><span>{{ device.label }}</span>
            <template v-if="online.length > 1 || !device.online">
              <el-icon><ChevronDown /></el-icon>
              <select aria-label="选择工作电脑" :value="active.pc" :disabled="busy"
                @change="newThread(($event.target as HTMLSelectElement).value)">
                <option v-if="!device.online" disabled :value="device.id">{{ device.label }}</option>
                <option v-for="pc in online" :key="pc.id" :value="pc.id">{{ pc.label }}</option>
              </select>
            </template>
          </label>
          <ProjectPicker v-if="computer?.state.space && computer.state.ready" :key="active.pc" v-model:creating="creating"
            :link="computer" :device="device.label" :selected="active.project" :disabled="busy"
            @choose="key => newThread(device!.id, key)" />
        </div>
        <div class="composer">
          <div v-if="quoted && !pending?.text" class="quote">
            <span>{{ quoted }}</span>
            <IconButton :icon="Close" label="移除引用" :disabled="busy" @click="updateDraft(draft, '')" />
          </div>
          <el-input v-if="mode || draft || waiting" ref="input" :model-value="pending?.text ? '' : draft" @update:model-value="updateDraft"
            type="textarea" :readonly="(!mode && !waiting) || (busy && pending?.kind !== 'settings')" :autosize="{ minRows: 1, maxRows: 8 }"
            :aria-label="!mode && !waiting ? '保留的草稿' : mode === 'start' ? '新问题' : '补充要求'"
            :placeholder="mode === 'steer' ? '给当前任务补充要求…' : fresh ? '输入你的问题…' : '继续这条对话…'"
            @keydown.enter="enter" />
          <div class="bar">
            <AccessPicker v-if="task?.access" :menu="task.access" :selected="access"
              :disabled="busy || mode !== 'start'" @choose="setAccess" />
            <span class="grow" />
            <ModelPicker v-if="task?.settings && models.length && mode" :key="active?.selection"
              :indicator-label="current?.fast ? fastStatus : undefined"
              v-model:effort="effort" :models="models" :model="model" :disabled="busy" @select="selectModel" @reload="reload">
              <template #summary>
                <span>{{ (phone ? shortModel : fullModel) || '跟随电脑' }}</span>
                <strong v-if="effort">{{ strength[effort] || effort }}</strong>
              </template>
              <template #indicator>
                <FastBolt v-if="current?.fast && (fast || unknownTier)" class="speed" :class="{ unknown: unknownTier }" aria-hidden="true" />
              </template>
              <template v-if="current?.fast" #control>
                <span class="speed-control">
                  <IconButton class="fast" :icon="FastBolt" placement="top" :disabled="busy"
                    :aria-pressed="unknownTier ? 'mixed' : fast" :label="fastLabel" @click="toggleFast" />
                </span>
              </template>
            </ModelPicker>
            <span v-if="pending && !pending.text && pending.kind !== 'settings'" role="status">等待电脑确认…</span>
            <span v-if="!pending?.text && size > limit - 200" class="count" :class="{ over: tooLong }" :role="tooLong ? 'status' : undefined">{{ size }} / {{ limit }}</span>
            <IconButton v-if="task && ['running', 'command', 'file', 'attention'].includes(task.state)"
              class="stop-task" :icon="Stop" :disabled="busy" label="停止任务" @click="act('stop')" />
            <el-button v-if="waiting || mode === 'start' || (mode && draft.trim())" :disabled="!mode || busy || !draft.trim() || tooLong" :aria-label="mode === 'steer' ? '发送补充' : '发送问题'"
              circle type="primary" class="send" :icon="Up" @click="mode && act(mode)" />
          </div>
        </div>
      </div>
    </section>
    <ThreadFiles v-if="task && active && computer && files.length" ref="inspector" :key="active.selection"
      :files="files" :selection="active.selection" :send="computer.send" />
  </section>
</template>

<style scoped>
/* As in ChatGPT: a light sidebar beside a white conversation, no grey frame around cards. */
.workspace { height: 100%; display: grid; position: relative; grid-template-columns: minmax(0, var(--side)) minmax(352px, 1fr);
  background: var(--lab-bg-card); box-sizing: border-box; color: var(--lab-text); }
.workspace > :first-child { background: var(--lab-bg-side); }
/* As ChatGPT: slim, and only while the pointer is over the pane. scrollbar-width would bring back the system bar and its arrows. */
.workspace :deep(*)::-webkit-scrollbar { width: 8px; height: 8px; }
.workspace :deep(*)::-webkit-scrollbar-thumb { border-radius: 8px; background: transparent; }
.workspace :deep(:is(:hover, :focus-within))::-webkit-scrollbar-thumb { background: color-mix(in srgb, var(--lab-text) 16%, transparent); }
.workspace.collapsed { grid-template-columns: minmax(0, 1fr); }
.workspace.collapsed > :first-child { display: none; }
/* The file takes the width chosen for it, or ChatGPT's usual one, as long as the conversation keeps 352px. */
.workspace { --side: var(--list, clamp(248px, 20vw, 320px)); --usual: max(min(160dvh, 100% - var(--side) - 500px), min(640px, 100% - var(--side) - 352px)); }
.workspace.collapsed { --side: 0px; }
.workspace:has(.inspector) { grid-template-columns: minmax(240px, var(--side)) minmax(352px, 1fr) minmax(320px, var(--file, var(--usual))); }
.workspace.collapsed:has(.inspector) { grid-template-columns: minmax(352px, 1fr) minmax(320px, var(--file, var(--usual))); }
.inspector.wide { position: absolute; inset: 0; z-index: 3; border: 0; }
@media (max-width: 1180px) {
  .workspace:has(.inspector) { --side: 0px; grid-template-columns: minmax(352px, 1fr) minmax(320px, var(--file, var(--usual))); }
  .workspace:has(.inspector) > :first-child, .workspace:has(.inspector) .edge.left { display: none; }
}
@media (max-width: 768px) {
  .workspace:has(.inspector) { grid-template-columns: minmax(0, 1fr); }
  .inspector { position: absolute; inset: 0; z-index: 3; }
}
.pane { position: relative; min-width: 0; min-height: 0; display: flex; flex-direction: column; }
.bar { display: flex; align-items: center; gap: 8px; }
.grow { flex: 1; min-width: 0; }
header { min-height: 36px; padding: 6px 14px 6px 22px; }
h2 { margin: 0; font-size: var(--lab-heading); font-weight: 600; }
.foot { font-size: var(--lab-caption); color: var(--lab-text-3); }
.back { display: flex; justify-content: center; flex: none; }
.back > * { border: 1px solid var(--lab-border); background: var(--lab-bg-card); border-radius: 30px;
  box-shadow: var(--lab-shadow-card); }
.history { flex: 1; min-height: 0; overflow: auto; padding: 12px 20px 28px; scroll-behavior: auto; overflow-anchor: none; }
.conversation, .composer { max-width: 736px; margin: auto; }
.earlier, .blank { text-align: center; margin: 0 auto 16px; }
.blank { padding: 10vh 12px 0; display: grid; place-items: center; gap: 12px; }
.welcome { display: grid; align-items: center; }
.welcome .blank { margin: 0; gap: 20px; padding: 12px; }
.welcome h2 { font-size: var(--lab-display); font-weight: 500; letter-spacing: -.025em; }
@media (min-width: 769px) {
  .pane:has(.project[aria-expanded=true]) .welcome .blank { transform: translateY(-20dvh); }
}
@media (prefers-reduced-motion: no-preference) {
  .welcome .blank { transition: transform .18s ease; }
}
.stuck { max-width: 736px; margin: 0 auto 6px; }
.location { margin: auto; max-width: 736px; box-sizing: border-box; padding: 6px 10px 18px;
  border-radius: var(--lab-radius-lg) var(--lab-radius-lg) 0 0; background: var(--lab-bg); color: var(--lab-text); }
.device { position: relative; display: flex; gap: 6px; align-items: center; padding: 6px 8px; min-width: 0;
  max-width: 48%; border-radius: var(--lab-radius); }
.device span { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.device select { position: absolute; inset: 0; width: 100%; opacity: 0; cursor: pointer; }
.device:has(select):hover { background: var(--lab-bg-hover); }
.device:focus-within { outline: 2px solid var(--el-color-primary); }
.location + .composer { position: relative; margin-top: -14px; background: var(--lab-bg-card); }
.review, .blank { overflow-wrap: anywhere; }
.review { padding: 16px; border-radius: var(--lab-radius-lg); background: var(--lab-bg-subtle); display: grid;
  gap: 12px; grid-template-columns: minmax(0, 1fr); line-height: 1.6; }
.conversation > :is(.review, .question-card, .el-alert) { margin-top: 28px; }
.where { font-size: var(--lab-caption); color: var(--lab-text-3); }
.count { font-variant-numeric: tabular-nums; }
.count.over { color: var(--el-color-danger); }
.doing small { margin-left: 10px; font-size: var(--lab-caption); font-variant-numeric: tabular-nums; }
.actions { display: flex; justify-content: flex-end; gap: 4px; }
.doing { margin: 22px 0 0; font-size: var(--lab-heading); line-height: 1.625; color: var(--lab-text-3); }
.doing.failed { color: var(--el-color-danger); }
/* A light passes over the words again and again while Codex works, as in ChatGPT. */
@media (prefers-reduced-motion: no-preference) and (forced-colors: none) {
  .doing span { color: transparent; background: linear-gradient(100deg, var(--lab-text-3) 38%,
    color-mix(in srgb, var(--lab-text-3) 18%, var(--lab-bg-card)) 50%, var(--lab-text-3) 62%) 100% 0 / 250% 100%;
    background-clip: text; animation: gleam 2.4s linear infinite; }
}
@keyframes gleam { 80%, to { background-position: 0 0; } }
code, pre { font-family: var(--lab-mono); font-size: var(--lab-caption); }
pre { white-space: pre-wrap; margin: 0; padding: 12px; border-radius: var(--lab-radius); background: var(--lab-bg-card); }
.foot { padding: 8px 20px max(16px, env(safe-area-inset-bottom)); max-height: 48%; overflow-y: auto; }
.composer {
  container-type: inline-size;
  border: 1px solid var(--el-border-color-extra-light);
  border-radius: var(--lab-radius-lg);
  background: var(--lab-bg-card);
  box-shadow: var(--lab-composer-shadow);
  padding: 14px 8px 8px;
}
.composer:focus-within { border-color: var(--el-color-primary-light-5); box-shadow: var(--lab-composer-shadow), var(--lab-focus-ring); }
.quote { display: flex; align-items: center; gap: 8px; margin: 0 4px 10px; padding-left: 10px;
  color: var(--lab-text-2); line-height: 1.6; border-left: 2px solid var(--lab-selected-fg); }
.quote span { flex: 1; max-height: 4.8em; overflow-y: auto; overflow-wrap: anywhere; }
.composer :deep(.el-textarea__inner) { padding: 0 8px; box-shadow: none; resize: none; line-height: 1.5; font-size: var(--lab-heading); color: var(--lab-text); }
.composer .bar { margin-top: 10px; gap: 6px; }
.composer .bar:has([role=status]) { flex-wrap: wrap; }
/* One round black key: send, or stop while a task runs. */
.composer :deep(.el-button:is(.send, .stop-task)) { --el-button-bg-color: var(--lab-text); --el-button-border-color: var(--lab-text);
  --el-button-hover-bg-color: var(--lab-text-2); --el-button-hover-border-color: var(--lab-text-2);
  --el-button-active-bg-color: var(--lab-text); --el-button-active-border-color: var(--lab-text);
  --el-button-disabled-bg-color: var(--lab-bg-hover); --el-button-disabled-border-color: var(--lab-bg-hover);
  --el-button-disabled-text-color: var(--lab-text-3);
  width: 32px; height: 32px; flex-shrink: 0; font-size: var(--el-font-size-large); }
.composer :deep(.el-button.stop-task:not(.is-disabled)), .composer :deep(.el-button.stop-task:not(.is-disabled):hover) { color: var(--lab-bg-card); background: var(--lab-text); }
.composer :deep(.model-button) {
  max-width: min(320px, 60%);
  min-width: 0;
  background: transparent;
  min-height: 32px;
  padding: 5px 10px;
  gap: 6px;
  font-size: var(--lab-chat-tool);
}
.composer :deep(.model-button strong) { color: var(--lab-text-3); font-weight: 400; }
.composer :deep(.model-button[aria-expanded=true]) { background: var(--lab-bg-hover); }
.speed { width: 14px; flex: none; color: var(--lab-selected-fg); }
.speed.unknown { color: var(--lab-text-3); fill: none; stroke-dasharray: 3 2; }
.speed-control { display: flex; }
.speed-control :deep(.fast) { border-radius: var(--lab-radius); }
.speed-control :deep(.fast:not([aria-pressed=true]) svg) { fill: none; }
.speed-control :deep(.fast[aria-pressed=mixed]) { outline: 1px dashed var(--lab-text-3); }
.speed-control :deep(.fast[aria-pressed=true]) { color: var(--lab-selected-fg); background: var(--lab-selected-bg); }
@media (max-width: 768px) {
  .workspace { grid-template-columns: minmax(0, 1fr); }
  .workspace > :first-child { background: var(--lab-bg-card); border-right: 0; }
  .show-list .pane, .workspace:not(.show-list) > :first-child { display: none; }
  .pane { border-radius: 0; }
  header, .tools { gap: 4px; }
  header.bar { display: grid; grid-template-columns: 40px minmax(0, 1fr) 40px; }
  header { padding: 4px 6px; }
  header :deep(.icon-only) { width: 40px; height: 40px; }
  .composer :deep(.el-button:is(.send, .stop-task)) { width: 40px; height: 40px; }
  .actions :deep(.el-button) { min-height: 40px; padding-inline: 20px; }
  .history { padding: 16px; }
  .foot { padding: 12px 10px max(10px, env(safe-area-inset-bottom)); }
  .composer { padding: 12px 8px 8px; }
}
@container (max-width: 560px) {
  .composer:has(.model-button[aria-expanded=true]) :deep(textarea::placeholder) { color: transparent; }
  .composer .bar { gap: 4px; margin-top: 12px; }
  .composer :deep(.model-button) { font-size: var(--lab-caption); padding-inline: 9px; gap: 5px; }
  .composer :deep(.access) { gap: 4px; padding-inline: 4px; }
}
@container (max-width: 330px) {
  .composer .bar { gap: 2px; }
  .composer :deep(.model-button) { padding-inline: 3px; gap: 4px; }
  .composer :deep(.access.full .el-icon) { display: none; }
}
</style>
