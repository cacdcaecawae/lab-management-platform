<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, shallowRef } from 'vue'
import { ArrowLeft, Close, CopyDocument, Download, Refresh } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'
import { copyText } from '@/utils/clipboard'
import { formatSize } from '@/utils/format'
import { MAX_PDF_PREVIEW_BYTES } from '@/utils/preview'
import type { Computer } from './computer'
import type { Packet, ThreadFile } from './handoff'
import { fileKind, preview } from './threadFiles'
import FileCard from './FileCard.vue'
import PdfPages from './PdfPages.vue'

const props = defineProps<{ files: ThreadFile[]; send: Computer['send']; selection: string }>()
const shown = ref(false)
const panel = ref<HTMLElement>()
const file = shallowRef<ThreadFile>()
const changes = ref(false)
const diff = ref('')
const content = shallowRef<ReturnType<typeof preview>>()
const error = ref('')
const url = ref('')
const image = ref('')
const pdfBytes = shallowRef<Uint8Array<ArrayBuffer>>()
const size = ref(0)
const received = ref(0)
let opener: HTMLElement | null
let request = '', version = '', timer: number | undefined
let bytes: Uint8Array<ArrayBuffer> | undefined

function stop() {
  clearTimeout(timer)
  request = version = ''
  bytes = undefined
}
function clear() {
  stop()
  if (url.value) URL.revokeObjectURL(url.value)
  url.value = image.value = error.value = ''
  diff.value = ''
  content.value = undefined
  pdfBytes.value = undefined
  received.value = size.value = 0
}
onBeforeUnmount(clear)
function close() {
  clear()
  shown.value = false
  void nextTick(() => opener?.focus({ preventScroll: true }))
}
function fail(message = '电脑未能传回文件，请重试') {
  stop()
  error.value = message
}
function deadline() {
  clearTimeout(timer)
  timer = window.setTimeout(() => fail(), 30000)
}
function fetchBatch() {
  const id = request = crypto.randomUUID()
  deadline()
  void props.send({ kind: 'file', id, selection: props.selection, file: file.value!.id,
    change: changes.value ? file.value!.change!.id : undefined,
    offset: received.value, version }, () => request === id).catch(() => { if (id === request) fail() })
}
function open(item?: ThreadFile, compare = !!item?.change) {
  if (!shown.value) opener = document.activeElement as HTMLElement
  clear()
  shown.value = true
  file.value = item
  changes.value = compare
  void nextTick(() => panel.value?.focus({ preventScroll: true }))
  if (item) fetchBatch()
}

function display(data: Uint8Array<ArrayBuffer>) {
  const name = file.value!.name
  const kind = fileKind(name)
  const pdf = kind === 'PDF' && new TextDecoder().decode(data.subarray(0, 5)) === '%PDF-'
  const svg = /\.svg$/i.test(name)
  const type = pdf ? 'application/pdf' : kind === '图片' && !svg
    ? 'image/' + name.split('.').pop()!.toLowerCase().replace(/^jpg$/, 'jpeg') : 'application/octet-stream'
  url.value = URL.createObjectURL(new Blob([data], { type }))
  try {
    if (kind === 'PDF' && !pdf) throw Error()
    if (pdf) pdfBytes.value = data
    if (svg) {
      // An SVG opened in its own tab must never execute under the site's origin.
      const reader = new FileReader()
      const original = url.value
      reader.onload = () => { if (url.value === original) image.value = String(reader.result) }
      reader.onerror = () => { if (url.value === original) error.value = '无法预览图片，请下载原件' }
      reader.readAsDataURL(new Blob([data], { type: 'image/svg+xml' }))
    } else if (kind === '图片') image.value = url.value
    content.value = preview(name, data)
  } catch { error.value = '无法预览此文件，请下载原件' }
}

function receive(packet: Extract<Packet, { kind: 'file' | 'error' }>) {
  if (!request || request !== packet.request || props.selection !== packet.selection) return
  if (packet.kind === 'error') return fail(packet.note)
  const { total, offset, data, more } = packet
  if (!Number.isSafeInteger(total) || total < 0 || total > MAX_PDF_PREVIEW_BYTES ||
      offset !== received.value || typeof data !== 'string' || data.length > 64000 ||
      !packet.version || (bytes && (size.value !== total || version !== packet.version))) return fail()
  try {
    const part = atob(data)
    if (changes.value) {
      if (packet.version !== file.value?.change?.id || more || total > 24000 || !total || part.length !== total) return fail()
      diff.value = new TextDecoder('utf-8', { fatal: true }).decode(Uint8Array.from(part, c => c.charCodeAt(0)))
      return stop()
    }
    if ((!part.length && total) || offset + part.length > total || (more && offset + part.length >= total)) return fail()
    bytes ??= new Uint8Array(total)
    size.value = total
    version = packet.version
    for (let i = 0; i < part.length; i++) bytes[offset + i] = part.charCodeAt(i)
    received.value += part.length
    if (more) deadline()
    else if (received.value < total) fetchBatch()
    else {
      const complete = bytes
      stop()
      display(complete)
    }
  } catch { fail() }
}
defineExpose({ open, receive, shown })
</script>

<template>
  <aside v-if="shown" ref="panel" tabindex="-1" class="inspector" aria-label="文件预览" @keydown.esc.stop.prevent="close">
    <header>
      <IconButton v-if="file" :icon="ArrowLeft" label="文件列表" @click="open()" />
      <div class="title">
        <strong class="file-link" :title="file?.name">{{ file?.name.split('/').at(-1) || '本次对话的文件' }}</strong>
        <span v-if="url && file">{{ fileKind(file.name) === 'Word' ? 'Word 正文' : '电脑原件' }} · {{ formatSize(size) }}</span>
      </div>
      <IconButton v-if="content?.text" :icon="CopyDocument" label="复制预览内容" @click="copyText(content.text)" />
      <IconButton v-if="diff" :icon="CopyDocument" label="复制改动" @click="copyText(diff)" />
      <IconButton v-if="url" :icon="Download" label="下载原件" tag="a" :href="url" :download="file?.name.split('/').at(-1)" />
      <IconButton :icon="Close" label="关闭文件预览" @click="close" />
    </header>
    <nav v-if="file?.change" aria-label="查看文件">
      <el-radio-group size="small" :model-value="changes" @change="value => open(file, value === true)">
        <el-radio-button :value="true">本轮改动</el-radio-button>
        <el-radio-button :value="false">电脑原件</el-radio-button>
      </el-radio-group>
    </nav>
    <div v-if="!file" class="list">
      <FileCard v-for="item in files" :key="item.id" :file="item" @click="open(item)" />
    </div>
    <div v-else-if="error" class="message" role="status">
      {{ error }} <IconButton v-if="!url" :icon="Refresh" label="重新读取文件" @click="open(file, changes)" />
    </div>
    <div v-else-if="diff" class="diff" tabindex="0" role="region" aria-label="文件改动">
      <pre><span v-for="(line, i) in diff.split('\n')" :key="i" :class="{
        added: line.startsWith('+'), removed: line.startsWith('-'), hunk: line.startsWith('@@'),
      }">{{ line }}</span></pre>
    </div>
    <div v-else-if="!url" class="message" role="status">
      正在从电脑读取{{ size ? ' · ' + Math.round(100 * received / size) + '%' : '…' }}
    </div>
    <div v-else-if="content?.paragraphs" class="paper">
      <article>
        <template v-for="(p, i) in content.paragraphs" :key="i">
          <table v-if="p.rows"><tbody>
            <tr v-for="(row, j) in p.rows" :key="j"><td v-for="(cell, k) in row" :key="k">{{ cell }}</td></tr>
          </tbody></table>
          <p v-else :class="{ heading: p.heading }">{{ p.text }}</p>
        </template>
      </article>
    </div>
    <div v-else-if="content?.rows" class="sheet" tabindex="0">
      <table><tbody>
        <tr v-for="(row, i) in content.rows" :key="i">
          <th scope="row">{{ i + 1 }}</th><td v-for="(cell, j) in row" :key="j">{{ cell }}</td>
        </tr>
      </tbody></table>
    </div>
    <div v-else-if="content?.text !== undefined" class="source">
      <pre>{{ content.text }}</pre>
      <p v-if="content.truncated">仅显示前 128 KB，下载原件可查看全文。</p>
    </div>
    <PdfPages v-else-if="pdfBytes" :data="pdfBytes" @error="error = '无法预览 PDF，请下载原件'" />
    <div v-else class="image">
      <img v-if="image" :src="image" :alt="file.name" @error="error = '无法预览图片，请下载原件'" />
    </div>
  </aside>
</template>

<style scoped>
.inspector { display: flex; container-type: inline-size; flex-direction: column; min-height: 0; min-width: 0; outline: none;
  border-left: 1px solid var(--lab-border); background: var(--lab-bg-card); }
header { display: flex; align-items: center; gap: 4px; padding: 10px 12px; border-bottom: 1px solid var(--lab-border); }
.title { display: grid; flex: 1; min-width: 0; gap: 3px; margin-left: 4px; }
strong { max-height: 35dvh; overflow: auto; text-wrap: balance; word-break: break-all; }
.title span { color: var(--lab-text-3); font-size: var(--lab-caption); }
.inspector > div { flex: 1; overflow: auto; overscroll-behavior: contain; }
.list { display: flex; flex-direction: column; gap: 10px; padding: 16px; }
.message, .image { display: grid; place-content: center; justify-items: center; gap: 12px; padding: 16px; }
.paper { padding: 16px; background: var(--lab-bg); }
article { box-sizing: border-box; min-height: 100%; padding: 10%; line-height: 1.85; overflow-wrap: anywhere;
  background: var(--lab-bg-card); box-shadow: var(--lab-shadow-card); }
article p { white-space: pre-wrap; margin: 0 0 .8em; }
article p:first-child, .heading { font-weight: 600; font-size: var(--lab-heading); }
article p.heading:first-child { text-align: center; font-size: var(--el-font-size-large); margin-bottom: 1.4em; }
article table + p { margin-top: 1.2em; }
table { font-variant-numeric: tabular-nums; border-collapse: collapse; width: 100%; }
th, td { vertical-align: top; text-align: start; padding: 8px; border: 1px solid var(--lab-border); white-space: pre-wrap; }
th { color: var(--lab-text-3); font-weight: 400; position: sticky; left: 0; background: var(--lab-bg-subtle); }
.sheet td { min-width: 80px; }
.sheet tr:first-child td { background: var(--lab-bg-subtle); font-weight: 600; }
.source { padding: 16px; }
nav { text-align: center; padding: 10px; }
.diff pre { min-width: 100%; width: max-content; }
.diff span { display: block; padding: 0 12px; min-height: 1.7em; }
.added { background: var(--el-color-success-light-9); }
.removed { background: var(--el-color-danger-light-9); }
.hunk { color: var(--lab-selected-fg); background: var(--lab-selected-bg); }
pre { font: var(--lab-caption)/1.7 var(--lab-mono); margin: 0; tab-size: 4; }
.image img { max-width: 100%; max-height: 100%; object-fit: contain; }
@container (max-width: 480px) {
  header { flex-wrap: wrap; }
  .title:has(span) { display: contents; }
  .title span { flex: 1; }
  .title:has(span) strong { order: 1; width: 100%; padding-inline: 6px; }
}
@media (max-width: 768px) {
  .inspector { border-left: none; padding-bottom: env(safe-area-inset-bottom); }
  .paper { padding: 10px; }
  article { padding: 8%; }
}
</style>
