<script setup lang="ts">
import { computed, reactive, ref, shallowRef, watch } from 'vue'
import { ArrowRight, Refresh, Search } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'
import PageToolbar from '@/components/PageToolbar.vue'
import { useLiveSearch } from '@/composables/useLiveSearch'
import { usePagedList } from '@/composables/usePagedList'
import { systemApi, type AdminEvent, type EventPage, type EventResult } from '../api'
import EventDetails from './EventDetails.vue'

const actor = reactive({ search: '' })
const target = reactive({ search: '' })
const who = useLiveSearch(actor)
const whom = useLiveSearch(target)
const filters = reactive({
  actor: computed(() => actor.search.trim()), target: computed(() => target.search.trim()),
  group: '', action: '', outcome: '', from: '', to: '',
})
const invalid = computed(() => !!filters.from && !!filters.to && filters.from > filters.to)
const options = shallowRef<Pick<EventPage, 'actions' | 'outcomes' | 'groups'>>()
const { items, page, count, loading, load } = usePagedList<AdminEvent>(async q => {
  if (invalid.value) return { count: 0, results: [], next: null, previous: null }
  const data = await systemApi.events(q)
  options.value = { groups: data.groups, outcomes: data.outcomes, actions: data.actions }
  return data
}, filters)
const expanded = ref<number>()
watch(items, () => { expanded.value = undefined })
const when = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', dateStyle: 'short', timeStyle: 'medium',
})
const colors = { applied: 'success', pending: 'warning', conflict: 'info', failed: 'danger' } as const
function summary(row: AdminEvent) {
  if (row.totals) {
    return Object.entries(row.totals).map(([key, n]) => n + ' 人' + options.value!.outcomes[key as EventResult]).join(' · ')
  }
  const amount = row.changes.find(c => c.field === '上限')
  const period = row.changes.find(c => c.field === '周期')
  if (amount?.new && period?.new) {
    const before = amount.old ? amount.old + ' / ' + String(period.old).replace('每', '') + ' → ' : ''
    return before + amount.new + ' / ' + String(period.new).replace('每', '')
  }
  return row.changes.map(c => c.field + ' ' + (c.old ? c.old + ' → ' : '') + (c.new ?? '已清除')).join(' · ')
}
</script>

<template>
  <section class="events" aria-label="操作日志">
    <PageToolbar>
      <el-input v-model="who" clearable :prefix-icon="Search" placeholder="操作人" title="姓名或编号" aria-label="操作人"
        maxlength="64" @change="actor.search = who" />
      <el-input v-model="whom" clearable :prefix-icon="Search" placeholder="目标成员" title="姓名或编号" aria-label="目标成员"
        maxlength="64" @change="target.search = whom" />
      <el-select v-model="filters.group" placeholder="全部课题组" aria-label="课题组" clearable filterable>
        <el-option v-for="group in options?.groups" :key="group.id" :value="group.id" :label="group.name" />
      </el-select>
      <el-select v-model="filters.action" placeholder="全部操作" aria-label="操作类型" clearable>
        <el-option v-for="(label, key) in options?.actions" :key="key" :value="key" :label="label" />
      </el-select>
      <el-select v-model="filters.outcome" placeholder="全部结果" aria-label="操作结果" clearable>
        <el-option v-for="(label, key) in options?.outcomes" :key="key" :value="key" :label="label" />
      </el-select>
      <el-date-picker v-model="filters.from" value-format="YYYY-MM-DD" placeholder="开始日期" aria-label="开始日期" />
      <el-date-picker v-model="filters.to" value-format="YYYY-MM-DD" placeholder="结束日期" aria-label="结束日期" />
      <template #actions>
        <IconButton label="刷新操作日志" :icon="Refresh" :disabled="loading || invalid" @click="load" />
      </template>
    </PageToolbar>
    <el-alert v-if="invalid" title="结束日期不能早于开始日期" type="warning" :closable="false" />
    <div v-else v-loading="loading" class="records">
      <el-empty v-if="!items.length && !loading" :image-size="80" description="暂无匹配的操作" />
      <template v-if="items.length && options">
        <div class="line header">
          <span>时间（北京）</span><span>操作人 · 课题组</span><span>操作</span><span>目标与变更</span><span>结果</span>
        </div>
        <article v-for="row in items" :key="row.id">
          <button type="button" class="line" :aria-expanded="expanded === row.id"
            @click="expanded = expanded === row.id ? undefined : row.id">
            <time :datetime="row.at">{{ when.format(new Date(row.at)) }}</time>
            <span class="actor"><b>{{ row.actor }}</b><small>{{ row.group || '全站' }}</small></span>
            <span class="action">{{ row.totals ? (row.action === 'budget' ? '批量设置额度' : '批量' + options.actions[row.action]) : options.actions[row.action] }}</span>
            <span class="change">
              <b v-if="row.target_id && !row.totals">{{ row.target || '#' + row.target_id }}</b>
              {{ summary(row) }}
            </span>
            <el-tag v-if="row.totals && Object.keys(row.totals).length > 1" class="status-tag" type="warning">
              {{ row.totals.applied ? '部分生效' : '待核对' }}
            </el-tag>
            <el-tag v-else class="status-tag" :type="colors[row.outcome]">{{ options.outcomes[row.outcome] }}</el-tag>
            <el-icon><ArrowRight /></el-icon>
          </button>
          <EventDetails v-if="expanded === row.id" :row="row" :outcomes="options.outcomes" :colors="colors" :when="when" />
        </article>
      </template>
    </div>
    <el-pagination v-model:current-page="page" :total="count" :page-size="20" layout="total, prev, pager, next" hide-on-single-page />
  </section>
</template>

<style scoped>
.events { container-type: inline-size; }
.events :deep(.page-toolbar-filters > :is(.el-input, .el-select)) { width: 100%; min-width: 0; }
@media (min-width: 769px) {
  .events :deep(.page-toolbar-filters) { display: grid; grid-template-columns: repeat(4, minmax(0,1fr)); }
  @container (min-width: 1020px) {
    .events :deep(.page-toolbar-filters) { grid-template-columns: repeat(7, minmax(0,1fr)); }
  }
}
.records { min-height: 140px; margin-top: 12px; font-variant-numeric: tabular-nums; }
.line { display: grid; align-items: center; gap: 12px; grid-template-columns: 140px 1fr 112px 2.2fr 100px 16px; }
.header, small, time { color: var(--lab-text-3); font-size: var(--lab-caption); }
.header { padding: 8px; }
button {
  width: 100%; border: 0; background: none; cursor: pointer; text-align: left; color: inherit; font: inherit;
  padding: 16px 8px; overflow-wrap: anywhere; border-top: 1px solid var(--lab-border);
}
button:hover, button[aria-expanded=true] { background: var(--lab-bg-subtle); }
button[aria-expanded=true] .el-icon { transform: rotate(90deg); }
small { display: block; padding-top: 4px; }
.change { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.change b { margin-right: 8px; }
.el-tag { justify-self: start; }
@container (max-width: 820px) {
  .header { display: none; }
  .line { grid-template-columns: 1fr auto 16px; gap: 8px; padding-inline: 0; }
  time { grid-column: 1; }
  .el-tag { grid-area: 1 / 2; justify-self: end; }
  .line .el-icon { grid-area: 1 / 3; }
  .actor { grid-column: 1; }
  .action { grid-area: 2 / 2 / 3 / 4; }
  .change { grid-column: 1 / -1; white-space: normal; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
}
</style>
