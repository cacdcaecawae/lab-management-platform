<script setup lang="ts">
import { computed } from 'vue'
import type { WeeklyReport } from '@/api/types'
import { useAuthStore } from '@/stores/auth'

const { report } = defineProps<{ report: WeeklyReport }>()
const auth = useAuthStore()
const links = computed(() => [
  ...report.experiments.map(x => ({
    text: `实验 ${x.code} ${x.title}`,
    to: { name: 'experiment-edit', params: { id: x.id } },
  })),
  ...report.datasets.map(x => ({
    text: `数据 ${x.code} ${x.name}${x.version ? ` @ ${x.version.slice(0, 12)}` : ''}${x.changed ? '（提交后有新增）' : ''}`,
    to: { name: 'dataset-detail', params: { id: x.id }, query: x.version ? { version: x.version } : {} },
  })),
  ...report.runs.map(x => ({
    text: `处理 ${x.code} ${x.title}`,
    to: { name: 'run-edit', params: { id: x.id } },
  })),
])
</script>

<template>
  <template v-for="link in links" :key="link.to.name + link.to.params.id">
    <RouterLink v-if="auth.showModule('experiments', link.to.name)" :to="link.to">{{ link.text }}</RouterLink>
    <span v-else>{{ link.text }}</span>
  </template>
  <span v-if="!links.length" class="muted">无</span>
</template>
