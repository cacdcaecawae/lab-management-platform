<script setup lang="ts">
import { computed, onBeforeUnmount, ref, useTemplateRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ArrowLeft, ChatLineSquare, Download, Files, Folder } from '@element-plus/icons-vue'
import { ApiError } from '@/api/client'
import type { WeeklyReport } from '@/api/types'
import { formatSize, formatTime } from '@/utils/format'
import { errorMessage, showError } from '@/utils/errors'
import { useAuthStore } from '@/stores/auth'
import { useUnsavedGuard } from '@/composables/useUnsavedGuard'
import { closeTab, moveTab } from '@/layouts/nav'
import AttachmentList from '@/components/AttachmentList.vue'
import IconButton from '@/components/IconButton.vue'
import PageHeader from '@/components/PageHeader.vue'
import PageOutline from '../components/PageOutline.vue'
import PersonMark from '../components/PersonMark.vue'
import ReplaceButton from '../components/ReplaceButton.vue'
import ReportLinks from '../components/ReportLinks.vue'
import ReportStatus from '../components/ReportStatus.vue'
import { reportsApi } from '../api'
import { dayLabel, isLate, saturday, shownAt, shownLists } from '../week'

// One report: the slides one below the other, the comments and the package beside them.
const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const report = ref<WeeklyReport | null>(null)
const loadError = ref('')
const loading = ref(false)
const pack = computed(() => report.value?.package)
const mine = computed(() => report.value?.owner.id === auth.user?.id)
const slides = computed(() => pack.value?.preview === 'ready' ? Array.from({ length: pack.value.pages }, (_, i) => reportsApi.pageUrl(pack.value!.id, i + 1)) : [])

let timer = 0
let turn = 0
function show(found: WeeklyReport) {
  if (turn < 0 || Number(route.params.id) !== found.id) return
  turn++ // A preview request sent before a replacement or a comment no longer describes this report.
  clearTimeout(timer)
  report.value = found
  if (found.package?.preview === 'waiting') timer = window.setTimeout(() => load(found.id), 3000)
}
async function load(id: number) {
  if (turn < 0) return
  const request = ++turn
  clearTimeout(timer)
  loading.value = report.value?.id !== id
  try {
    const found = await reportsApi.get(id)
    if (request !== turn) return
    show(found)
    loadError.value = ''
  } catch (e) {
    if (request !== turn || Number(route.params.id) !== id) return
    if (report.value?.id === id) timer = window.setTimeout(() => load(id), 3000) // the page and a comment being written stay
    else loadError.value = errorMessage(e)
  } finally {
    if (Number(route.params.id) === id) loading.value = false
  }
}
watch(() => route.params.id, (id) => { if (id) void load(Number(id)) }, { immediate: true })
onBeforeUnmount(() => { turn = -1; clearTimeout(timer) })

const comment = ref('')
const { ask } = useUnsavedGuard({}, () => !!comment.value.trim(), () => !!comment.value.trim())
async function leaving() {
  if (!await ask()) return false
  comment.value = '' // asked once
  return true
}

// The advisor goes through the list this report was opened from without returning to it, all in one tab.
const id = Number(route.params.id) // another report is another page instance
const list = shownLists.value.find((l) => l.some((r) => r.id === id)) ?? []
const place = list.findIndex((r) => r.id === id)
const previous = list[place - 1]
const next = place < 0 ? undefined : list[place + 1]
const nextWords = computed(() => next && (next.owner.id === report.value?.owner.id ? `下一份 ${dayLabel(saturday(next.week_start))}` : `下一位 ${next.owner.name}`))
const day = computed(() => report.value ? dayLabel(saturday(report.value.week_start)) : '')
const back = computed(() => ({ name: 'reports', query: place >= 0 ? shownAt.value : auth.isAdvisor && report.value ? { week: report.value.week_start } : {} }))
async function go(to: { id: number }) {
  if (!await leaving()) return false
  const there = router.resolve({ name: 'report-edit', params: { id: to.id } })
  moveTab(route.path, there.path)
  await router.replace(there)
  document.querySelector('.reader')?.scrollIntoView()
  return true
}

function replaced(r: WeeklyReport) {
  ElMessage.warning(`${r.owner.name}刚替换了压缩包`)
  void load(r.id)
}
// Read is what the advisor has been through: the last slide came into view, a download, a comment, or on to the next.
let reading: Promise<void> | undefined
function markRead() {
  const r = report.value
  if (!r || !auth.isAdvisor || mine.value || r.status !== 'submitted') return reading // maybe still on its way
  r.status = 'reviewed'
  return (reading = reportsApi.markRead(r.id, r.package?.id ?? null).then(() => {}, (e) => {
    r.status = 'submitted'
    if (e instanceof ApiError && e.status === 409) replaced(r)
  }))
}
const end = useTemplateRef<HTMLElement>('end')
const seen = new IntersectionObserver(([entry]) => { if (entry?.isIntersecting) void markRead() })
watch(end, (now, before) => { if (before) seen.unobserve(before); if (now) seen.observe(now) }, { flush: 'post' })
onBeforeUnmount(() => seen.disconnect())
async function goNext() {
  if (next && await go(next)) void markRead()
}
async function finish() {
  if (!await leaving()) return
  const from = route.path
  await markRead() // the page it leads to counts the unread ones
  if (!await router.push(back.value)) closeTab(from)
}

const folders = computed(() => {
  const found = new Map<string, { name: string; size: number }[]>()
  const all = pack.value?.files ?? []
  const own = all[0]?.name.split('/')[0] + '/' // the package's own folder, when everything is in it
  const cut = all.every((f) => f.name.startsWith(own)) ? own.length : 0
  for (const f of all) {
    const parts = f.name.slice(cut).split('/')
    const folder = parts.length > 1 ? parts[0]! : ''
    found.set(folder, [...(found.get(folder) ?? []), { name: parts.slice(folder ? 1 : 0).join('/') || f.name, size: f.size }])
  }
  return [...found].sort(([a], [b]) => Number(!a) - Number(!b) || a.localeCompare(b))
})

const sending = ref(false)
async function send() {
  if (!report.value || sending.value) return
  if (!comment.value.trim()) return void ElMessage.error('请写评语')
  sending.value = true
  try {
    const seen = pack.value?.id ?? null
    show(await reportsApi.feedback(report.value.id, comment.value.trim(), seen))
    comment.value = ''
    ElMessage.success('评语已发送')
    if ((pack.value?.id ?? null) !== seen) replaced(report.value)
  } catch (e) {
    showError(e)
  } finally {
    sending.value = false
  }
}
const TEXTS = [['goals', '本周目标'], ['done', '完成工作'], ['findings', '主要发现与证据'], ['next_plan', '下周计划']] as const
</script>

<template>
  <el-result v-if="loadError" icon="warning" :title="loadError">
    <template #extra><el-button @click="router.push({ name: 'reports' })">返回周报</el-button></template>
  </el-result>
  <div v-else class="reader">
    <el-card v-loading="loading" class="card main">
      <template #header>
        <PageHeader :back="back" :title="!report ? '' : mine ? `${day}周报` : `${report.owner.name} · ${day}`">
          <template v-if="report" #tags><el-tag v-if="isLate(report)" class="status-tag" type="warning" disable-transitions>迟交</el-tag><ReportStatus :report="report" /></template>
          <template v-if="auth.isAdvisor && place >= 0">
            <IconButton class="step" :icon="ArrowLeft" label="上一份" :disabled="!previous" @click="previous && go(previous)" />
            <span class="step place">{{ place + 1 }} / {{ list.length }}</span>
            <el-button v-if="next" class="step" @click="goNext">{{ nextWords }}</el-button>
          </template>
          <template v-if="pack?.available">
            <el-button v-if="pack.ppt" :icon="Download" tag="a" :href="reportsApi.packageUrl(pack.id, 'ppt')" @click="markRead">PPT</el-button>
            <el-button :icon="Download" tag="a" :href="reportsApi.packageUrl(pack.id, 'package')" @click="markRead">压缩包</el-button>
          </template>
          <ReplaceButton v-if="mine && report" :week="report.week_start" @saved="show" />
        </PageHeader>
      </template>

      <div v-if="slides.length" class="slides">
        <figure v-for="(url, i) in slides" :key="url">
          <el-image :src="url" :alt="`第 ${i + 1} 页`" :preview-src-list="slides" :initial-index="i" :infinite="false" loading="lazy" preview-teleported hide-on-click-modal @switch="(n) => { if (n === slides.length - 1) markRead() }" />
          <figcaption>{{ i + 1 }} / {{ slides.length }}</figcaption>
        </figure>
      </div>
      <PageOutline v-else-if="pack?.preview === 'waiting'" busy class="waiting" />
      <el-empty v-else-if="pack" :description="pack.preview === 'none' ? '压缩包里没有 PPT' : '这份 PPT 无法预览'" />
      <template v-else-if="report">
        <section v-for="[key, label] in TEXTS" v-show="report[key]" :key="key" class="text"><h3>{{ label }}</h3><pre class="pre">{{ report[key] }}</pre></section>
        <ReportLinks :report="report" />
        <AttachmentList v-if="report.files.length" :attachments="report.files" :with-kinds="false" :can-delete="() => false" :remove="async () => {}" />
      </template>
      <div v-if="report && slides.length" ref="end" :key="report.id" />
    </el-card>

    <aside v-if="report">
      <el-card v-if="auth.isAdvisor && !mine || report.feedback.length" class="card said-card">
        <template #header><span class="title"><el-icon class="usage-icon small" aria-hidden="true"><ChatLineSquare /></el-icon>评语</span></template>
        <template v-if="auth.isAdvisor && !mine">
          <el-input v-model="comment" type="textarea" :autosize="{ minRows: 3, maxRows: 10 }" aria-label="评语" placeholder="写评语" :readonly="sending" />
          <div class="send">
            <el-button type="primary" :loading="sending" @click="send">发送</el-button>
          </div>
        </template>
        <div v-for="f in report.feedback" :key="f.id" class="said">
          <div class="who"><PersonMark :person="f.author" :size="28" /><strong>{{ f.author.name }}</strong><span>{{ formatTime(f.created_at).slice(5) }}</span></div>
          <pre class="pre">{{ f.content || '已阅' }}</pre>
        </div>
      </el-card>

      <el-card v-if="pack" class="card pack-card">
        <template #header><span class="title"><el-icon class="usage-icon small" aria-hidden="true"><Files /></el-icon>压缩包</span></template>
        <div class="file"><strong>{{ pack.name }}</strong><span class="muted">{{ formatTime(report.submitted_at).slice(5) }} 提交</span><span class="muted">{{ formatSize(pack.size) }} · {{ pack.available ? `保留到 ${dayLabel(pack.kept_until)}` : `已于 ${dayLabel(pack.kept_until)} 删除` }}</span></div>
        <div v-for="note in pack.notes" :key="note" class="warn">{{ note }}</div>
        <details v-for="[folder, files] in folders" :key="folder" :open="!folder">
          <summary v-if="folder"><el-icon><Folder /></el-icon>{{ folder }}<span class="muted">{{ files.length }}</span></summary>
          <summary v-else class="loose" />
          <ul><li v-for="f in files" :key="f.name"><span>{{ f.name }}</span><span class="muted">{{ formatSize(f.size) }}</span></li></ul>
        </details>
      </el-card>
    </aside>

    <div v-if="report && auth.isAdvisor && !mine" class="next">
      <el-button v-if="next" type="primary" size="large" @click="goNext">{{ nextWords }}</el-button>
      <el-button v-else type="primary" size="large" @click="finish">看完了，返回</el-button>
    </div>
  </div>
</template>

<style scoped>
.reader {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 320px;
  grid-template-rows: auto 1fr;
  align-items: start;
  gap: 16px;
}
aside {
  position: sticky;
  top: 52px; /* below the top bar */
  min-width: 0;
  grid-row: 1 / span 2;
  grid-column: 2;
}
.title {
  display: flex;
  align-items: center;
  gap: 8px;
}
.usage-icon {
  --usage-color: var(--lab-mod-reporting);
}
.place {
  align-self: center;
  color: var(--lab-text-3);
  font-size: var(--lab-caption);
  font-variant-numeric: tabular-nums;
}
.slides {
  display: flex;
  max-width: 1120px;
  flex-direction: column;
  gap: 16px;
  margin: 0 auto;
}
figure {
  margin: 0;
}
.slides .el-image {
  display: block;
  aspect-ratio: 16 / 9;
  overflow: hidden;
  border-radius: var(--lab-radius-inner);
  background: var(--lab-bg-subtle);
  box-shadow: 0 0 0 1px var(--lab-border);
}
figcaption {
  margin-top: 6px;
  color: var(--lab-text-3);
  font-size: var(--lab-caption);
  text-align: center;
}
.next {
  margin: 8px 0;
  text-align: center;
}
.waiting {
  max-width: 1120px;
  aspect-ratio: 400 / 208;
  margin: 0 auto;
  border-radius: var(--lab-radius-inner);
}
.text h3 {
  margin: 20px 0 8px;
  font-size: var(--lab-heading);
}
.said:not(:first-child) {
  margin-top: 20px;
}
.who {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 4px;
  color: var(--lab-text-3);
  font-size: var(--lab-caption);
}
.who strong {
  color: var(--lab-text);
  font-size: var(--el-font-size-base);
  font-weight: 600;
}
.send {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}
.file {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin-bottom: 12px;
  overflow-wrap: anywhere;
}
.file strong {
  font-weight: 600;
}
.file .muted,
details {
  font-size: var(--lab-caption);
}
.warn {
  margin-bottom: 12px;
  color: var(--el-color-warning);
}
summary {
  display: flex;
  min-height: 32px;
  align-items: center;
  gap: 8px;
  border-radius: 8px;
  cursor: pointer;
}
summary.loose {
  display: none;
}
summary .el-icon {
  color: var(--lab-mod-reporting);
  font-size: var(--lab-heading);
}
summary .muted {
  margin-left: auto;
}
ul {
  margin: 0;
  padding: 0 0 8px 24px;
  list-style: none;
}
details[open]:has(.loose) ul {
  padding-left: 0;
}
li {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 4px 0;
}
li span:first-child {
  overflow-wrap: anywhere;
}
li .muted {
  flex: none;
}
@media (max-width: 1100px) {
  .reader {
    grid-template-columns: minmax(0, 1fr);
  }
  /* read, comment, on to the next; the package's list last */
  aside {
    display: contents;
  }
  aside .card {
    margin: 0;
  }
  .next {
    order: 1;
  }
  .pack-card {
    order: 2;
  }
}
@media (max-width: 768px) {
  /* the button below the last slide does it */
  :deep(.step) {
    display: none;
  }
  .slides {
    gap: 12px;
  }
  .slides .el-image {
    border-radius: 8px;
  }
}
</style>
