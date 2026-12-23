<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { checkWord } from './threadFiles'
import { paginate } from './wordPaging'
import ZoomBox from './ZoomBox.vue'

const props = defineProps<{ data: Uint8Array<ArrayBuffer> }>()
const emit = defineEmits<{ error: [] }>()
const host = ref<HTMLElement>()
const width = ref(0)
let closed = false

// The document chooses its own addresses and pictures: open only ordinary links, load nothing from elsewhere.
function tidy(pages: HTMLElement) {
  // Where the paper turns the library starts a page twice. Even an empty page of the author's holds a paragraph.
  for (const page of pages.querySelectorAll('section.docx')) if (!page.querySelector('article > *, ol')) page.remove()
  for (const link of pages.querySelectorAll('a')) {
    const to = link.getAttribute('href') ?? ''
    if (/^(?:https?:|mailto:)/i.test(to)) {
      link.target = '_blank'
      link.rel = 'noopener noreferrer'
    } else if (!/^#./.test(to)) link.removeAttribute('href')
  }
  for (const part of pages.querySelectorAll<HTMLElement>('[style]')) if (foreign(part.style.cssText)) part.removeAttribute('style')
  for (const picture of pages.querySelectorAll('img, image')) {
    for (const name of ['src', 'href']) if (!/^data:/i.test(picture.getAttribute(name) ?? 'data:')) picture.removeAttribute(name)
  }
}
// Colours and fonts of the document end up in its rules as they are. The browser reads them in a document that loads
// nothing, and what asks for an address is left out: this way an escaped one is found as well. Only beside a variable
// the browser leaves the escapes as they are.
const foreign = (css: string) => /(?:url|image-set|src)\((?!["']?data:)/i.test(
  css.replace(/\\(?:([\da-f]{1,6})\s?|(.))/gi, (_, code, mark) => code ? String.fromCodePoint(parseInt(code, 16)) : mark))
function harmless(rules: string) {
  const inert = document.implementation.createHTMLDocument(''), style = inert.createElement('style')
  style.textContent = rules
  inert.head.append(style)
  return [...style.sheet!.cssRules].map(rule => rule.cssText).filter(text => !foreign(text)).join('\n')
}
// The browser looks for the target of #a only outside the shadow tree.
function follow(event: MouseEvent) {
  const to = (event.composedPath()[0] as Element).closest('a')?.getAttribute('href')
  if (!to?.startsWith('#')) return
  event.preventDefault()
  host.value!.shadowRoot!.getElementById(to.slice(1))?.scrollIntoView({ block: 'start' })
}

onMounted(async () => {
  try {
    checkWord(props.data)
    const { parseAsync, renderDocument } = await import('docx-preview')
    if (closed) return
    const pages = document.createElement('div'), styles = document.createElement('style')
    const options = { ignoreFonts: true, renderAltChunks: false, useBase64URL: true, ignoreLastRenderedPageBreak: false }
    const file = await parseAsync(props.data, options)
    if (closed) return
    paginate(file)
    const nodes = await renderDocument(file, options)
    if (closed) return
    pages.append(...nodes.filter(node => node.nodeName !== 'STYLE'))
    styles.textContent = nodes.filter(node => node.nodeName === 'STYLE').map(node => harmless(node.textContent!)).join('\n')
    tidy(pages)
    const sheets = [...pages.querySelectorAll<HTMLElement>('section.docx')]
    const widest = Math.max(...sheets.map(sheet => sheet.style.width.endsWith('pt') ? parseFloat(sheet.style.width) * 96 / 72 : 794))
    if (!(widest > 0) || !sheets.length) throw Error()
    const own = document.createElement('style')
    own.textContent = ':host { all: initial; display: block } .docx-wrapper.docx-wrapper { background: none; padding: 0; gap: 12px }' +
      '.docx-wrapper.docx-wrapper > section.docx { margin: 0; box-shadow: 0 1px 4px rgb(0 0 0 / .16) }'
    host.value!.attachShadow({ mode: 'open' }).append(styles, own, pages)
    width.value = widest
  } catch { if (!closed) emit('error') }
})
onBeforeUnmount(() => { closed = true })
</script>

<template>
  <div class="word" :aria-busy="!width">
    <div v-if="!width" role="status">正在排版 Word…</div>
    <ZoomBox v-show="width" v-slot="{ scale }" :width="width || 794">
      <div class="sheet"><div ref="host" :style="{ zoom: scale }" @click="follow" /></div>
    </ZoomBox>
  </div>
</template>

<style scoped>
.word { display: flex; flex-direction: column; min-height: 0; }
.word > :last-child { flex: 1; }
[role=status] { padding: 16px; text-align: center; }
/* Whatever a document's own styles say, it cannot be drawn outside this box. */
.sheet { contain: layout paint; }
</style>
