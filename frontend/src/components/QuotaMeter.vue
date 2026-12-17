<script setup lang="ts">
import { computed } from 'vue'
import { formatUSD } from '@/utils/format'

const props = defineProps<{
  quota: { amount: number; used: number | null }
}>()
const ratio = computed(() => Math.min(100, (props.quota.used ?? 0) / props.quota.amount * 100))
</script>

<template>
  <div class="quota">
    <div><b>{{ formatUSD(quota.used) }}</b> / {{ formatUSD(quota.amount) }}</div>
    <el-progress v-if="quota.used != null" :percentage="ratio" :show-text="false" aria-label="额度使用比例"
      :status="ratio >= 100 ? 'exception' : ratio >= 80 ? 'warning' : undefined" />
  </div>
</template>

<style scoped>
.quota { display: grid; gap: 8px; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
</style>
