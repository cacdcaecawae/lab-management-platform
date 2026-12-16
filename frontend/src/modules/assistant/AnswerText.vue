<script setup lang="ts">
import { h, type VNode } from 'vue'

defineProps<{ text: string }>()

// Deliberately render a small, inert subset. No HTML, embeds or remote images from model output.
const inline = (line: string) => line.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((piece, index) => {
  if (index % 2 === 0) return piece
  return piece.startsWith('*') ? h('strong', piece.slice(2, -2)) : h('code', piece.slice(1, -1))
})
function cells(line: string) {
  const result = ['']
  for (const token of line.trim().slice(1, -1).match(/\\[|\\]|[^\\|]+|./g) ?? []) {
    if (token === '|') result.push('')
    else result[result.length - 1] += token.startsWith('\\') && token.length === 2 ? token.slice(1) : token
  }
  return result
}

const blocks = (props: { value: string }) => {
  const lines = props.value.split(/\r?\n/)
  const nodes: VNode[] = []
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
    const fence = line.trimStart().match(/^(`{3,}|~{3,})/)?.[1]
    if (fence) {
      const begin = ++i
      while (i < lines.length) {
        const close = lines[i].trim()
        if (close.startsWith(fence) && /^(`+|~+)$/.test(close)) break
        i++
      }
      nodes.push(h('pre', lines.slice(begin, i).join('\n')))
    } else if (/^\|.*\|\s*$/.test(line) && /^\|[-: |]+\|\s*$/.test(lines[i + 1] ?? '')) {
      const row = (s: string, tag: string) => h('tr', cells(s).map(c => h(tag, inline(c.trim()))))
      const rows: VNode[] = []
      i++
      while (/^\|.*\|\s*$/.test(lines[i + 1] ?? '')) rows.push(row(lines[++i], 'td'))
      nodes.push(h('div', { class: 'table-scroll' }, h('table', [h('thead', [row(line, 'th')]), h('tbody', rows)])))
    } else if (/^#{1,6}\s/.test(line)) {
      nodes.push(h('h3', inline(line.replace(/^#+\s+/, ''))))
    } else if (line.trim()) {
      nodes.push(h('p', inline(line.replace(/^[-*] /, '• '))))
    }
  }
  return nodes
}
</script>

<template>
  <div class="answer"><component :is="blocks" :value="text" /></div>
</template>

<style scoped>
.answer { line-height: 1.8; overflow-wrap: anywhere; }
.answer :deep(p) { margin: 8px 0; white-space: pre-wrap; }
.answer :deep(h3) { margin: 16px 0 8px; font-size: var(--lab-heading); }
.answer :deep(pre), .answer :deep(code) { background: var(--lab-bg); font-family: var(--lab-mono); border-radius: var(--lab-radius); }
.answer :deep(pre) { overflow: auto; padding: 12px; }
.answer :deep(code) { padding: 0 4px; }
.answer :deep(.table-scroll) { max-width: 100%; overflow-x: auto; }
.answer :deep(table) { border-collapse: collapse; min-width: 50%; }
.answer :deep(th), .answer :deep(td) { text-align: left; border-bottom: 1px solid var(--lab-border); padding: 8px 12px; white-space: nowrap; }
.answer :deep(th) { background: var(--lab-bg-subtle); }
</style>
