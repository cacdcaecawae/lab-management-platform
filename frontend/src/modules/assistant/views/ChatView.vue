<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { ArrowUp, Clock, Close, CopyDocument, DataAnalysis, Delete, Download, EditPen, Monitor, Paperclip, Plus, Refresh, Search, Setting } from '@element-plus/icons-vue'
import dayjs from 'dayjs'
import phase from '@/assets/phase-icon.png'
import IconButton from '@/components/IconButton.vue'
import { useLiveSearch } from '@/composables/useLiveSearch'
import { useAuthStore } from '@/stores/auth'
import { sidebarFolded } from '@/layouts/nav'
import { phone } from '@/layouts/phone'
import AnswerText from '@/components/AnswerText.vue'
import AttachmentCard from '../AttachmentCard.vue'
import ModelPicker from '@/components/ModelPicker.vue'
import PreviewPane from '../PreviewPane.vue'
import { copyText as copy } from '@/utils/clipboard'
import { showActionError } from '@/utils/errors'
import { assistant, fileUrl } from '../api'
import { useChat } from '../useChat'

const auth = useAuthStore()
const input = ref<HTMLTextAreaElement>()
const picker = ref<HTMLInputElement>()
const body = ref<HTMLElement>()
const dragging = ref(false)
const query = window.matchMedia?.('(max-width: 1024px)')
const narrow = ref(query?.matches ?? false)
const resize = () => { narrow.value = query.matches }
query?.addEventListener('change', resize)
onBeforeUnmount(() => query?.removeEventListener('change', resize))
const {
  overview, loadError, reloadModels, showing, select, ready, busy, locked, generating, holding, sendingFiles, failed, canSend,
  historyOpen, history, find, listing, chats, current, more, go, open, remove, turns, prompt, model, effort,
  upload, files, detach, discard, restore, recover, preview, send, stop, runningId, stopping, drawing,
} = useChat(scroll, focus)
const showRecent = computed(() => showing.value && !phone.value && !sidebarFolded.value && !!overview.value)
// Wait for an idle chat on the first expansion. The clock may already have opened the same list.
watch(() => showRecent.value && !locked.value, () => {
  if (!historyOpen.value) void history(false, false)
}, { once: true })
const filters = reactive({ search: '' })
const keyword = useLiveSearch(filters)
watch(() => filters.search, find)
// The sidebar's 最近对话 shows the same list, so closing the drawer drops the search.
watch(historyOpen, shown => { if (!shown) keyword.value = filters.search = '' })
const types = computed(() => '.png,.jpg,.jpeg,.md,.txt,.csv' + (overview.value?.documents ? ',.pdf,.doc,.docx' : ''))
const suggestions = computed(() => [
  overview.value?.documents
    ? { label: '读一篇论文', prompt: '请梳理这篇论文的研究问题、方法和主要证据，并指出还需要验证的地方。' }
    : { label: '梳理研究思路', prompt: '请把下面的研究思路整理为研究问题、假设和验证步骤。' },
  { label: '核对实验数据', prompt: '请核对数据中的单位、异常值和可能的记录错误，列出检查依据。' },
  { label: '润色英文摘要', prompt: '请在保留原意和所有数值的前提下润色这段英文摘要，并说明关键修改。' },
])

// Not on a phone, where it would pop up the keyboard over the conversation.
function focus() {
  if (!phone.value) void nextTick(() => input.value?.focus())
}
function scroll(force = false) {
  const el = body.value
  if (el && (force || el.scrollHeight - el.scrollTop - el.clientHeight < 96)) {
    void nextTick(() => { el.scrollTop = el.scrollHeight })
  }
}
function key(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && !narrow.value) {
    event.preventDefault()
    void send()
  }
}
function choose(event: Event) {
  const target = event.target as HTMLInputElement
  void upload(Array.from(target.files ?? []))
  target.value = ''
}
function drop(event: DragEvent) {
  dragging.value = false
  void upload(Array.from(event.dataTransfer?.files ?? []))
}
function paste(event: ClipboardEvent) {
  if (!event.clipboardData?.files.length) return
  event.preventDefault()
  void upload(Array.from(event.clipboardData.files))
}
function suggest(text: string) {
  if (busy.value || generating.value) return
  if (!prompt.value.trim()) prompt.value = text
  input.value?.focus()
}
</script>

<template>
  <Teleport v-if="showRecent && chats.length" defer to="#ai-recent">
    <nav class="recent" aria-label="最近对话">
      <h3>最近对话</h3>
      <button v-for="chat in chats.slice(0, 8)" :key="chat.id" type="button" :disabled="locked"
              :title="chat.title" :aria-current="current?.id === chat.id" @click="go(chat)">{{ chat.title }}</button>
      <button v-if="chats.length > 8 || more" type="button" :disabled="locked" @click="history()">查看更多</button>
    </nav>
  </Teleport>
  <el-result v-if="loadError" icon="warning" title="暂时无法打开 Phase AI">
    <template #extra><el-button @click="reloadModels">重试</el-button></template>
  </el-result>
  <section v-else class="chat-card" v-loading="!overview" :class="{ split: preview && !narrow }">
    <div class="chat" :class="{ empty: !turns.length, dragging }"
         @dragover.prevent="dragging = ready && !locked" @dragleave.self="dragging = false" @drop.prevent="drop">
      <div class="chat-tools">
        <!-- a phone has no top bar on this page: the history and the page name lead this one bar (as ChatGPT's app) -->
        <template v-if="phone">
          <IconButton :icon="Clock" label="最近对话" :disabled="locked" @click="history()" />
          <h1 class="phone-title">Phase AI</h1>
        </template>
        <span class="grow" />
        <IconButton v-if="!phone && auth.showModule('codex') && $router.hasRoute('codex')" :icon="Monitor"
                    label="本地 Codex" @click="$router.push({ name: 'codex' })" />
        <IconButton v-if="ready" :icon="DataAnalysis" label="我的用量"
                    @click="$router.push({ name: 'my-usage' })" />
        <template v-if="!phone">
          <IconButton :icon="Clock" label="最近对话" :disabled="locked" @click="history()" />
          <el-button :icon="Plus" :disabled="locked" @click="go()">新对话</el-button>
        </template>
        <IconButton v-else :icon="EditPen" label="新对话" :disabled="locked" @click="go()" />
      </div>
      <div ref="body" class="transcript">
        <div v-if="!turns.length && overview" class="intro">
          <img :src="phase" alt="" />
          <h2>{{ ready ? '今天想研究什么？' : 'Phase AI' }}</h2>
          <template v-if="!ready">
            <p v-if="overview.first_use" role="status">
              {{ overview.first_use === 'review' ? '首次开通未完成，请联系运维核对密钥。' : '首次开通待确认，请刷新重试。仍失败请联系运维。' }}
            </p>
            <p v-else>{{ !overview.configured ? '模型服务尚未配置' : '管理员或导师开通后即可使用网页对话' }}</p>
            <el-button v-if="auth.isSupervisor && !overview.first_use" :icon="Setting" @click="$router.push({ name: 'ai-usage', query: { tab: 'keys' } })">设置成员权限</el-button>
            <IconButton :icon="Refresh" label="刷新" :disabled="busy" @click="reloadModels" />
          </template>
        </div>
        <div v-else class="messages" role="log" aria-label="对话内容">
          <article v-for="turn in turns" :key="turn.id">
            <div class="attachments end" v-if="turn.files.length">
              <AttachmentCard v-for="file in turn.files" :key="file.id" :file="file" @open="preview = file" />
            </div>
            <div class="question">{{ turn.question }}</div>
            <div class="who"><img :src="phase" alt="" />{{ overview?.models.find(m => m.id === turn.model)?.name ?? turn.model }}</div>
            <AnswerText v-if="turn.answer" :text="turn.answer" :live="turn.state === 'running' || turn.state === 'stopping'" />
            <div v-if="turn.pictures.length" class="pictures">
              <button v-for="picture in turn.pictures" :key="picture.id" type="button" :aria-label="'预览 ' + picture.name" @click="preview = picture">
                <img :src="fileUrl(picture.id)" alt="" />
              </button>
            </div>
            <div v-if="turn.state === 'running' || turn.state === 'stopping'" class="muted" role="status">
              <span v-if="turn.state === 'stopping'">正在停止…</span>
              <span v-else-if="generating">{{ drawing ? '正在画图…' : '正在生成…' }}</span>
              <template v-if="!generating">
                <el-button v-if="turn.state === 'running'" :disabled="locked" @click="stop">停止</el-button>
                <el-button :disabled="locked" @click="open(current?.id)">刷新回答</el-button>
              </template>
            </div>
            <div v-else-if="turn.state !== 'done'" class="warning">
              {{ turn.state === 'failed' ? '未收到回答' : '回答已中断' }}
              <el-button v-if="ready" link type="primary" :disabled="locked" @click="recover(turn) && input?.focus()">
                {{ turn.files.length ? '取回问题和附件' : '取回问题' }}
              </el-button>
            </div>
            <div v-if="turn.sources.length" class="sources">
              <a v-for="(source, i) in turn.sources" :key="source.url" :href="source.url" target="_blank" rel="noreferrer noopener">
                {{ i + 1 }}. {{ source.title }}
              </a>
            </div>
            <div v-if="turn.state !== 'running' && turn.state !== 'stopping' && (turn.answer || turn.pictures.length)" class="turn-tools">
              <IconButton v-if="turn.answer" :icon="CopyDocument" label="复制回答" @click="copy(turn.answer)" />
              <IconButton :icon="Download" label="下载 Word" @click="assistant.word(turn.id).catch(showActionError)" />
            </div>
          </article>
        </div>
      </div>
      <div v-if="turns.length && overview && !ready" class="editor-wrap" role="status">
        {{ overview.configured ? '使用权限已暂停，未发送的内容仍保留在本页。' : '模型服务尚未配置。' }}
        <IconButton :icon="Refresh" label="刷新" :disabled="busy" @click="reloadModels" />
      </div>
      <div v-if="ready" class="editor-wrap">
        <div class="editor" @paste="paste">
          <div class="attachments" v-if="files.length || sendingFiles">
            <AttachmentCard v-for="file in files" :key="file.id" :file="file" :removable="!locked" @open="preview = file" @remove="detach(file)" />
            <span class="muted processing" v-if="sendingFiles" role="status">正在处理 {{ sendingFiles }}…</span>
          </div>
          <div v-if="failed.length" class="warning" role="alert">
            未上传 {{ failed.join('、') }} <IconButton :icon="Close" label="忽略失败的附件" @click="failed = []" />
          </div>
          <textarea ref="input" v-model="prompt" aria-label="问题" :rows="phone ? 1 : 2"
                    placeholder="输入问题"
                    maxlength="12000" :readonly="holding || busy" @keydown="key" />
          <div class="compose-tools">
            <input ref="picker" type="file" hidden multiple :accept="types" @change="choose" />
            <IconButton :icon="Paperclip" label="添加附件" :disabled="locked || files.length >= 3" @click="picker?.click()" />
            <ModelPicker v-if="showing && overview?.models.length" :models="overview.models" :model="model"
                         v-model:effort="effort" :disabled="locked" @select="select" @reload="reloadModels" />
            <div v-else-if="showing" class="unavailable" role="status">
              {{ overview?.catalogError ? '未能读取模型' : '暂无可用模型' }}
              <IconButton :icon="Refresh" label="刷新模型" :disabled="locked" @click="reloadModels" />
            </div>
            <span class="grow" />
            <el-button v-if="generating" circle class="stop" aria-label="停止" title="停止" :disabled="!runningId" :loading="stopping"
                       @click="stop"><span v-if="!stopping" class="square" /></el-button>
            <el-button v-else circle type="primary" :icon="ArrowUp" aria-label="发送" title="发送" :disabled="!canSend" @click="send" />
          </div>
        </div>
        <div v-if="!turns.length && !prompt && !files.length" class="suggestions">
          <button v-for="item in suggestions" :key="item.label" type="button" @click="suggest(item.prompt)">{{ item.label }}</button>
        </div>
        <p v-if="!phone" class="muted note">
          <span>对话闲置 {{ overview?.history_days }} 天后清理</span>
        </p>
      </div>
      <div v-if="dragging" class="drop-zone" @dragleave="dragging = false">松开添加文件</div>
    </div>
    <PreviewPane v-if="preview && !narrow" :file="preview" :overlay="false" @close="preview = undefined" />
  </section>
  <el-dialog v-if="narrow && preview" :model-value="true" title="文档预览" fullscreen class="document-overlay" :show-close="false" @close="preview = undefined">
    <PreviewPane :file="preview" overlay @close="preview = undefined" />
  </el-dialog>
  <el-drawer v-model="historyOpen" title="最近对话" :size="phone ? '85%' : 'min(380px, 100vw)'" :direction="phone ? 'ltr' : 'rtl'"
             class="history-drawer">
    <el-input v-model="keyword" class="history-search" :prefix-icon="Search" placeholder="搜索对话" aria-label="搜索对话"
              clearable @change="filters.search = keyword" />
    <div v-loading="busy || !!listing">
      <template v-if="overview?.drafts.length && !filters.search">
        <h3>未发送的附件</h3>
        <div v-for="file in overview.drafts" :key="file.id" class="history-row draft">
          <button type="button" :title="file.name" @click="restore(file)">添加 {{ file.name }}</button>
          <IconButton :icon="Delete" :label="'删除未发送附件 ' + file.name" @click="discard(file)" />
        </div>
        <el-divider />
      </template>
      <el-empty v-if="!busy && !listing && !chats.length" :description="filters.search ? '没有符合条件的对话' : '暂无对话'" />
      <div v-for="chat in chats" :key="chat.id" class="history-row" :class="{ current: current?.id === chat.id }">
        <button type="button" @click="go(chat)">
          {{ chat.title }}
          <small class="muted">{{ dayjs(chat.updated_at).format('M 月 D 日 HH:mm') }}</small>
        </button>
        <IconButton :icon="Delete" :label="'删除对话 ' + chat.title" @click="remove(chat)" />
      </div>
      <el-button v-if="more" :disabled="busy || !!listing" @click="history(true)">查看更多</el-button>
      <p v-if="phone && overview" class="muted">对话闲置 {{ overview.history_days }} 天后清理</p>
    </div>
  </el-drawer>
</template>

<style scoped>
.chat-card {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  grid-template-rows: minmax(0, 1fr);
  height: calc(100dvh - 76px - var(--lab-notice-h, 0px));
  min-height: 360px;
  background: var(--lab-bg-card);
  border-radius: var(--lab-radius-lg);
  box-shadow: var(--lab-shadow-card);
  overflow: hidden;
}
.split { grid-template-columns: minmax(0, 1fr) 46%; }
.split .chat { border-right: 1px solid var(--lab-border); }
.chat { position: relative; display: flex; flex-direction: column; min-width: 0; }
.chat-tools, .compose-tools, .who, .turn-tools, .suggestions, .note, .history-row, .attachments, .sources {
  display: flex;
  align-items: center;
  gap: 8px;
}
.chat-tools { padding: 14px 20px; }
.chat.empty {
  background: radial-gradient(ellipse 44% 28% at 42% 36%, color-mix(in srgb, var(--lab-spectrum-start) 7%, transparent), transparent),
    radial-gradient(ellipse 38% 32% at 61% 43%, color-mix(in srgb, var(--lab-spectrum-end) 7%, transparent), transparent);
}
.grow { flex: 1; }
.unavailable { display: flex; align-items: center; font-size: var(--lab-caption); }
.compose-tools > .el-button.is-circle { width: 36px; height: 36px; font-size: var(--lab-heading); }
/* Stop where send was, as a round button with a square (ChatGPT). */
.stop .square { display: block; width: 12px; height: 12px; border-radius: 2px; background: currentColor; }
.phone-title { margin: 0; font-size: var(--lab-heading); font-weight: 600; white-space: nowrap; }
.recent { margin: 12px 12px 0; border-top: 1px solid var(--lab-border); contain: inline-size; }
.recent h3 { font-weight: 500; padding-left: 8px; color: var(--lab-text-3); font-size: var(--lab-caption); }
.recent button {
  display: block;
  width: 100%;
  padding: 8px;
  background: transparent;
  border: none;
  border-radius: var(--lab-radius);
  text-align: left;
  color: var(--lab-text-2);
  font: inherit;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  cursor: pointer;
}
.recent button:hover { background: var(--lab-bg-hover); }
.recent button[aria-current="true"] { background: var(--lab-selected-bg); color: var(--lab-selected-fg); font-weight: 500; }
.suggestions button, .history-row button {
  background: transparent;
  color: var(--lab-text-2);
  padding: 8px 12px;
  border: 0;
  border-radius: var(--lab-radius);
  cursor: pointer;
  font: inherit;
}
.suggestions button:hover, .history-row:hover { color: var(--lab-selected-fg); background: var(--lab-selected-bg); }
.transcript { min-height: 0; overflow: auto; overscroll-behavior: contain; flex: 1; }
.empty .transcript { flex: none; overflow: visible; }
.empty { overflow: auto; }
.empty .intro { margin: 0 auto; text-align: center; padding: 24px 16px 28px; }
.empty:has(.model-button[aria-expanded="true"]) .intro { visibility: hidden; }
.editor:has(.model-button[aria-expanded="true"]) textarea::placeholder { color: transparent; }
.intro img { width: 64px; height: 64px; }
.intro h2 { font-size: var(--lab-display); margin: 10px 0 0; font-weight: 600; letter-spacing: -0.02em; }
.intro p { color: var(--lab-text-3); margin: 12px 0 20px; }
.empty .chat-tools { margin-bottom: auto; }
.empty::after { content: ''; flex: 0 0 10%; margin-top: auto; }
.messages, .editor-wrap { box-sizing: border-box; width: min(100%, 824px); margin: 0 auto; padding: 0 24px; }
.messages { padding-top: 24px; }
.messages article { margin-bottom: 36px; }
.question {
  width: fit-content;
  max-width: 84%;
  margin-left: auto;
  padding: 12px 16px;
  background: var(--lab-selected-bg);
  border-radius: var(--lab-radius-message);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  line-height: 1.7;
}
.who { margin: 24px 0 12px; font-weight: 600; font-size: var(--lab-caption); }
.who img { width: 24px; height: 24px; }
.turn-tools { margin-left: -8px; gap: 0; }
.pictures { display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0; }
.pictures button { max-width: 100%; padding: 0; background: none; border: 0; border-radius: var(--lab-radius); cursor: zoom-in; }
/* The height is fixed so that a picture still loading does not move the text. */
.pictures img { display: block; height: min(320px, 50vw); max-width: 100%; object-fit: contain; border-radius: var(--lab-radius); }
.editor-wrap { padding-bottom: 16px; }
.chat:not(.empty) .editor-wrap { max-height: 68%; overflow-y: auto; }
.editor .attachments { max-height: min(26dvh, 200px); overflow-y: auto; align-items: flex-start; }
.editor {
  background: var(--lab-bg-card);
  box-shadow: var(--lab-composer-shadow);
  border: 1px solid var(--lab-border);
  border-radius: var(--lab-radius-lg);
  padding: 16px;
  margin-top: 8px;
}
.editor:focus-within { border-color: var(--el-color-primary-light-5); box-shadow: var(--lab-composer-shadow), var(--lab-focus-ring); }
.editor textarea {
  box-sizing: border-box;
  resize: none;
  width: 100%;
  field-sizing: content;
  max-height: min(28dvh, 220px);
  min-height: 64px;
  line-height: 1.6;
  font-family: inherit;
  font-size: var(--lab-heading);
  color: var(--lab-text);
  background: transparent;
  border: 0;
  outline: none;
  padding: 4px;
}
.editor textarea::placeholder { color: var(--lab-text-3); }
.compose-tools :deep(.el-button.icon-only) { font-size: var(--lab-heading); }
.suggestions, .note, .attachments, .sources { flex-wrap: wrap; }
.suggestions, .note { margin: 20px auto 0; justify-content: center; }
.note { font-size: var(--lab-caption); margin-top: 12px; gap: 4px 16px; }
.suggestions button { font-size: var(--lab-caption); background: var(--lab-bg-subtle); padding: 8px 16px; }
.attachments { margin: 0 0 8px; }
.attachments.end { justify-content: flex-end; }
.processing, .warning, .sources { overflow-wrap: anywhere; }
.warning { color: var(--el-color-warning); }
.sources { font-size: var(--lab-caption); margin: 12px 0; }
.sources a { color: var(--lab-link); }
.history-search { margin-bottom: 12px; }
.history-row { border-radius: var(--lab-radius); margin-bottom: 4px; }
.history-row.current { background: var(--lab-selected-bg); }
.history-row > button:first-child { min-width: 0; flex: 1; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; text-align: left; }
.history-row.draft > button:first-child { white-space: normal; overflow-wrap: anywhere; }
.history-row small { display: block; margin-top: 4px; }
.drop-zone {
  position: absolute;
  inset: 8px;
  background: var(--lab-selected-bg);
  color: var(--lab-selected-fg);
  display: grid;
  place-items: center;
  border: 2px dashed var(--el-color-primary);
  border-radius: var(--lab-radius-lg);
}
/* A phone gets the whole screen above the tab bar, as a chat app: no grey frame, one bar on top, the greeting in the
   middle, the suggestions and a compact input at the bottom. */
@media (max-width: 768px) {
  .chat-card {
    height: calc(100dvh - 56px - env(safe-area-inset-bottom) - var(--lab-notice-h, 0px));
    min-height: 280px;
    border-radius: 0;
    box-shadow: none;
  }
  .chat-tools { padding: max(8px, env(safe-area-inset-top)) 8px 4px; gap: 4px; }
  .empty .chat-tools { margin-bottom: 0; }
  .empty .transcript { flex: 1; display: grid; place-items: center; }
  .empty::after { display: none; }
  .empty .intro { padding: 0 16px; }
  .intro img { width: 48px; height: 48px; }
  .intro h2 { margin-top: 12px; }
  .messages, .editor-wrap { padding: 8px 16px; }
  .messages article { margin-bottom: 28px; }
  .question { max-width: 85%; padding: 8px 14px; }
  .who { margin: 16px 0 8px; }
  .editor-wrap { display: flex; flex-direction: column; padding-bottom: 8px; }
  .editor { margin-top: 0; padding: 6px 6px 6px 14px; box-shadow: none; }
  .editor .attachments { max-height: clamp(92px, 18dvh, 168px); padding-top: 6px; }
  .editor .attachment { width: 100%; }
  .editor textarea { min-height: 28px; padding: 4px 0; } /* stays 16px: iOS zooms into a smaller field */
  .compose-tools { gap: 4px; }
  .compose-tools > .el-button.is-circle { width: 32px; height: 32px; }
  .suggestions {
    order: -1;
    flex-wrap: nowrap;
    justify-content: flex-start;
    gap: 8px;
    margin: 0 -16px 8px;
    padding: 0 16px;
    overflow-x: auto;
    scrollbar-width: none;
  }
  .suggestions button { flex: none; padding: 8px 14px; background: var(--lab-bg); }
}
</style>
<style>
.el-dialog.document-overlay { display: flex; padding: 0; }
.history-drawer > .el-drawer__header { margin-bottom: 8px; }
.document-overlay > .el-dialog__header { display: none; }
.document-overlay > .el-dialog__body { min-height: 0; flex: 1; padding: 0 0 env(safe-area-inset-bottom); }
</style>
