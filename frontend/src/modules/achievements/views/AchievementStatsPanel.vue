<script setup lang="ts">
import { reactive } from 'vue'
import { useStatsQuery } from '@/composables/useStatsQuery'
import StatsFeedback from '@/components/StatsFeedback.vue'
import { achievementStatsApi, type AchievementStatsQuery } from '@/modules/achievements/api'
import { ACHIEVEMENT_STATUS_LABELS, ACHIEVEMENT_TYPE_LABELS } from '@/utils/format'
import { Download } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'
import PageToolbar from '@/components/PageToolbar.vue'

const groups = { formal: '正式成果（按类型）', all: '全部状态', ...ACHIEVEMENT_STATUS_LABELS }
const filters = reactive<AchievementStatsQuery>({ status: 'formal' })
const { result, issue, retry } = useStatsQuery(
  filters,
  achievementStatsApi,
  ({ year_from, year_to }) => year_from && year_to && year_from > year_to ? '结束年份不能早于开始年份' : undefined,
  (current, previous) => current.year_from !== previous.year_from || current.year_to !== previous.year_to,
)
</script>

<template>
  <section aria-label="成果统计">
    <PageToolbar class="stats-toolbar" :foldable="false">
      <div class="years">
        <el-input-number v-model="filters.year_from" :min="1" :max="9999" :precision="0" placeholder="起始年份" aria-label="起始年份" :controls="false" />
        <el-input-number v-model="filters.year_to" :min="1" :max="9999" :precision="0" placeholder="结束年份" aria-label="结束年份" :controls="false" />
      </div>
      <el-select v-model="filters.status" aria-label="状态">
        <el-option v-for="(label, value) in groups" :key="value" :label="label" :value="value" />
      </el-select>
      <template #actions>
        <IconButton :icon="Download" label="导出当前统计 Excel" :tag="result ? 'a' : 'button'" :disabled="!result" :href="result?.exportUrl" />
      </template>
    </PageToolbar>
    <StatsFeedback v-if="!result" :issue="issue" @retry="retry" />
    <template v-else>
      <p>全组去重总计：{{ result.data.total.total }} 项</p>
      <h3>按年份</h3>
      <el-table empty-text="暂无成果" :data="result.data.by_year">
        <el-table-column prop="year" label="年份" />
        <el-table-column v-for="(label, key) in ACHIEVEMENT_TYPE_LABELS" :key="key" :prop="key" :label="label" />
        <el-table-column prop="total" label="合计" />
      </el-table>
      <h3>按成员</h3>
      <el-table empty-text="暂无成果" :data="result.data.by_member">
        <el-table-column prop="user.name" label="成员" />
        <el-table-column prop="user.id" label="成员 ID" />
        <el-table-column v-for="(label, key) in ACHIEVEMENT_TYPE_LABELS" :key="key" :prop="key" :label="label" />
        <el-table-column prop="total" label="合计" />
      </el-table>
    </template>
  </section>
</template>

<style scoped>
.years {
  display: flex;
  gap: 8px;
}
@media (max-width: 768px) {
  .stats-toolbar :deep(.page-toolbar-filters) {
    display: contents;
  }
  .years {
    flex: 1 1 100%;
  }
  .years .el-input-number,
  .stats-toolbar .el-select {
    flex: 1;
    min-width: 0;
  }
  .stats-toolbar :deep(.page-toolbar-actions) {
    flex-basis: auto;
  }
}
</style>
