<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { ArrowLeft, ArrowRight } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'
import PreviewZoom from './PreviewZoom.vue'
import worker from 'pdfjs-dist/build/pdf.worker.min.mjs?worker&url'
import type { PDFDocumentLoadingTask, PDFDocumentProxy } from 'pdfjs-dist'

// A Chinese PDF may name a standard encoding instead of embedding its font (reportlab does). Without these its text is blank.
const maps = import.meta.glob<string>('/node_modules/pdfjs-dist/cmaps/{Adobe-GB1-UCS2,GB*,UniGB*}.bcmap',
  { query: '?url&no-inline', import: 'default', eager: true })
class FontMaps {
  async fetch({ filename }: { filename: string }) {
    const url = maps['/node_modules/pdfjs-dist/cmaps/' + filename]
    const reply = url ? await fetch(url) : undefined
    if (!reply?.ok) throw Error(filename)
    return new Uint8Array(await reply.arrayBuffer())
  }
}

const props = defineProps<{ data: Uint8Array<ArrayBuffer> }>()
const emit = defineEmits<{ error: []; cover: [canvas: HTMLCanvasElement] }>()
const zoom = ref(100)
const canvas = ref<HTMLCanvasElement>()
const pages = ref(0)
const current = ref(0)
const loading = ref(true)
let task: PDFDocumentLoadingTask | undefined, doc: PDFDocumentProxy | undefined
let closed = false

async function show(n: number) {
  if (!doc) return
  loading.value = true
  try {
    const page = await doc.getPage(n)
    if (closed) return
    const { width, height } = page.getViewport({ scale: 1 })
    const scale = Math.min(1600 / width, 2200 / height)
    if (!Number.isFinite(scale) || scale <= 0) throw Error()
    const viewport = page.getViewport({ scale })
    const target = canvas.value!
    target.width = Math.ceil(viewport.width)
    target.height = Math.ceil(viewport.height)
    await page.render({ canvas: target, viewport }).promise
    page.cleanup()
    if (closed) return
    if (n === 1 && !current.value) emit('cover', target)
    current.value = n
    target.parentElement!.scrollTop = 0
    target.parentElement!.scrollLeft = 0
  } catch { if (!closed) emit('error') }
  finally { loading.value = false }
}

onMounted(async () => {
  try {
    const pdf = await import('pdfjs-dist')
    if (closed) return
    pdf.GlobalWorkerOptions.workerSrc = worker
    task = pdf.getDocument({ data: props.data, BinaryDataFactory: FontMaps, useWorkerFetch: false, useWasm: false, maxImageSize: 24000000 })
    doc = await task.promise
    pages.value = doc.numPages
    await show(1)
  } catch { if (!closed) emit('error') }
})
onBeforeUnmount(() => {
  closed = true
  void task?.destroy()
})
</script>

<template>
  <div class="pdf" :aria-busy="loading">
    <div class="page">
      <div v-if="loading" role="status">正在渲染 PDF…</div>
      <canvas v-show="!loading" ref="canvas" :style="{ width: zoom + '%' }" :aria-label="'第 ' + current + ' 页'" />
    </div>
    <nav v-if="current" aria-label="PDF 预览">
      <PreviewZoom v-model="zoom" />
      <div v-if="pages > 1" class="paging">
        <IconButton :icon="ArrowLeft" label="上一页" :disabled="loading || current < 2" @click="show(current - 1)" />
        <span aria-live="polite">{{ current }} / {{ pages }}</span>
        <IconButton :icon="ArrowRight" label="下一页" :disabled="loading || current === pages" @click="show(current + 1)" />
      </div>
    </nav>
  </div>
</template>

<style scoped>
.pdf { display: flex; flex-direction: column; }
.page { flex: 1; overflow: auto; background: var(--lab-bg); padding: 12px; text-align: center; }
canvas { display: block; margin: auto; box-shadow: var(--lab-shadow-card); }
nav, .paging { display: flex; justify-content: center; align-items: center; }
nav { flex-wrap: wrap; gap: 4px 12px; padding: 4px; }
.paging { gap: 6px; font-size: var(--lab-caption); font-variant-numeric: tabular-nums; }
</style>
