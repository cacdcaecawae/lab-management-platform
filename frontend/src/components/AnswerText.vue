<script setup lang="ts">
import { h, type VNode } from 'vue'
import { CopyDocument } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'
import { copyText } from '@/utils/clipboard'
import { highlight } from '@/utils/highlight'

defineProps<{ text: string; live?: boolean }>()

// Deliberately render a small, inert subset. No HTML, embeds or remote images from model output.
const inline = (line: string) => line.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((piece, index) => {
  if (index % 2 === 0) return piece
  return piece.startsWith('*') ? h('strong', piece.slice(2, -2)) : h('code', piece.slice(1, -1))
})
// The line the model is still writing: close its open ** or ` and drop a half-typed marker, so `为 **52` shows
// bold 52 instead of the raw stars. Finished answers render as written.
function settle(line: string) {
  const done = [...line.matchAll(/\*\*[^*]+\*\*|`[^`]+`/g)].at(-1)
  const cut = done ? done.index + done[0].length : 0
  const tail = line.slice(cut).replace(/[*`]+$/, '')
  const open = tail.match(/\*\*|`/)
  if (!open) return line.slice(0, cut) + tail
  const inner = tail.slice(open.index! + open[0].length)
  return line.slice(0, cut) + tail.slice(0, open.index) + (inner ? open[0] + inner + open[0] : '')
}
function cells(line: string) {
  const result = ['']
  for (const token of line.trim().slice(1, -1).match(/\\[|\\]|[^\\|]+|./g) ?? []) {
    if (token === '|') result.push('')
    else result[result.length - 1] += token.startsWith('\\') && token.length === 2 ? token.slice(1) : token
  }
  return result
}
const code = (language: string, text: string) => h('div', { class: 'code-block' }, [
  h('div', { class: 'code-head' }, [
    h('span', language),
    h(IconButton, { icon: CopyDocument, label: '复制代码', onClick: () => copyText(text) }),
  ]),
  h('pre', highlight(text, language).map(token => token.kind ? h('span', { class: token.kind }, token.text) : token.text)),
])

const blocks = (props: { value: string; live?: boolean }) => {
  const lines = props.value.split(/\r?\n/)
  const nodes: VNode[] = []
  for (let i = 0; i < lines.length; i++) {
    let line = lines[i]
    const fence = line.trimStart().match(/^(`{3,}|~{3,})(.*)/)
    if (fence) {
      const begin = ++i
      while (i < lines.length) {
        const close = lines[i].trim()
        if (close.startsWith(fence[1]) && /^(`+|~+)$/.test(close)) break
        i++
      }
      nodes.push(code(fence[2].trim().split(/\s/)[0], lines.slice(begin, i).join('\n')))
    } else if (/^\|.*\|\s*$/.test(line) && /^\|[-: |]+\|\s*$/.test(lines[i + 1] ?? '')) {
      const row = (s: string, tag: string) => h('tr', cells(s).map(c => h(tag, inline(c.trim()))))
      const rows: VNode[] = []
      i++
      while (/^\|.*\|\s*$/.test(lines[i + 1] ?? '')) rows.push(row(lines[++i], 'td'))
      nodes.push(h('div', { class: 'table-scroll' }, h('table', [h('thead', [row(line, 'th')]), h('tbody', rows)])))
    } else if (props.live && line.startsWith('|') && lines.slice(i).every(l => l.startsWith('|'))) {
      break // a table header or row still arriving
    } else {
      if (props.live && i === lines.length - 1) line = settle(line)
      if (/^#{1,6}\s/.test(line)) nodes.push(h('h3', inline(line.replace(/^#+\s+/, ''))))
      else if (line.trim()) nodes.push(h('p', inline(line.replace(/^[-*] /, '• '))))
    }
  }
  return nodes
}
</script>

<template>
  <div class="answer"><component :is="blocks" :value="text" :live="live" /></div>
</template>

<style scoped>
.answer { line-height: 1.8; overflow-wrap: anywhere; }
.answer :deep(p) { margin: 8px 0; white-space: pre-wrap; }
.answer :deep(h3) { margin: 16px 0 8px; font-size: var(--lab-heading); }
.answer :deep(pre), .answer :deep(code), .answer :deep(.code-block) { background: var(--lab-bg); font-family: var(--lab-mono); border-radius: var(--lab-radius); }
.answer :deep(pre) { overflow: auto; padding: 12px; }
.answer :deep(code) { padding: 0 4px; }
.answer :deep(.code-block) { margin: 8px 0; }
.answer :deep(.code-block pre) { margin: 0; padding-top: 0; }
.answer :deep(.code-head) { display: flex; align-items: center; justify-content: space-between; padding: 4px 4px 0 12px; font-family: var(--lab-font); font-size: var(--lab-caption); color: var(--lab-text-3); }
/* Each colour keeps at least 4.5:1 on the code background (--lab-bg). */
.answer :deep(.code-block .comment) { color: var(--lab-text-3); font-style: italic; }
.answer :deep(.code-block .string) { color: var(--el-color-success); }
.answer :deep(.code-block .number) { color: var(--el-color-warning); }
.answer :deep(.code-block .keyword) { color: var(--lab-reasoning); }
.answer :deep(.table-scroll) { max-width: 100%; overflow-x: auto; }
.answer :deep(table) { border-collapse: collapse; min-width: 50%; }
.answer :deep(th), .answer :deep(td) { text-align: left; border-bottom: 1px solid var(--lab-border); padding: 8px 12px; white-space: nowrap; }
.answer :deep(th) { background: var(--lab-bg-subtle); }
</style>
