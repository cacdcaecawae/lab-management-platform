<script setup lang="ts">
import { computed, reactive, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { bookingFilters, listQuery } from '../bookingScope'
import { bookingsApi } from '../api'
import type { Booking, Equipment } from '@/api/types'
import { usePagedList } from '@/composables/usePagedList'
import { BOOKING_KIND_LABELS, CONDITION_LABELS, formatPeriod } from '@/utils/format'
import { phone } from '@/layouts/phone'
import { useAuthStore } from '@/stores/auth'
import PageToolbar from '@/components/PageToolbar.vue'

// The bookings page's 列表: every booking, newest first, paged (the calendar only fetches the weeks on screen).
// ?pending=1 comes from the workbench (待登记使用 → 全部).
const props = defineProps<{ equipment: Equipment[]; projectName?: string }>()
const emit = defineEmits<{ open: [booking: Booking] }>()
const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const filters = reactive(bookingFilters(route.query))
// As on 实验 / 数据处理: a project filter from a project's 资产 must not keep scoping the list once Projects closes.
const dropHiddenProject = () => { if (!auth.showModule('projects')) filters.project = '' }
dropHiddenProject()
watch(() => auth.showModule('projects'), dropHiddenProject)
watch(() => route.query, (query) => {
  if (query.view === 'list') Object.assign(filters, bookingFilters(query))
  dropHiddenProject()
})
watch(filters, () => {
  if (route.query.view === 'list') void router.replace({ query: { ...route.query, ...listQuery(filters) } })
})
const dates = computed({
  get: () => (filters.from && filters.to ? [filters.from, filters.to] : null),
  set: (range: string[] | null) => Object.assign(filters, { from: range?.[0] ?? '', to: range?.[1] ?? '' }),
})
const { items, count, page, pageSize, loading, load } = usePagedList(bookingsApi.page, filters)
// Django's start_at__date uses Asia/Shanghai. Check the selected dates (the browser may observe DST).
const differentZone = computed(() => [filters.from, filters.to].some((date) =>
  date && new Date(`${date}T12:00:00`).getTimezoneOffset() !== -8 * 60,
))
defineExpose({ load })
const toReport = (b: Booking) => b.kind === 'use' && !b.report && new Date(b.end_at).getTime() <= Date.now()
</script>

<template>
  <p v-if="differentZone" class="zone-note">按北京时间筛选，时段显示本地时间。</p>
  <PageToolbar>
    <el-tag v-if="filters.project" class="project" closable @close="filters.project = ''">
      <span :title="projectName">项目 · {{ projectName || `#${filters.project}` }}</span>
    </el-tag>
    <el-checkbox v-model="filters.mine" :true-value="1" false-value="">只看我的</el-checkbox>
    <el-checkbox v-model="filters.pending" :true-value="1" false-value="">待登记</el-checkbox>
    <el-select v-model="filters.equipment" placeholder="全部设备" aria-label="设备" clearable filterable>
      <el-option v-for="e in props.equipment" :key="e.id" :label="`${e.code} ${e.name}`" :value="e.id" />
    </el-select>
    <el-date-picker v-model="dates" type="daterange" :single-panel="phone" value-format="YYYY-MM-DD" start-placeholder="开始日期从" end-placeholder="到" />
  </PageToolbar>
  <el-table v-loading="loading" :data="items" empty-text="暂无预约" row-class-name="clickable" @row-click="(row: Booking) => emit('open', row)">
    <el-table-column label="时间" min-width="190">
      <template #default="{ row }">
        <el-button link type="primary" @click.stop="emit('open', row as Booking)">{{ formatPeriod(row.start_at, row.end_at) }}</el-button>
      </template>
    </el-table-column>
    <el-table-column label="设备" min-width="140">
      <template #default="{ row }"><span class="code">{{ row.equipment.code }}</span> {{ row.equipment.name }}</template>
    </el-table-column>
    <el-table-column label="预约人" min-width="80">
      <template #default="{ row }">{{ row.user.name }}</template>
    </el-table-column>
    <el-table-column label="类型" min-width="70">
      <template #default="{ row }">{{ BOOKING_KIND_LABELS[row.kind] }}</template>
    </el-table-column>
    <el-table-column label="使用登记" min-width="110">
      <template #default="{ row }">
        <template v-if="row.report">{{ CONDITION_LABELS[row.report.condition] }}</template>
        <el-tag v-else-if="toReport(row as Booking)" class="status-tag" type="warning" disable-transitions>待登记</el-tag>
        <span v-if="row.planned_end_at" class="muted">提前结束</span>
      </template>
    </el-table-column>
    <el-table-column prop="purpose" label="用途" min-width="140" show-overflow-tooltip />
  </el-table>
  <el-pagination
    v-model:current-page="page"
    class="pager"
    layout="total, prev, pager, next"
    :total="count"
    :page-size="pageSize"
    hide-on-single-page
  />
</template>

<style scoped>
.project {
  max-width: 100%;
}
.zone-note {
  margin: 0 0 8px;
  color: var(--lab-text-3);
  font-size: var(--el-font-size-small);
}
.project :deep(.el-tag__content) {
  overflow: hidden;
  text-overflow: ellipsis;
}
.muted {
  margin-left: 6px;
  color: var(--lab-text-3);
}
</style>
