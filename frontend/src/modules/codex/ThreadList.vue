<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowDown, ArrowRight, Close, FolderOpened, List, Monitor, Plus, Refresh, Search } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'
import { phone } from '@/layouts/phone'
import type { Device } from './api'
import type { Computer } from './computer'
import type { Thread } from './handoff'

type Row = { pc: Device; row: Thread }
const props = defineProps<{
  computers: Device[]; links: Map<string, Computer>; filter: string; rows: Row[]
  active?: { pc: string; thread: string }; busy: boolean
}>()
const emit = defineEmits<{ filter: [id: string]; choose: [id: string, row: Thread]; new: []; close: [] }>()
const query = defineModel<string>('query', { required: true })
const grouped = ref(false)
const collapsed = ref(new Set<string>())
watch([query, () => props.filter], () => collapsed.value.clear())
const showing = computed(() => props.computers.filter(pc => !props.filter || pc.id === props.filter))
const enabled = computed(() => showing.value.some(pc => props.links.get(pc.id)?.state.ready))
const loading = computed(() => showing.value.some(pc => props.links.get(pc.id)?.state.loading))
const groups = computed(() => {
  const items = new Map<string, Row[]>()
  for (const item of props.rows) {
    const name = grouped.value ? item.row.project : ''
    if (!items.has(name)) items.set(name, [])
    items.get(name)!.push(item)
  }
  return [...items.entries()]
})

function when(value: number) {
  if (!value) return ''
  const date = new Date(value * 1000)
  if (date.toDateString() === new Date().toDateString()) return date.toTimeString().slice(0, 5)
  return date.getMonth() + 1 + '/' + date.getDate()
}
function toggle(name: string) {
  if (collapsed.value.has(name)) collapsed.value.delete(name)
  else collapsed.value.add(name)
}
</script>

<template>
  <section class="thread-list" aria-label="历史对话">
    <div class="bar">
      <div class="picker">
        <span class="tile"><el-icon><Monitor /></el-icon></span>
        <div class="grow">
          <strong>{{ showing.length === 1 ? showing[0]?.label : '全部电脑' }}</strong>
          <div class="status">{{ showing.length }} 台在线</div>
        </div>
        <template v-if="computers.length > 1">
          <el-icon><ArrowDown /></el-icon>
          <select aria-label="筛选电脑" :value="filter" :disabled="busy" @change="emit('filter', ($event.target as HTMLSelectElement).value)">
            <option value="">全部电脑</option>
            <option v-for="pc in computers" :key="pc.id" :value="pc.id">{{ pc.label }}</option>
          </select>
        </template>
      </div>
      <IconButton v-if="phone" :icon="Close" label="退出远程视图" @click="emit('close')" />
    </div>
    <div class="bar heading">
      <h2>Codex 对话</h2>
      <el-button text type="primary" :icon="Plus" :disabled="!enabled || busy" @click="emit('new')">新对话</el-button>
    </div>
    <div class="bar search">
      <el-input v-model="query" :prefix-icon="Search" placeholder="搜索历史对话" aria-label="搜索历史对话" clearable maxlength="120" />
      <IconButton :icon="grouped ? List : FolderOpened" :label="grouped ? '按最近更新排序' : '按项目分组'"
        @click="grouped = !grouped; collapsed.clear()" />
    </div>
    <div class="scroll">
      <template v-for="pc in showing" :key="'problem-' + pc.id">
        <div v-if="links.get(pc.id)?.state.problem" class="bar issue">
          <span class="grow">{{ pc.label }} · {{ links.get(pc.id)?.state.problem }}</span>
          <IconButton label="重新连接" :icon="Refresh" @click="links.get(pc.id)?.retry()" />
        </div>
      </template>
      <div v-if="!showing.length" class="empty">暂无在线电脑</div>
      <div v-else-if="!rows.length && loading" class="empty" role="status">正在读取对话…</div>
      <div v-else-if="!rows.length && enabled" class="empty">{{ query ? '没有符合条件的对话' : '暂无历史对话' }}</div>
      <template v-for="[name, entries] in groups" :key="name">
        <button v-if="grouped" type="button" class="folder bar" :aria-expanded="!collapsed.has(name)" @click="toggle(name)">
          <el-icon><ArrowRight v-if="collapsed.has(name)" /><ArrowDown v-else /></el-icon>
          <el-icon><FolderOpened /></el-icon>
          <strong>{{ name }}</strong><small>{{ entries.length }}</small>
        </button>
        <template v-if="!grouped || !collapsed.has(name)">
          <button v-for="{ row, pc } in entries" :key="pc.id + '/' + row.id" type="button" class="entry bar" :disabled="busy"
            :aria-pressed="active?.pc === pc.id && active.thread === row.id" :title="row.title" @click="emit('choose', pc.id, row)">
            <span class="grow">
              <span class="title">{{ row.title }}</span>
              <small>{{ grouped ? pc.label : row.project + ' · ' + pc.label }}</small>
            </span>
            <el-tag v-if="row.state !== 'idle'" class="status-tag" :type="row.state === 'attention' ? 'warning' : 'success'">
              {{ row.state === 'attention' ? '待确认' : '运行中' }}
            </el-tag>
            <time v-else>{{ when(row.updated) }}</time>
          </button>
        </template>
      </template>
      <template v-for="pc in showing" :key="'more-' + pc.id">
        <el-button v-if="links.get(pc.id)?.state.more" text class="more" :loading="links.get(pc.id)?.state.loading"
          @click="links.get(pc.id)?.list(query.trim(), true)">
          {{ showing.length > 1 ? '加载更多 · ' + pc.label : '加载更多对话' }}
        </el-button>
      </template>
    </div>
  </section>
</template>

<style scoped>
.thread-list { display: flex; flex-direction: column; min-width: 0; min-height: 0; gap: 8px; }
.bar, .picker { display: flex; gap: 8px; align-items: center; }
.picker { flex: 1; min-width: 0; padding: 12px; position: relative; background: var(--lab-bg-card);
  border-radius: var(--lab-radius-lg); box-shadow: var(--lab-shadow-card); }
.picker select { appearance: none; position: absolute; inset: 0; width: 100%; height: 100%; cursor: pointer; opacity: 0; }
.picker:focus-within { outline: 2px solid var(--el-color-primary); }
.tile { background: var(--lab-selected-bg); color: var(--lab-selected-fg); border-radius: 12px; padding: 8px;
  display: inline-flex; font-size: var(--el-font-size-extra-large); }
.heading { margin: 4px 0 0 8px; }
h2 { font-size: var(--lab-heading); margin: 0; flex: 1; }
.status { font-size: var(--lab-caption); color: var(--el-color-success); margin-top: 4px; }
.grow, strong { flex: 1; min-width: 0; }
strong, small, .title { display: block; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
small, time, .issue, .empty { font-size: var(--lab-caption); color: var(--lab-text-3); }
small { margin-top: 4px; }
.search :deep(.el-input__wrapper) { box-shadow: none; border-radius: 12px; background: var(--lab-bg-hover); padding: 4px 12px; }
.search :deep(.el-input__wrapper.is-focus) { box-shadow: inset 0 0 0 1px var(--el-color-primary); }
.scroll { min-height: 0; overflow-y: auto; scrollbar-width: thin; padding: 2px; }
.entry, .folder { width: 100%; background: transparent; border: 0; border-radius: 12px; color: inherit;
  font: inherit; text-align: left; padding: 8px 12px; cursor: pointer; min-height: 44px; }
.entry:hover, .folder:hover { background: var(--lab-bg-hover); }
.entry[aria-pressed=true] { background: var(--lab-bg-card); box-shadow: var(--lab-shadow-card); }
.entry[aria-pressed=true] .title { color: var(--lab-selected-fg); font-weight: 600; }
.issue, .empty { padding: 12px; line-height: 1.6; overflow-wrap: anywhere; }
.more { margin: 0; width: 100%; }
.more :deep(span) { overflow: hidden; text-overflow: ellipsis; }
@media (max-width: 768px) {
  .thread-list { padding: 12px 12px max(12px, env(safe-area-inset-bottom)); }
}
</style>
