<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowDown, Close, EditPen, Folder, FolderOpened, List, Monitor, Refresh, Search } from '@element-plus/icons-vue'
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
// One computer: its own connection decides the tag. Several: how many are online.
const status = computed(() => {
  if (showing.value.length > 1) return { text: showing.value.length + ' 台在线', type: 'success' as const }
  const state = showing.value[0] && props.links.get(showing.value[0].id)?.state
  if (state?.ready) return { text: '在线', type: 'success' as const }
  return { text: state?.problem ? '重连中' : '连接中', type: 'info' as const }
})
// Like ChatGPT: what needs you first, then the rest by time. The device name only tells several computers apart.
const groups = computed(() => {
  if (!grouped.value) {
    const live = props.rows.filter(item => item.row.state !== 'idle')
    const rest = props.rows.filter(item => item.row.state === 'idle')
    return ([['进行中', live], ['最近', rest]] as [string, Row[]][]).filter(([, entries]) => entries.length)
  }
  const items = new Map<string, Row[]>()
  for (const item of props.rows) {
    if (!items.has(item.row.project)) items.set(item.row.project, [])
    items.get(item.row.project)!.push(item)
  }
  return [...items.entries()]
})

function when(value: number) {
  if (!value) return ''
  const minutes = Math.floor((Date.now() / 1000 - value) / 60)
  if (minutes < 1) return '刚刚'
  if (minutes < 60) return minutes + ' 分钟前'
  if (minutes < 24 * 60) return Math.floor(minutes / 60) + ' 小时前'
  const days = Math.floor(minutes / 60 / 24)
  if (days < 7) return days === 1 ? '昨天' : days + ' 天前'
  const date = new Date(value * 1000)
  return date.getMonth() + 1 + '/' + date.getDate()
}
function toggle(name: string) {
  if (collapsed.value.has(name)) collapsed.value.delete(name)
  else collapsed.value.add(name)
}
</script>

<template>
  <section class="thread-list" aria-label="历史对话">
    <div class="bar device">
      <span class="tile"><el-icon><Monitor /></el-icon></span>
      <strong class="grow name">{{ showing.length === 1 ? showing[0]?.label : '全部电脑' }}</strong>
      <el-tag :type="status.type" round effect="light" class="online" role="status">{{ status.text }}</el-tag>
      <template v-if="computers.length > 1">
        <el-icon><ArrowDown /></el-icon>
        <select aria-label="筛选电脑" :value="filter" :disabled="busy" @change="emit('filter', ($event.target as HTMLSelectElement).value)">
          <option value="">全部电脑</option>
          <option v-for="pc in computers" :key="pc.id" :value="pc.id">{{ pc.label }}</option>
        </select>
      </template>
      <IconButton v-if="phone" :icon="Close" label="退出远程视图" @click="emit('close')" />
    </div>
    <button type="button" class="bar row new" :disabled="!enabled || busy" @click="emit('new')">
      <el-icon><EditPen /></el-icon><span>新对话</span>
    </button>
    <div class="bar search">
      <el-input v-model="query" :prefix-icon="Search" placeholder="搜索对话" aria-label="搜索对话" clearable maxlength="120" />
      <IconButton :icon="grouped ? List : FolderOpened" :label="grouped ? '按最近更新排序' : '按文件夹分组'"
        @click="grouped = !grouped; collapsed.clear()" />
    </div>
    <div class="scroll">
      <template v-for="pc in showing" :key="'problem-' + pc.id">
        <div v-if="links.get(pc.id)?.state.problem" class="bar issue">
          <span class="grow">{{ showing.length > 1 ? pc.label + ' · ' : '' }}{{ links.get(pc.id)?.state.problem }}</span>
          <IconButton label="重新连接" :icon="Refresh" @click="links.get(pc.id)?.retry()" />
        </div>
      </template>
      <div v-if="!showing.length" class="empty">暂无在线电脑</div>
      <div v-else-if="!rows.length && loading" class="empty" role="status">正在读取对话…</div>
      <div v-else-if="!rows.length && enabled" class="empty">{{ query ? '没有符合条件的对话' : '暂无历史对话' }}</div>
      <div v-for="[name, entries] in groups" :key="name" :class="{ dir: grouped }">
        <button v-if="grouped" type="button" class="folder bar row" :aria-expanded="!collapsed.has(name)" @click="toggle(name)">
          <el-icon><Folder v-if="collapsed.has(name)" /><FolderOpened v-else /></el-icon>
          <span class="grow title">{{ name }}</span>
        </button>
        <h3 v-else class="section">{{ name }}</h3>
        <template v-if="!grouped || !collapsed.has(name)">
          <button v-for="{ row, pc } in entries" :key="pc.id + '/' + row.id" type="button" class="entry bar row"
            :class="{ nested: grouped }" :disabled="busy"
            :aria-pressed="active?.pc === pc.id && active.thread === row.id" :title="row.title" @click="emit('choose', pc.id, row)">
            <span class="grow">
              <span class="title">{{ row.title }}</span>
              <small v-if="computers.length > 1">{{ pc.label }}</small>
            </span>
            <span v-if="row.state !== 'idle'" class="live" :class="row.state" role="img"
              :aria-label="row.state === 'attention' ? '待确认' : '运行中'" :title="row.state === 'attention' ? '待确认' : '运行中'" />
            <time v-else>{{ when(row.updated) }}</time>
          </button>
        </template>
      </div>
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
.thread-list { display: flex; flex-direction: column; min-width: 0; min-height: 0; gap: 4px; padding: 12px 8px; }
.bar { display: flex; gap: 8px; align-items: center; }
.device { position: relative; padding: 4px 8px 12px; }
.device select { appearance: none; position: absolute; inset: 0; width: 100%; height: 100%; cursor: pointer; opacity: 0; }
.device:focus-within { outline: 2px solid var(--el-color-primary); border-radius: 12px; }
.tile { background: var(--lab-selected-bg); color: var(--lab-selected-fg); border-radius: 10px; padding: 6px;
  display: inline-flex; font-size: 18px; }
.name { font-size: 16px; }
.online { flex: none; }
.grow { flex: 1; min-width: 0; }
.title, small, .name { display: block; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
small, time { font-size: 12px; color: var(--lab-text-3); flex: none; }
.grow small { margin-top: 2px; }
.row { width: 100%; background: transparent; border: 0; border-radius: 10px; color: var(--lab-text);
  font: inherit; font-size: 14px; text-align: left; padding: 8px 10px; cursor: pointer; min-height: 38px; }
.row:hover:not(:disabled) { background: var(--lab-bg); }
.row:disabled { cursor: default; }
.new { font-weight: 500; }
.new .el-icon { font-size: 16px; }
.search { padding: 4px 0 8px; }
.search :deep(.el-input__wrapper) { box-shadow: none; border-radius: 10px; background: var(--lab-bg-hover); padding: 2px 10px; }
.search :deep(.el-input__wrapper.is-focus) { box-shadow: inset 0 0 0 1px var(--el-color-primary); background: var(--lab-bg-card); }
.scroll { min-height: 0; overflow-y: auto; scrollbar-width: thin; }
.scroll .row + .row { margin-top: 1px; }
.section { margin: 12px 10px 4px; font-size: 12px; font-weight: 500; color: var(--lab-text-3); }
/* As claude-multi: a folder is a bold heading, not a tile; its chats sit under its name along a thin line. */
.dir { position: relative; }
.dir + .dir { margin-top: 2px; }
.scroll .row { min-height: 34px; padding-block: 6px; }
.scroll .folder { min-height: 32px; padding-block: 4px; font-weight: 600; }
.folder.row:hover { background: none; }
.folder .el-icon { font-size: 16px; color: var(--lab-text-2); }
.folder[aria-expanded=true]::after { content: ''; position: absolute; left: 18px; top: 34px; bottom: 4px; width: 1px;
  background: var(--lab-border); }
.nested { margin-left: 26px; width: calc(100% - 26px); }
/* Selected in grey, not blue (claude-multi, ChatGPT). */
.entry[aria-pressed=true], .entry[aria-pressed=true]:hover { background: var(--lab-bg-hover); }
.entry[aria-pressed=true] .title { font-weight: 600; }
/* Running: an orange ring that turns; waiting on you: an orange dot. */
.live { flex: none; width: 12px; height: 12px; margin-right: 2px; border-radius: 50%; border: 2px solid var(--el-color-warning);
  border-right-color: transparent; animation: spin .8s linear infinite; box-sizing: border-box; }
.live.attention { width: 8px; height: 8px; border: 0; background: var(--el-color-warning); animation: none; }
@keyframes spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .live { animation: none; } }
.issue, .empty { padding: 12px 10px; line-height: 1.6; overflow-wrap: anywhere; font-size: 13px; color: var(--lab-text-3); }
.more { margin: 0; width: 100%; }
.more :deep(span) { overflow: hidden; text-overflow: ellipsis; }
@media (max-width: 768px) {
  .thread-list { padding: 12px 12px max(12px, env(safe-area-inset-bottom)); }
  .row, .scroll .row, .scroll .folder { min-height: 44px; font-size: 15px; }
  .folder[aria-expanded=true]::after { top: 46px; }
}
</style>
