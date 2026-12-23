<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import IconButton from '@/components/IconButton.vue'
import { phone } from '@/layouts/phone'
import PreviewZoom from './PreviewZoom.vue'
import { Back, ChevronRight } from './icons'
import { holder, useGestures, type Spot } from './zoom'
import worker from 'pdfjs-dist/build/pdf.worker.min.mjs?worker&url'
import type { PDFDocumentLoadingTask } from 'pdfjs-dist'
import type { PDFViewer } from 'pdfjs-dist/web/pdf_viewer.mjs'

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
const box = ref<HTMLDivElement>(), sheet = ref<HTMLElement>()
const pages = ref(0), current = ref(1)
const loading = ref(true)
const scale = ref(1), fitted = ref(true)
let task: PDFDocumentLoadingTask | undefined, viewer: PDFViewer | undefined
const closed = new AbortController()
const hold = holder()

// The widest page as wide as the panel, with a narrow margin, and never larger than on paper.
function usual() {
  let widest = 0
  for (let i = 0; i < viewer!.pagesCount; i++) widest = Math.max(widest, viewer!.getPageView(i).width / viewer!.getPageView(i).scale)
  return Math.min(1, (box.value!.clientWidth - 24) / widest)
}
function zoom(factor: number, at?: Spot) {
  if (!viewer?.pagesCount) return
  const el = box.value!, spot = at ?? { x: el.clientWidth / 2, y: el.clientHeight / 2 }, line = el.getBoundingClientRect().top + spot.y
  const from = viewer.currentScale, to = Math.max(Math.min(.25, usual()), Math.min(5, scale.value * factor))
  // Kept here unrounded: the viewer works in whole percent, and two slow fingers would never get to the next one.
  scale.value = to
  fitted.value = false
  // Stretch what is there at once and draw it sharp when the hand rests.
  const page = [...el.querySelectorAll('.page')].find(p => p.getBoundingClientRect().bottom > line) ?? el.querySelector('.page:last-child')!
  void hold(el, page, spot, () => viewer!.updateScale({ scaleFactor: to / from, drawingDelay: 200 }))
}
function fit() {
  if (!viewer?.pagesCount || !box.value!.clientWidth) return
  const top = !box.value!.scrollTop
  fitted.value = true
  scale.value = viewer.currentScale = usual()
  if (top) box.value!.scrollTop = 0 // the viewer would leave out the margin above the first page
}
useGestures(box, {
  zoom,
  move: (x, y) => box.value!.scrollBy(x, y),
  double: at => { if (phone.value) fitted.value ? zoom(2, at) : fit() },
})
function turn(by: number) { viewer!.currentPageNumber = current.value + by }

let sized: ResizeObserver | undefined
onMounted(async () => {
  try {
    const pdf = await import('pdfjs-dist')
    Object.assign(globalThis, { pdfjsLib: pdf }) // where the viewer looks for its library
    const [{ EventBus, LinkTarget, PDFLinkService, PDFViewer }, look] = await Promise.all([import('pdfjs-dist/web/pdf_viewer.mjs'), import('pdfjs-dist/web/pdf_viewer.css?inline')])
    if (closed.signal.aborted) return
    // Its rules are written for a page of its own (.sidebar, .dialog, a dark :root): let them reach only this viewer.
    sheet.value!.textContent = '.pdf-scope {' + look.default.replaceAll(':root', '&') + '}'
    pdf.GlobalWorkerOptions.workerSrc = worker
    task = pdf.getDocument({ data: props.data, BinaryDataFactory: FontMaps, useWorkerFetch: false, useWasm: false, maxImageSize: 24000000 })
    const doc = await task.promise
    if (closed.signal.aborted) return
    const eventBus = new EventBus()
    const linkService = new PDFLinkService({ eventBus, externalLinkTarget: LinkTarget.BLANK })
    viewer = new PDFViewer({ container: box.value!, eventBus, linkService, removePageBorders: true, imageResourcesPath: 'data:,',
      annotationMode: pdf.AnnotationMode.ENABLE, annotationEditorMode: pdf.AnnotationEditorType.DISABLE,
      ...{ abortSignal: closed.signal } }) // missing from its types
    linkService.setViewer(viewer)
    eventBus.on('pagesinit', fit)
    eventBus.on('pagesloaded', () => { if (fitted.value) fit() }) // until then all pages count as wide as the first
    eventBus.on('pagechanging', (e: { pageNumber: number }) => { current.value = e.pageNumber })
    eventBus.on('pagerendered', (e: { pageNumber: number; error?: unknown }) => {
      if (e.pageNumber !== 1 || !loading.value) return
      if (e.error) return emit('error')
      loading.value = false
      const canvas = box.value!.querySelector('canvas')
      if (canvas) emit('cover', canvas)
    })
    viewer.setDocument(doc)
    linkService.setDocument(doc)
    pages.value = doc.numPages
    sized = new ResizeObserver(() => { if (fitted.value) fit(); else viewer!.update() })
    sized.observe(box.value!)
  } catch { if (!closed.signal.aborted) emit('error') }
})
onBeforeUnmount(() => {
  closed.abort()
  sized?.disconnect()
  viewer?.setDocument(null as never)
  void task?.destroy()
})
</script>

<template>
  <div class="pdf" :aria-busy="loading">
    <div class="page-area pdf-scope">
      <component :is="'style'" ref="sheet" />
      <div v-if="loading" role="status">正在渲染 PDF…</div>
      <div ref="box" class="view" tabindex="0"><div class="pdfViewer" /></div>
    </div>
    <nav aria-label="PDF 预览">
      <PreviewZoom :scale="scale" :fitted="fitted" @zoom="zoom" @fit="fit" />
      <div v-if="pages > 1" class="paging">
        <IconButton :icon="Back" label="上一页" :disabled="current < 2" @click="turn(-1)" />
        <span aria-live="polite">{{ current }} / {{ pages }}</span>
        <IconButton :icon="ChevronRight" label="下一页" :disabled="current === pages" @click="turn(1)" />
      </div>
    </nav>
  </div>
</template>

<style scoped>
.pdf { display: flex; flex-direction: column; min-height: 0; }
.page-area { color-scheme: light; position: relative; flex: 1; min-height: 0; background: var(--lab-bg); }
.view { position: absolute; inset: 0; overflow: auto; overflow-anchor: none; overscroll-behavior: contain; touch-action: pan-x pan-y; outline-offset: -2px; }
[role=status] { padding: 16px; text-align: center; }
/* Pages wider than the panel can be scrolled to both sides. */
.pdfViewer { width: max-content; min-width: 100%; padding-top: 12px; }
/* The library would load its icon from the site's root. */
.view :deep(.textAnnotation > img) { content: url('pdfjs-dist/web/images/annotation-note.svg'); }
.view :deep(.page) { box-shadow: 0 1px 4px rgb(0 0 0 / .16); }
nav, .paging { display: flex; justify-content: center; align-items: center; }
nav { flex-wrap: wrap; gap: 4px 12px; padding: 4px; }
.paging { gap: 6px; font-size: var(--lab-caption); font-variant-numeric: tabular-nums; }
</style>
