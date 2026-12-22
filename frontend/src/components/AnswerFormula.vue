<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import katex from 'katex'
import 'katex/dist/katex.min.css'
import { CopyDocument } from '@element-plus/icons-vue'
import { copyText } from '@/utils/clipboard'
import IconButton from './IconButton.vue'

const props = defineProps<{ raw: string; block?: boolean }>()
const root = ref<HTMLElement>()
const tex = computed(() => {
  const n = props.raw.startsWith('$') && !props.raw.startsWith('$$') ? 1 : 2
  return props.raw.slice(n, -n).trim()
})
// Only a sum of plain text can safely wrap between terms. Keep equations intact.
const terms = computed(() => {
  if (props.block && /^\\boxed\s*\{\s*\\text\{[^\\{}]+\}(?:\s*(?:\\quad\s*)?\+\s*(?:\\quad\s*)?\\text\{[^\\{}]+\})+\s*\}$/.test(tex.value)) {
    return Array.from(tex.value.matchAll(/\\text\{([^{}]+)\}/g), m => m[1])
  }
})
function draw() {
  const node = root.value
  if (!node) return
  try {
    if (tex.value.length > 12000) throw Error()
    katex.render(tex.value, node, { displayMode: props.block, trust: false, throwOnError: true,
      maxSize: 16, maxExpand: 500, strict: 'ignore' })
  } catch { node.textContent = props.raw }
}
onMounted(draw)
watch(() => props.raw, draw, { flush: 'post' })
</script>

<template>
  <span v-if="!block" ref="root" class="inline-math" />
  <div v-else class="formula">
    <div v-if="terms" class="terms">
      <span v-for="(term, i) in terms" :key="i" class="term"><span v-if="i" class="plus">+</span>{{ term }}</span>
    </div>
    <div v-else ref="root" class="equation" tabindex="0" role="region" aria-label="公式" />
    <IconButton :icon="CopyDocument" label="复制 LaTeX" @click="copyText(raw)" />
  </div>
</template>

<style scoped>
/* Italic subscripts can extend slightly past their TeX box and trigger a desktop scrollbar. */
.inline-math { display: inline-block; box-sizing: border-box; max-width: 100%; padding-inline-end: .2em;
  overflow-x: auto; vertical-align: middle; }
.inline-math :deep(.katex) { font-size: 1.08em; }
.formula { position: relative; display: flex; align-items: flex-start; gap: 4px; margin: 12px 0; min-width: 0; padding: 6px; }
.equation, .terms { min-width: 0; flex: 1; }
.equation { overflow-x: auto; padding: 8px; white-space: pre-wrap; }
.equation :deep(.katex-display) { margin: 0; min-width: max-content; }
.formula:has(.terms) { border: 1px solid var(--lab-border); border-radius: var(--lab-radius-lg);
  background: linear-gradient(115deg, var(--el-color-primary-light-9), var(--lab-bg-subtle)); }
.terms { display: flex; flex-wrap: wrap; justify-content: center; gap: 12px; padding: 12px;
  font-weight: 500; font-size: var(--lab-heading); }
.term { display: flex; align-items: center; gap: 12px; max-width: 100%; }
.plus { color: var(--lab-link); font: 500 1.25em/1 var(--lab-mono); }
@media (max-width: 768px) {
  .terms { display: grid; justify-content: start; gap: 6px; padding: 8px; }
  .term { align-items: baseline; text-wrap: balance; }
  .term:first-child { padding-left: calc(.75em + 12px); padding-right: 28px; }
  .formula:has(.terms) :deep(.icon-button) { position: absolute; top: 4px; right: 4px; }
}
</style>
