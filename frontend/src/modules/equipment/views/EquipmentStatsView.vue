<script setup lang="ts">
import { reactive } from 'vue'
import { useStatsQuery } from '@/composables/useStatsQuery'
import StatsFeedback from '@/components/StatsFeedback.vue'
import { usageStatsApi, type UsageStatsQuery } from '../api'
import { Download } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'
import PageToolbar from '@/components/PageToolbar.vue'

const month = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit' })
  .formatToParts(new Date())
const year = Number(month.find((part) => part.type === 'year')?.value)
const monthNumber = Number(month.find((part) => part.type === 'month')?.value)
const dateKey = (y: number, m: number) => `${y}-${String(m).padStart(2, '0')}-01`
const filters = reactive<UsageStatsQuery>({
  from: dateKey(year, monthNumber),
  to: dateKey(monthNumber === 12 ? year + 1 : year, monthNumber === 12 ? 1 : monthNumber + 1),
  by: 'equipment',
})
const groups = { equipment: '按设备', user: '按人员', project: '按项目', month: '按月份' }
const { result, issue, retry } = useStatsQuery(filters, usageStatsApi, ({ from, to }) => {
  if (!from || !to || from >= to) return '结束日期须晚于开始日期'
  if (Date.parse(to) - Date.parse(from) > 366 * 86_400_000) return '统计区间不能超过 366 天'
})
</script>

<template>
  <el-card class="card">
    <PageToolbar>
      <el-date-picker v-model="filters.from" type="date" value-format="YYYY-MM-DD" placeholder="开始日期" aria-label="开始日期" :clearable="false" />
      <el-date-picker v-model="filters.to" type="date" value-format="YYYY-MM-DD" placeholder="结束日期（不含）" aria-label="结束日期（不含）" :clearable="false" />
      <el-select v-model="filters.by" aria-label="分组">
        <el-option v-for="(label, value) in groups" :key="value" :label="label" :value="value" />
      </el-select>
      <template #actions>
        <IconButton :icon="Download" label="导出当前结果 Excel" :tag="result ? 'a' : 'button'" :disabled="!result" :href="result?.exportUrl" />
      </template>
    </PageToolbar>
    <StatsFeedback v-if="!result" :issue="issue" @retry="retry" />
    <p v-if="result" class="range">{{ result.query.from }} 至 {{ result.query.to }}（不含），{{ groups[result.query.by] }}统计</p>
    <el-table v-if="result" empty-text="暂无使用记录" :data="result.data">
      <el-table-column prop="key.label" label="分组" min-width="140" />
      <el-table-column label="预约小时" prop="booked_hours" sortable min-width="110">
        <template #default="{ row }">{{ row.booked_hours.toFixed(2) }}</template>
      </el-table-column>
      <el-table-column label="已登记预约小时" prop="reported_hours" sortable min-width="155">
        <template #default="{ row }">{{ row.reported_hours.toFixed(2) }}</template>
      </el-table-column>
      <el-table-column prop="bookings" label="预约数" min-width="90" />
      <el-table-column prop="abnormal" label="异常数" min-width="90" />
    </el-table>
  </el-card>
</template>

<style scoped>
.range {
  margin: 0 0 8px;
  color: var(--lab-text-3);
  font-size: var(--el-font-size-small);
}
</style>
