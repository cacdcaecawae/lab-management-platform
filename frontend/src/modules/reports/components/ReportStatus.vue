<script setup lang="ts">
import { computed } from 'vue'
import type { WeeklyReport } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import StatusTag from '@/components/StatusTag.vue'

// Handed in is 已提交 for its owner and 未看 for the advisor who still has to read it.
const props = defineProps<{ report: WeeklyReport }>()
const auth = useAuthStore()
const unread = computed(() => auth.isAdvisor && props.report.owner.id !== auth.user?.id && props.report.status === 'submitted')
</script>

<template>
  <el-tag v-if="unread" class="status-tag usage-chip unread" disable-transitions>未看</el-tag>
  <StatusTag v-else :status="report.status" />
</template>

<style scoped>
/* the purple of what is left to read on the week page */
.unread.el-tag {
  --usage-color: var(--lab-mod-reporting);
  display: inline-flex;
  padding: 0 7px;
  border-radius: var(--lab-radius-sm);
  font-weight: 500;
}
</style>
