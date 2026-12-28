<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import type { InputInstance } from 'element-plus'
import IconButton from '@/components/IconButton.vue'
import { phone } from '@/layouts/phone'
import type { Device } from './api'
import type { Computer } from './computer'
import type { Manage, RemoteProject, Thread } from './handoff'
import ProjectInfo from './ProjectInfo.vue'
import { Chat, ChevronDown, Close, Compose, Computer as Monitor, Folder, FolderOpen, More, Pin, Plus, Refresh, Search, Sidebar, Sort } from './icons'

type Row = { pc: Device; row: Thread }
const props = defineProps<{
  computers: Device[]; links: Map<string, Computer>; filter: string; rows: Row[]
  active?: { pc: string; thread: string; project?: string }; busy: boolean
}>()
const emit = defineEmits<{
  filter: [id: string]; choose: [id: string, row: Thread]; manage: [id: string, row: Thread, kind: Manage]
  new: [pc?: string, project?: string, create?: boolean]; close: []; collapse: []
}>()
const query = defineModel<string>('query', { required: true })
const search = ref<InputInstance>()
const shortcut = /Macintosh/.test(navigator.userAgent) ? '⌘ K' : 'Ctrl K'
// A computer shows the field on request, like ChatGPT. A phone has no shortcut and keeps it in sight.
const seeking = ref(false)
async function focusSearch() {
  seeking.value = true
  await nextTick()
  search.value?.focus() // select() alone does not move the focus in Safari.
  search.value?.select()
}
function leaveSearch() { if (!query.value) seeking.value = false }
defineExpose({ focusSearch })
const byProject = ref<boolean>()
const expanded = ref(new Map<string, boolean>())
watch([query, () => props.filter], () => expanded.value.clear())
const showing = computed(() => props.computers.filter(pc => !props.filter || pc.id === props.filter))
const grouped = computed(() => byProject.value ?? showing.value.some(pc => props.links.get(pc.id)?.state.space))
const creator = computed(() => showing.value.find(pc => pc.id === props.active?.pc) ?? showing.value[0])
const canCreate = computed(() => creator.value && props.links.get(creator.value.id)?.state.space?.create)
const enabled = computed(() => showing.value.some(pc => props.links.get(pc.id)?.state.ready))
const loading = computed(() => showing.value.some(pc => props.links.get(pc.id)?.state.loading))
// One computer: its own connection decides the tag. Several: how many are online.
const status = computed(() => {
  if (showing.value.length > 1) return { text: showing.value.length + ' 台在线', ready: true }
  const state = showing.value[0] && props.links.get(showing.value[0].id)?.state
  if (state?.ready) return { text: '在线', ready: true }
  return { text: state?.problem ? '重连中' : '连接中', ready: false }
})
// Like ChatGPT: pinned first, then what needs you and the rest by time; or ChatGPT's projects as folders and the
// chats in none (an older helper names no project: its chat's folder stands in). Device names tell computers apart.
type Group = { name: string; entries: Row[]; folder?: RemoteProject; id?: string; pc?: Device; count?: number }
// Pinned chats and projects in ChatGPT's one order, computer by computer. An older helper sends none: chats first.
function pinned(folders: Group[] = []) {
  const place = (pc?: Device, order?: number, last = 0) => [showing.value.indexOf(pc!), order ?? last] as const
  const all = [...props.rows.filter(item => item.row.pinned).map(item => ({ at: place(item.pc, item.row.order), item, group: undefined })),
    ...folders.filter(g => g.folder?.pinned).map(group => ({ at: place(group.pc, group.folder?.order, Infinity), item: undefined, group }))]
  const result: Group[] = []
  for (const { item, group } of all.sort((a, b) => a.at[0] - b.at[0] || (a.at[1] === b.at[1] ? 0 : a.at[1] - b.at[1]))) {
    if (group) result.push(group)
    else if (result.length && !result.at(-1)!.folder) result.at(-1)!.entries.push(item!)
    else result.push({ name: '置顶', id: '置顶/' + result.length, entries: [item!] })
  }
  return result
}
const groups = computed(() => {
  // Sorted by time, a chat fetched ahead of its page would hide that months are missing in between.
  const gap = (item: Row) => item.row.older && props.links.get(item.pc.id)?.state.more && !query.value.trim()
  const rest = props.rows.filter(item => !item.row.pinned && (grouped.value || !gap(item)))
  const result: Group[] = []
  if (!grouped.value) {
    result.push(...pinned(), { name: '进行中', entries: rest.filter(item => item.row.state !== 'idle') },
      { name: '最近', entries: rest.filter(item => item.row.state === 'idle') })
  } else {
    const folders = new Map<string, Group>(), loose: Row[] = []
    for (const pc of showing.value) {
      const space = props.links.get(pc.id)?.state.space
      for (const p of space?.projects ?? []) {
        const id = pc.id + '/' + p.key
        folders.set(id, { id, name: p.name, pc, folder: p, entries: [], count: 0 })
      }
    }
    for (const item of props.rows) {
      const name = item.row.group ?? item.row.project
      const key = item.pc.id + '/' + (item.row.groupKey ?? name)
      // A stale row from a previous page must not re-create a project removed on the desktop.
      if (!name || (item.row.groupKey && !folders.has(key))) {
        if (!item.row.pinned) loose.push(item)
        continue
      }
      if (!folders.has(key)) folders.set(key, { id: key, name, entries: [], folder: { key: '', name }, pc: item.pc })
      const group = folders.get(key)!
      group.count = (group.count ?? 0) + 1
      if (!item.row.pinned) group.entries.push(item)
    }
    const ordered = [...folders.values()]
    result.push(...pinned(ordered), ...ordered.filter(g => !g.folder?.pinned),
      { name: '最近', entries: loose })
  }
  return result.filter(group => group.entries.length || (group.folder?.key && !query.value.trim()))
})
const groupId = (g: Group) => g.id ?? g.name
function isOpen(group: Group) {
  return expanded.value.get(groupId(group)) ?? (!group.folder?.key || !!query.value.trim() ||
    (group.pc?.id === props.active?.pc && (group.folder.key === props.active?.project ||
      group.entries.some(item => item.row.id === props.active?.thread))))
}
// A folded project must still show that a chat in it waits for you or runs.
const hidden = (group: Group) => isOpen(group) ? undefined
  : ['attention', 'running'].find(state => group.entries.some(item => item.row.state === state))
// Whether the older chats of a project are all here: undefined while they are fetched, false when that failed.
function complete(group: Group) {
  const state = group.pc && props.links.get(group.pc.id)?.state
  return !state?.space?.fill || !state.more || !!query.value.trim() || state.filled.get(group.folder!.key)
}
function toggle(group: Group) {
  const key = group.folder?.key, whole = !key || complete(group)
  if (group.entries.length) expanded.value.set(groupId(group), !isOpen(group))
  else if (whole) emit('new', group.pc?.id, key)
  else {
    expanded.value.set(groupId(group), true)
    props.links.get(group.pc!.id)?.fill(key!, true)
  }
}
// Every open project shows all its chats, also the one open by itself and after the list was replaced.
watch(() => groups.value.filter(g => g.folder?.key && g.pc && isOpen(g)), open => {
  for (const g of open) if (complete(g) === undefined) props.links.get(g.pc!.id)?.fill(g.folder!.key)
}, { immediate: true, flush: 'post' })
// An open project without a chat to show says why.
function vacant(group: Group) {
  if (!group.folder || group.entries.length || !expanded.value.get(groupId(group)) || group.count) return ''
  const whole = complete(group)
  return whole ? '还没有对话' : whole === undefined ? '正在读取…' : '没能读取，再点一次重试'
}
const section = (group?: Group) => group?.folder ? (group.folder.pinned ? '置顶' : '项目') : group?.name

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
</script>

<template>
  <section class="thread-list" aria-label="历史对话">
    <div class="bar brand">
      <strong class="grow">Codex</strong>
      <IconButton :icon="Sort" :label="grouped ? '按最近更新排序' : '按项目分组'" :aria-pressed="!grouped"
        @click="byProject = !grouped; expanded.clear()" />
      <IconButton v-if="phone" :icon="Close" label="退出远程视图" @click="emit('close')" />
      <template v-else>
        <IconButton :icon="Search" :label="'搜索 · ' + shortcut" @click="focusSearch" />
        <IconButton :icon="Sidebar" label="收起历史对话" @click="emit('collapse')" />
      </template>
    </div>
    <div class="bar device">
      <el-icon><Monitor /></el-icon>
      <span class="grow name">{{ showing.length === 1 ? showing[0]?.label : '全部电脑' }}</span>
      <span class="online" :class="{ ready: status.ready }" role="status">{{ status.text }}</span>
      <template v-if="computers.length > 1">
        <el-icon><ChevronDown /></el-icon>
        <select aria-label="筛选电脑" :value="filter" :disabled="busy" @change="emit('filter', ($event.target as HTMLSelectElement).value)">
          <option value="">全部电脑</option>
          <option v-for="pc in computers" :key="pc.id" :value="pc.id">{{ pc.label }}</option>
        </select>
      </template>
    </div>
    <button type="button" class="bar row new" :aria-pressed="active?.thread === ''" :disabled="!enabled || busy" @click="emit('new')">
      <el-icon><Compose /></el-icon><span>新对话</span>
    </button>
    <div v-show="phone || seeking || query" class="search">
      <el-input ref="search" v-model="query" :prefix-icon="Search" placeholder="搜索对话" aria-label="搜索对话"
        aria-keyshortcuts="Control+K Meta+K" clearable maxlength="120" @blur="leaveSearch" />
    </div>
    <div class="scroll" :class="{ dated: phone || !grouped }">
      <template v-for="pc in showing" :key="'problem-' + pc.id">
        <div v-if="links.get(pc.id)?.state.problem" class="bar issue">
          <span class="grow" role="status">{{ showing.length > 1 ? pc.label + ' · ' : '' }}{{ links.get(pc.id)?.state.problem }}</span>
          <IconButton label="重新连接" :icon="Refresh" @click="links.get(pc.id)?.retry()" />
        </div>
      </template>
      <div v-if="!showing.length" class="empty">暂无在线电脑</div>
      <div v-else-if="!rows.length && loading" class="empty" role="status">正在读取对话…</div>
      <div v-else-if="!groups.length && enabled && (query || !grouped || !canCreate)" class="empty">{{ query ? '没有符合条件的对话' : '暂无历史对话' }}</div>
      <div v-for="(group, i) in groups" :key="(group.folder ? 'folder/' : '') + groupId(group)" :class="{ dir: group.folder, open: group.folder && (group.entries.length || vacant(group)) && isOpen(group) }">
        <div v-if="group.folder && section(group) !== section(groups[i - 1])" class="section bar">
          <span class="grow">{{ section(group) }}</span>
          <IconButton v-if="canCreate && !group.folder.pinned" label="新建项目" :icon="Plus" :disabled="busy" @click="emit('new', creator?.id, undefined, true)" />
        </div>
        <div v-if="group.folder" class="folder-line">
          <ProjectInfo :project="group.folder" :count="group.count" :device="showing.length > 1 ? group.pc?.label : undefined"
            :partial="!!query.trim() || (group.pc && links.get(group.pc.id)?.state.more)">
            <button type="button" class="folder bar row grow" :aria-expanded="group.entries.length || vacant(group) ? isOpen(group) : undefined"
              :disabled="busy && !group.entries.length" :aria-description="showing.length > 1 ? group.pc?.label : undefined"
              @click="toggle(group)">
              <el-icon><FolderOpen v-if="group.entries.length && isOpen(group)" /><Folder v-else /></el-icon>
              <span class="title">{{ group.name }}</span>
              <span v-if="hidden(group)" class="live" :class="hidden(group)" role="img"
                :aria-label="hidden(group) === 'attention' ? '待确认' : '运行中'" :title="hidden(group) === 'attention' ? '待确认' : '运行中'" />
              <ChevronDown v-if="group.entries.length" class="chevron" aria-hidden="true" />
            </button>
            <template v-if="group.folder.key" #action>
              <IconButton :label="'在「' + group.name + '」中新建对话'" :icon="Compose"
                :disabled="busy" @click="emit('new', group.pc?.id, group.folder.key)" />
            </template>
          </ProjectInfo>
        </div>
        <h3 v-else-if="section(group) !== section(groups[i - 1])" class="section">{{ group.name }}</h3>
        <div v-if="vacant(group)" class="vacant" role="status">{{ vacant(group) }}</div>
        <template v-if="!group.folder || isOpen(group)">
          <div v-for="{ row, pc } in group.entries" :key="pc.id + '/' + row.id" class="item" :class="{ nested: group.folder }">
            <button type="button" class="entry bar row" :disabled="busy"
              :aria-busy="links.get(pc.id)?.state.managing?.thread === row.id"
              :aria-pressed="active?.pc === pc.id && active.thread === row.id" :title="row.title" @click="emit('choose', pc.id, row)">
              <el-icon v-if="!group.folder" aria-hidden="true"><Pin v-if="row.pinned" /><Chat v-else /></el-icon>
              <span class="grow">
                <span class="title">{{ row.title }}</span>
                <small v-if="computers.length > 1">{{ pc.label }}</small>
              </span>
              <span v-if="row.state !== 'idle'" class="live" :class="row.state" role="img"
                :aria-label="row.state === 'attention' ? '待确认' : '运行中'" :title="row.state === 'attention' ? '待确认' : '运行中'" />
              <time v-else>{{ when(row.updated) }}</time>
            </button>
            <el-dropdown v-if="links.get(pc.id)?.state.manage" trigger="click" placement="bottom-end" class="aside"
              :disabled="busy" @command="(kind: Manage) => emit('manage', pc.id, row, kind)">
              <el-button class="icon-only" text circle :icon="More" :aria-label="'管理「' + row.title + '」'"
                :loading="links.get(pc.id)?.state.managing?.thread === row.id" :disabled="busy" />
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item :command="row.pinned ? 'unpin' : 'pin'">{{ row.pinned ? '取消置顶' : '置顶' }}</el-dropdown-item>
                  <template v-if="row.state === 'idle'">
                    <el-dropdown-item command="archive">归档</el-dropdown-item>
                    <el-dropdown-item command="delete" class="thread-delete">删除</el-dropdown-item>
                  </template>
                  <el-dropdown-item v-else disabled>运行中，不能归档或删除</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </div>
        </template>
      </div>
      <button v-if="grouped && canCreate && !query && !groups.some(g => g.folder && !g.folder.pinned)" type="button" class="bar row"
        :disabled="busy" @click="emit('new', creator?.id, undefined, true)"><el-icon><Plus /></el-icon>新建项目</button>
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
/* Spacing measured on the ChatGPT desktop sidebar: 30px rows a pixel apart, every name on the same line, one weight. */
.thread-list { display: flex; flex-direction: column; min-width: 0; min-height: 0; padding: 12px 8px 8px; }
.bar { display: flex; gap: 8px; align-items: center; }
.brand { padding: 0 0 10px 8px; gap: 0; font-size: var(--el-font-size-large); letter-spacing: -.01em; }
.device { position: relative; padding: 10px 8px 4px; order: 1; margin-top: auto; font-size: var(--lab-chat-tool); color: var(--lab-text-2); }
.device select { appearance: none; position: absolute; inset: 0; width: 100%; height: 100%; cursor: pointer; opacity: 0; }
.device:focus-within { outline: 2px solid var(--el-color-primary); border-radius: var(--lab-radius); }
.device .el-icon { font-size: var(--el-font-size-large); }
.online { flex: none; display: flex; align-items: center; gap: 6px; font-size: var(--lab-caption); color: var(--lab-text-3); }
.online::before { content: ''; width: 7px; height: 7px; border-radius: 50%; background: var(--el-text-color-disabled); }
.online.ready::before { background: var(--el-color-success); }
.grow { flex: 1; min-width: 0; }
.title, small, .name { display: block; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
small, time { font-size: var(--lab-caption); color: var(--lab-text-3); flex: none; }
.row { width: 100%; background: transparent; border: 0; border-radius: var(--lab-radius); color: var(--lab-text);
  font: inherit; font-size: var(--lab-chat-tool); line-height: 1.4; text-align: left; padding: 4px 8px; cursor: pointer; min-height: 30px; }
.row:disabled { cursor: default; }
.row .el-icon { font-size: var(--el-font-size-large); color: var(--lab-text-2); }
.search { padding: 6px 0 2px; }
.search :deep(.el-input__wrapper) { box-shadow: none; border-radius: var(--lab-radius); background: var(--lab-bg-card); padding: 0 9px; }
.search :deep(.el-input__wrapper.is-focus) { box-shadow: inset 0 0 0 1px var(--el-color-primary-light-5); }
.scroll { min-height: 0; overflow-y: auto; margin: 6px -8px 0 0; padding-right: 8px; }
.item, .folder-line { margin-bottom: 1px; }
.dir.open { margin-bottom: 8px; }
/* A chat's ⋯: over its time while the mouse is on it (claude-multi); beside it where nothing hovers. */
.item { position: relative; display: flex; align-items: center; }
.item .entry { flex: 1; min-width: 0; }
.aside { flex: none; }
/* The menu is teleported and its items take no scope id. */
:global(.el-dropdown-menu__item.thread-delete:not(.is-disabled)) { color: var(--el-color-danger); }
@media (hover: hover) {
  .folder-line:hover { background: var(--lab-bg-hover); }
  .folder-line:not(:hover, :focus-within) .chevron { opacity: 0; }
  .aside { position: absolute; right: 2px; top: 50%; transform: translateY(-50%); visibility: hidden; }
  .item:is(:hover, :focus-within, :has(.entry[aria-busy=true])) .aside { visibility: visible; }
  .item:is(:hover, :focus-within) .entry > :is(time, .live), .entry[aria-busy=true] > :is(time, .live) { visibility: hidden; }
  .row:hover:not(:disabled) { background: var(--lab-bg-hover); }
  .folder.row:hover:not(:disabled) { background: none; }
  .item:hover .entry:not(:disabled, [aria-pressed=true]) { background: var(--lab-bg-hover); }
}
/* Times only where the list is about time, or on a phone, which has the room and no hover. */
.scroll:not(.dated) time { display: none; }
.section { margin: 18px 8px 6px; font-size: var(--lab-chat-tool); font-weight: 400; color: var(--lab-text-3); }
.section.bar { min-height: 20px; }
.section.bar :deep(.icon-only) { margin: -6px 0; }
.scroll > :first-child > .section { margin-top: 8px; }
.folder-line { display: flex; align-items: center; border-radius: var(--lab-radius); }
.folder-line :deep(.icon-only) { height: 28px; width: 28px; }
.chevron { width: 1.1em; flex: none; margin-left: auto; color: var(--lab-text-3); }
[aria-expanded=false] .chevron { transform: rotate(-90deg); }
.nested .entry { padding-left: 34px; }
.vacant { padding: 5px 8px 5px 34px; font-size: var(--lab-chat-tool); line-height: 1.4; color: var(--lab-text-3); }
/* Selected in grey, not blue (claude-multi, ChatGPT). */
.row[aria-pressed=true], .row[aria-pressed=true]:hover:not(:disabled) { background: var(--lab-bg-hover); }
/* Running: a thin ring that turns, as in ChatGPT; waiting on you: an orange dot. */
.live { flex: none; width: 13px; height: 13px; margin-right: 2px; border-radius: 50%; border: 1.5px solid var(--lab-text-3);
  border-right-color: transparent; animation: spin 1s linear infinite; box-sizing: border-box; }
.live.attention { width: 8px; height: 8px; margin-right: 4px; border: 0; background: var(--el-color-warning); animation: none; }
@keyframes spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .live { animation: none; } }
.issue, .empty { padding: 12px 10px; line-height: 1.6; overflow-wrap: anywhere; font-size: var(--lab-caption); color: var(--lab-text-3); }
.more { margin: 0; width: 100%; }
.more :deep(span) { overflow: hidden; text-overflow: ellipsis; }
@media (max-width: 768px) {
  .thread-list { padding: 12px 12px max(12px, env(safe-area-inset-bottom)); }
  .row, .folder-line :deep(.icon-only) { min-height: 44px; }
  .row { font-size: var(--lab-heading); }
  .row .el-icon { font-size: var(--lab-title); }
  .nested .entry { padding-left: 36px; }
  .brand :deep(.icon-only), .aside :deep(.icon-only), .folder-line :deep(.icon-only) { width: 40px; height: 40px; }
  .search :deep(.el-input__wrapper) { background: var(--lab-bg); min-height: 38px; }
}
</style>
