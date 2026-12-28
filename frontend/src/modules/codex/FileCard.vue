<script setup lang="ts">
import { Document, Grid, Picture, Tickets } from '@element-plus/icons-vue'
import { computed } from 'vue'
import { fileKind } from './threadFiles'
import type { ThreadFile } from './handoff'
import { ChevronRight } from './icons'

const props = defineProps<{ file: ThreadFile; cover?: string }>()
const kind = computed(() => fileKind(props.file.name))
const icons = { Word: Document, PDF: Document, 图片: Picture, 表格: Grid, 文本: Tickets, 代码: Tickets }
</script>

<template>
  <button class="file-card" type="button" :title="file.name" :aria-label="(file.change ? '查看改动 ' : '查看原件 ') + file.name">
    <span v-if="cover && kind === 'Word'" class="cover" aria-hidden="true">{{ cover }}</span>
    <img v-else-if="cover" :src="cover" alt="" />
    <span v-else class="badge" :data-kind="kind"><component :is="icons[kind]" aria-hidden="true" /></span>
    <span class="name"><strong class="file-link">{{ file.name.split('/').at(-1) }}</strong>
      <span v-if="file.change">改动　<b>+{{ file.change.added }}</b>　<i>−{{ file.change.removed }}</i></span>
      <span v-else>{{ kind }} · {{ file.name.includes('/') ? file.name.slice(0, file.name.lastIndexOf('/')) : '电脑原件' }}</span>
    </span>
    <ChevronRight aria-hidden="true" />
  </button>
</template>

<style scoped>
.file-card {
  font: inherit; font-size: var(--el-font-size-base); text-align: left; line-height: 1.5; cursor: pointer;
  display: flex; align-items: center; gap: 12px; min-width: 0; width: 100%; padding: 12px;
  color: var(--lab-text); background: var(--lab-bg-card); border: 1px solid var(--lab-border); border-radius: var(--lab-radius-lg);
}
.file-card:hover { background: var(--lab-bg-subtle); }
.badge { flex: none; display: grid; place-items: center; width: 40px; height: 40px; border-radius: var(--lab-radius);
  color: var(--lab-selected-fg); background: color-mix(in srgb, currentColor 10%, transparent); }
.badge[data-kind="表格"] { color: var(--lab-chart-2); }
.badge[data-kind="图片"] { color: var(--lab-chart-3); }
.badge[data-kind="PDF"] { color: var(--el-color-danger); }
.badge svg { width: 22px; }
img, .cover { width: 40px; height: 40px; flex: none; object-fit: contain; }
.cover { box-sizing: border-box; margin: 0 5px; padding: 4px 3px; width: 30px; font-size: .18em;
  white-space: pre-wrap; overflow: hidden; overflow-wrap: anywhere; line-height: 1.5;
  border: 1px solid var(--lab-border); border-radius: 2px; background: var(--lab-bg-card); }
.name { min-width: 0; flex: 1; display: grid; }
.name strong { text-wrap: balance; word-break: break-all; }
.name > span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.name > span, .file-card > svg { font-size: var(--lab-caption); color: var(--lab-text-3); }
.file-card > svg { width: 1em; flex: none; }
b { color: var(--lab-chart-2); }
i { font-style: normal; font-weight: 600; color: var(--el-color-danger); }
</style>
