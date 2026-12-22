<script setup lang="ts">
import { computed } from 'vue'
import { ArrowRight, Document, Monitor, Picture, Search, Tools } from '@element-plus/icons-vue'
import type { ThreadFile, Turn } from './handoff'

const props = defineProps<{ steps: Turn['items']; files?: ThreadFile[]; covers?: ReadonlyMap<string, string> }>()
defineEmits<{ preview: [file: ThreadFile] }>()

const icons = { command: Monitor, file: Document, search: Search, image: Picture, tool: Tools }
const statuses = { inProgress: '进行中', completed: '已完成', failed: '失败', declined: '已拒绝' }
const rows = computed(() => props.steps.map(step => {
  const ms = step.durationMs
  const time = ms == null ? '' : ms < 1000 ? ms + ' ms' : (ms / 1000).toFixed(1) + ' s'
  return {
    ...step, file: step.ref && props.files?.find(file => file.id === step.ref),
    outcome: [step.status && statuses[step.status], step.exitCode ? '退出码 ' + step.exitCode : '', time].filter(Boolean).join(' · '),
  }
}))
const failed = computed(() => props.steps.filter(s => s.status === 'failed').length)
const group = computed(() => {
  if (props.steps[0]?.activity === 'image') return { unit: '张图片', icon: Picture }
  if (props.steps.every(s => s.activity === 'command' || s.text === '执行命令')) return { unit: '条命令', icon: Monitor }
  return { unit: '项操作', icon: Tools }
})
</script>

<template>
  <details class="steps">
    <summary class="heading">
      <component :is="group.icon" aria-hidden="true" />
      {{ steps.length }} {{ group.unit }}
      <span v-if="steps.some(s => s.status === 'inProgress')" class="running">进行中</span>
      <span v-if="failed" class="failed">{{ failed }} 项失败</span>
      <ArrowRight class="arrow" aria-hidden="true" />
    </summary>
    <ol>
      <li v-for="(row, i) in rows" :key="i">
        <component :is="row.detail ? 'details' : 'div'">
          <component :is="row.detail ? 'summary' : row.file ? 'button' : 'div'" class="operation"
            :type="row.file ? 'button' : undefined" @click="row.file && $emit('preview', row.file)">
            <img v-if="row.file && row.activity === 'image' && covers?.has(row.file.id)" :src="covers.get(row.file.id)" alt="" />
            <component v-else :is="icons[row.activity ?? 'command']" aria-hidden="true" />
            <span class="label">{{ row.text === '执行命令' ? '终端命令' : row.text }}</span>
            <span v-if="row.outcome" :class="{ failed: row.status === 'failed', running: row.status === 'inProgress' }">{{ row.outcome }}</span>
            <ArrowRight v-if="row.file || row.detail" class="arrow" aria-hidden="true" />
          </component>
          <pre v-if="row.detail" aria-label="操作摘要">{{ row.detail }}</pre>
        </component>
      </li>
    </ol>
  </details>
</template>

<style scoped>
.steps { font-size: var(--lab-caption); color: var(--lab-text-3); min-width: 0; container-type: inline-size; }
summary, button { cursor: pointer; list-style: none; }
summary::-webkit-details-marker { display: none; }
svg { width: 1.12em; flex: none; }
.operation img { width: 36px; height: 36px; object-fit: contain; }
.arrow { width: .9em; }
details[open] > summary .arrow { transform: rotate(90deg); }
.heading, .operation { display: flex; align-items: center; gap: 8px; min-height: 32px; }
.heading { width: fit-content; padding: 0 2px; color: var(--lab-text-2); }
summary:hover, button:hover { color: var(--lab-text); }
ol { padding: 0 0 0 10px; margin: 6px 0 4px 8px; border-left: 1px solid var(--lab-border); list-style: none; }
.operation { font: inherit; padding: 4px 6px; flex-wrap: wrap; gap: 2px 8px; text-align: start; border-radius: var(--lab-radius); }
button.operation { width: 100%; border: none; background: none; color: var(--lab-selected-fg); }
:is(summary, button).operation:hover { background: var(--lab-bg-subtle); }
.label { flex: 1; min-width: min(8em, 75%); color: var(--lab-text-2); }
button .label { color: inherit; }
.failed { color: var(--el-color-danger); }
.running { color: var(--lab-selected-fg); }
pre { white-space: pre-wrap; margin: 2px 6px 8px 28px; padding: 10px 12px;
  font: var(--lab-caption)/1.65 var(--lab-mono); background: var(--lab-bg); color: var(--lab-text-2); border-radius: var(--lab-radius); }
@media (max-width: 768px) {
  .heading, .operation { min-height: 42px; }
}
@container (max-width: 360px) {
  .operation:has(.failed) { display: grid; grid-template-columns: auto 1fr auto; }
  .operation .failed { grid-area: 2 / 2 / 3 / -1; }
}
</style>
