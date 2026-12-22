<script setup lang="ts">
import { computed, reactive } from 'vue'
import { ArrowRight, Document } from '@element-plus/icons-vue'
import AnswerText from '@/components/AnswerText.vue'
import { formatTime } from '@/utils/format'
import { parseDelimitedRows } from '@/utils/preview'
import FileCard from './FileCard.vue'
import type { ThreadFile, Turn } from './handoff'

const props = defineProps<{ turns: Turn[]; live?: boolean }>()
defineEmits<{ preview: [file: ThreadFile] }>()
type Block = Turn['items'][number] & { steps?: string[]; rows?: string[][]; file?: string }
const expanded = reactive(new Set<string>())

// Avoid building thousands of table cells for collapsed files on each streamed update.
function toggle(key: string, event: Event) {
  if ((event.currentTarget as HTMLDetailsElement).open) expanded.add(key)
  else expanded.delete(key)
}

function csvRows(text: string) {
  // Strip only an explicit addition hunk. Leading plus signs can be part of the data.
  const csv = text.replace(/^\uFEFF/, '')
  const hunk = /^(?:--- [^\n]*\n)?(?:\+\+\+ [^\n]*\n)?@@ -0,0 \+1(?:,\d+)? @@[^\n]*\n/
  const rows = parseDelimitedRows(hunk.test(csv) ? csv.replace(hunk, '').replace(/^\+/gm, '') : csv, ',')
  // Outside the usual preview dimensions, preserve all content as text.
  if (rows.length && rows.length <= 200 && rows.every(row => row.length <= 20)) return rows
}

// As claude-multi: 过程：3 个操作（执行命令 2、文件变更 1）. A step reads "kind" or "kind · file".
function stepsLabel(steps: string[]) {
  const kinds = new Map<string, number>()
  for (const kind of steps.map(step => step.split(' · ')[0]!)) kinds.set(kind, (kinds.get(kind) ?? 0) + 1)
  return `过程：${steps.length} 个操作（${[...kinds].map(([kind, n]) => kind + ' ' + n).join('、')}）`
}

const timeline = computed(() => props.turns.map(turn => {
  const blocks: Block[] = []
  for (const item of turn.items) {
    if (item.role === 'step') {
      const previous = blocks.at(-1)?.steps
      if (previous) previous.push(item.text)
      else blocks.push({ ...item, steps: [item.text] })
    } else if (item.role === 'csv') {
      const file = turn.id + '/' + blocks.length
      blocks.push({ ...item, file, rows: expanded.has(file) ? csvRows(item.text) : undefined })
    } else blocks.push(item)
  }
  const date = new Date(turn.at)
  const time = turn.at && Number.isFinite(date.getTime()) ? formatTime(date.toISOString()) : ''
  return { id: turn.id, time, blocks, files: turn.files }
}).filter(turn => turn.blocks.length))
</script>

<template>
  <article v-for="(turn, index) in timeline" :key="turn.id" class="turn">
    <div v-if="turn.time && turn.time.slice(0, 10) !== timeline[index - 1]?.time.slice(0, 10)" class="date">
      本机历史 · {{ turn.time }}
    </div>
    <template v-for="(block, i) in turn.blocks" :key="i">
      <p v-if="block.role === 'user'" class="question" dir="auto">{{ block.text }}</p>
      <template v-else>
        <strong v-if="i === 0 || turn.blocks[i - 1].role === 'user'" class="author">
          <img src="@/assets/phase-codex.svg" alt="" width="16" height="16" />Codex
        </strong>
        <details v-if="block.steps" class="steps">
          <summary><ArrowRight aria-hidden="true" />{{ stepsLabel(block.steps) }}</summary>
          <ol><li v-for="(step, j) in block.steps" :key="j">{{ step }}</li></ol>
        </details>
        <details v-else-if="block.file" class="report" @toggle="toggle(block.file, $event)">
          <summary>
            <span class="file-icon"><Document aria-hidden="true" /></span>
            <span class="file-link">
              <strong>{{ block.name || 'CSV' }}</strong>
              <span>{{ block.rows ? '生成时 · ' + block.rows.length + ' 行' : '查看生成时的内容' }}</span>
            </span>
            <ArrowRight aria-hidden="true" />
          </summary>
          <div v-if="block.rows" class="sheet" tabindex="0" role="region" :aria-label="block.name || 'CSV'">
            <table>
              <tbody>
                <tr v-for="(row, j) in block.rows" :key="j">
                  <td v-for="(cell, k) in row" :key="k">{{ cell }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <pre v-else-if="expanded.has(block.file)">{{ block.text }}</pre>
        </details>
        <AnswerText v-else-if="block.role === 'assistant'" dir="auto" :text="block.text"
          :live="live && index === timeline.length - 1 && i === turn.blocks.length - 1" />
      </template>
    </template>
    <div v-if="turn.files?.length" class="cards">
      <FileCard v-for="file in turn.files" :key="file.id" :file="file" @click="$emit('preview', file)" />
    </div>
  </article>
</template>

<style scoped>
.turn {
  display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px;
  color: var(--lab-text); line-height: 1.7; overflow-wrap: anywhere;
}
.turn + .turn { margin-top: 24px; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(228px, 100%), 1fr)); gap: 10px; }
.cards > :only-child { max-width: 380px; }
.date, .steps, .report { font-size: var(--lab-caption); color: var(--lab-text-3); }
.date { text-align: center; }
p, pre, td { margin: 0; white-space: pre-wrap; }
.question { justify-self: end; max-width: 85%; padding: 8px 16px; border-radius: 18px; background: var(--lab-bg); }
.question:not(:first-child), .question + .author { margin-top: 12px; }
.author, summary { display: flex; align-items: center; gap: 8px; }
.author { font-size: var(--el-font-size-base); font-weight: 600; color: var(--lab-text-2); }
.author + .answer :deep(> :first-child) { margin-top: 0; }
summary { cursor: pointer; list-style: none; }
summary::-webkit-details-marker { display: none; }
summary > svg { width: 1em; flex: none; }
details[open] > summary > svg { transform: rotate(90deg); }
.steps summary { width: fit-content; gap: 2px; padding: 3px 10px 3px 4px; border-radius: 6px; background: var(--lab-bg);
  color: var(--lab-text-2); font-size: var(--lab-caption); line-height: 1.5; }
.steps summary:hover { color: var(--lab-text); }
.steps ol { margin: 6px 0 4px 7px; padding-left: 11px; border-left: 2px solid var(--lab-border); list-style: none;
  color: var(--lab-text-2); }
.report { border: 1px solid var(--lab-border); border-radius: var(--lab-radius-lg); }
.report:not([open]) { width: min(380px, 100%); }
.report summary { gap: 12px; padding: 12px; }
.file-icon {
  display: grid; place-items: center; width: 40px; height: 40px; flex: none;
  background: var(--lab-selected-bg); color: var(--lab-selected-fg); border-radius: 12px;
}
.file-icon svg { width: 20px; }
.file-link { flex: 1; display: grid; min-width: 0; }
.file-link strong { color: var(--lab-text); }
.sheet, pre { max-height: 40dvh; overflow: auto; margin: 0 12px 12px; color: var(--lab-text-2); }
pre { font-family: var(--lab-mono); }
table { width: 100%; border-collapse: collapse; }
td { padding: 8px; text-align: start; border-top: 1px solid var(--lab-border); min-width: 80px; vertical-align: top; }
@media (max-width: 768px) {
  .turn { font-size: var(--lab-heading); gap: 10px; }
  .question { max-width: 90%; padding: 8px 14px; }
  .steps summary { min-height: 40px; }
}
</style>
