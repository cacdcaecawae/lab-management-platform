import { computed, nextTick, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ApiError } from '@/api/client'
import { useUnsavedGuard } from '@/composables/useUnsavedGuard'
import { useAuthStore } from '@/stores/auth'
import { showActionError, showError } from '@/utils/errors'
import { requestId } from '@/utils/requestId'
import { assistant, type Attachment, type Chat, type Overview, type Turn } from './api'

export function useChat(scroll: (force?: boolean) => void) {
  const auth = useAuthStore()
  const overview = ref<Overview>()
  const showing = ref(true)
  const loadError = ref(false)
  const busy = ref(false)
  const generating = ref(false)
  const runningId = ref<number>()
  const stopping = ref(false)
  const sendingFiles = ref('')
  const failed = ref<string[]>([])
  const historyOpen = ref(false)
  const chats = ref<Chat[]>([])
  const current = ref<Chat>()
  const turns = ref<Turn[]>([])
  const prompt = ref('')
  const model = ref('')
  const effort = ref('')
  const files = ref<Attachment[]>([])
  const preview = ref<Attachment>()
  const more = ref(false)
  const page = ref(0)
  const locked = computed(() => generating.value || !!sendingFiles.value || busy.value)
  const ready = computed(() => !!overview.value?.enabled && overview.value.configured)
  const canSend = computed(() => ready.value && !locked.value && !!overview.value?.models.some(item => item.id === model.value)
    && !failed.value.length && !!prompt.value.trim() && !['running', 'stopping'].includes(turns.value.at(-1)?.state ?? ''))
  let active = true
  let controller: AbortController | undefined
  let unconfirmed: { fingerprint: string; id: string } | undefined
  useUnsavedGuard({}, () => true, () => !!prompt.value.trim() || !!files.value.length || !!sendingFiles.value || generating.value, 'tab')

  function select(id: string, preferred = '') {
    const option = overview.value?.models.find(item => item.id === id)
    if (!option) return
    model.value = id
    effort.value = option.efforts.includes(preferred) ? preferred
      : option.efforts.includes('medium') ? 'medium' : option.efforts[0] ?? ''
  }

  async function refresh(reload = true) {
    try {
      const result = await assistant.overview(!reload && ready.value ? overview.value?.models : undefined)
      overview.value = result
      if (result.models.some(item => item.id === model.value)) select(model.value, effort.value)
      else if (result.models[0]) {
        if (model.value) ElMessage.warning('原模型已不可用，请在发送前确认当前模型')
        select(result.models[0].id)
      }
      loadError.value = false
    } catch (e) {
      if (!overview.value) loadError.value = true
      if (active) showError(e)
    }
  }

  async function reloadModels() {
    if (locked.value) return
    busy.value = true
    try {
      await refresh()
    } finally {
      busy.value = false
    }
  }

  async function history(append = false, show = true) {
    if (locked.value) return
    historyOpen.value = show
    busy.value = true
    try {
      const n = append ? page.value + 1 : 1
      const [result] = await Promise.all([assistant.history(n), show && !append ? refresh(false) : undefined])
      chats.value = append ? chats.value.concat(result.results) : result.results
      more.value = !!result.next
      page.value = n
    } catch (e) {
      showError(e)
    } finally {
      busy.value = false
    }
  }

  function restoreOptions(turn: Turn) {
    if (overview.value?.models.some(m => m.id === turn.model)) select(turn.model, turn.effort)
    else if (overview.value?.models.length) ElMessage.warning('原模型已不可用，请在发送前确认当前模型')
    else {
      model.value = turn.model
      effort.value = turn.effort
    }
  }

  function forget(chat: Chat) {
    if (chat.id === current.value?.id) {
      const deleted = new Set(turns.value.flatMap(turn => turn.files.map(file => file.id)))
      files.value = files.value.filter(file => !deleted.has(file.id))
      turns.value = []
      preview.value = undefined
      current.value = undefined
      unconfirmed = undefined
    }
    chats.value = chats.value.filter(c => c.id !== chat.id)
  }

  async function open(chat?: Chat, reload = false) {
    if (locked.value) return
    const same = chat && chat.id === current.value?.id
    if (!same && (prompt.value.trim() || files.value.length) && !await ElMessageBox.confirm(
      '切换对话会清空未发送的文字，附件可在最近对话里找回。', '切换对话',
      { confirmButtonText: '切换', cancelButtonText: '留下' },
    ).then(() => true, () => false)) return
    busy.value = true
    const checking = reload ? refresh() : undefined
    try {
      const data = chat && await assistant.open(chat.id)
      current.value = chat
      turns.value = data?.turns ?? []
      historyOpen.value = false
      if (same) {
        scroll()
        return
      }
      const last = turns.value.at(-1)
      if (last) restoreOptions(last)
      unconfirmed = undefined
      prompt.value = ''
      files.value = []
      preview.value = undefined
      failed.value = []
      scroll(true)
    } catch (e) {
      if (chat && e instanceof ApiError && e.status === 404 && e.body.code !== 'module_disabled') forget(chat)
      showError(e)
    } finally {
      await checking
      busy.value = false
    }
  }

  async function remove(chat: Chat) {
    if (locked.value || !await ElMessageBox.confirm('这条对话和其中的附件将永久删除。', '删除对话', {
      confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning',
    }).then(() => true, () => false)) return
    busy.value = true
    try {
      await assistant.remove(chat.id)
      forget(chat)
    } catch (e) {
      showActionError(e)
      return
    } finally {
      busy.value = false
    }
    if (active && more.value) await history(false, historyOpen.value)
  }

  async function upload(list: File[]) {
    if (!ready.value || locked.value || !list.length) return
    if (files.value.length + list.length > 3) {
      ElMessage.warning('每次最多添加 3 个附件')
      return
    }
    try {
      for (const file of list) {
        if (!active) return
        sendingFiles.value = file.name
        try {
          if (file.size > 8 * 1024 ** 2) {
            ElMessage.warning('单个文件不能超过 8 MB')
            failed.value.push(file.name)
            continue
          }
          const item = await assistant.upload(file)
          files.value.push(item)
          const retry = failed.value.indexOf(file.name)
          if (retry !== -1) failed.value.splice(retry, 1)
          overview.value?.drafts.unshift(item)
        } catch (e) {
          failed.value.push(file.name)
          showActionError(e)
        }
      }
    } finally {
      sendingFiles.value = ''
    }
  }

  function detach(file: Attachment) {
    files.value = files.value.filter(f => f.id !== file.id)
    if (preview.value?.id === file.id) preview.value = undefined
  }

  async function discard(file: Attachment) {
    if (locked.value || !await ElMessageBox.confirm(`将永久删除未发送的「${file.name}」，无法找回。`, '删除附件', {
      confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning',
    }).then(() => true, () => false)) return
    busy.value = true
    try {
      await assistant.discard(file.id).catch(e => {
        if (!(e instanceof ApiError && e.status === 404)) throw e
      })
      detach(file)
      if (overview.value) overview.value.drafts = overview.value.drafts.filter(f => f.id !== file.id)
    } catch (e) {
      showError(e)
    } finally {
      busy.value = false
    }
  }

  function restore(file: Attachment) {
    if (locked.value) return
    if (files.value.length >= 3) {
      ElMessage.warning('每次最多添加 3 个附件')
      return
    }
    if (!files.value.some(f => f.id === file.id)) files.value.push(file)
    historyOpen.value = false
  }

  function recover(turn: Turn) {
    if (locked.value) return
    if (prompt.value.trim() || files.value.length || failed.value.length) {
      ElMessage.info('请先处理输入框中的内容，再取回原问题')
      return
    }
    prompt.value = turn.question
    files.value = [...turn.files]
    restoreOptions(turn)
    preview.value = undefined
    scroll(true)
    return true
  }

  async function stop() {
    const turn = turns.value.at(-1)
    if (!turn || turn.state !== 'running' || stopping.value) return
    const live = runningId.value === turn.id
    if (live) stopping.value = true
    else if (locked.value) return
    else busy.value = true
    try {
      const { stopped } = await assistant.stop(turn.id)
      if (stopped && turn.state === 'running') turn.state = 'stopping'
    } catch (e) {
      if (active) showActionError(e)
    } finally {
      if (!live) busy.value = false
      else if (runningId.value === turn.id && turn.state !== 'stopping') stopping.value = false
    }
    // A reopened conversation has no local stream to deliver the final frame.
    if (!live && active && current.value) await open(current.value)
  }

  async function send() {
    if (!canSend.value) return
    generating.value = true
    controller = new AbortController()
    let received: Turn | undefined
    let stale = false
    try {
      const draft = {
        question: prompt.value.trim(), conversation_id: current.value?.id,
        last_turn_id: turns.value.at(-1)?.id,
        files: files.value.map(f => f.id), model: model.value, effort: effort.value,
      }
      const fingerprint = JSON.stringify(draft)
      if (unconfirmed?.fingerprint !== fingerprint) unconfirmed = { fingerprint, id: requestId() }
      await assistant.send({ ...draft, request_id: unconfirmed.id }, controller.signal, event => {
        if ('conversation' in event) {
          unconfirmed = undefined
          runningId.value = event.turn.id
          current.value = event.conversation
          chats.value = [event.conversation, ...chats.value.filter(c => c.id !== event.conversation.id)]
          turns.value.push(event.turn)
          received = turns.value.at(-1)!
          if (overview.value) overview.value.drafts = overview.value.drafts.filter(f => !files.value.some(used => used.id === f.id))
          files.value = []
          prompt.value = ''
          scroll(true)
        } else if (received && 'delta' in event) {
          received.answer += event.delta
          scroll()
        } else if (received && 'state' in event) {
          runningId.value = undefined
          received.state = event.state
          received.sources = event.sources
          if (event.error) ElMessage.warning(event.error)
          scroll()
        }
      })
    } catch (e) {
      stale = e instanceof ApiError && e.body.code === 'stale_conversation'
      if (received) {
        // Missing the final frame doesn't tell us whether the server saved a full answer.
        stale = true
        if (active) ElMessage.warning('连接中断，正在核对已保存的回答')
      } else if (active && e instanceof ApiError && e.body.code === 'missing_image') ElMessage.error(e.message)
      else if (active && !controller.signal.aborted) showActionError(e)
    } finally {
      runningId.value = undefined
      stopping.value = false
      controller = undefined
      if (active && showing.value) await refresh(false)
      generating.value = false
      if (active && showing.value && stale && current.value) await open(current.value)
      await nextTick()
      scroll()
    }
  }

  onMounted(async () => {
    if (auth.focused) await history(false, false)
    if (active) await reloadModels()
  })
  onDeactivated(() => {
    showing.value = false
    historyOpen.value = false
    preview.value = undefined
  })
  onActivated(async () => {
    if (showing.value) return
    showing.value = true
    if (locked.value) return // In particular, let an existing stream deliver its final frame.
    if (current.value) await open(current.value, true)
    else await reloadModels()
  })
  onBeforeUnmount(() => { active = false; controller?.abort() })
  return {
    overview, loadError, reloadModels, showing, select, ready, busy, locked, generating, sendingFiles, failed, canSend,
    historyOpen, history, chats, current, more, open, remove, turns, prompt, model, effort,
    upload, files, detach, discard, restore, recover, preview, send, stop, runningId, stopping,
  }
}
