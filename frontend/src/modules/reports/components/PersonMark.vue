<script setup lang="ts">
import type { UserBrief } from '@/api/types'

// The same coloured initial as on the members' page.
withDefaults(defineProps<{ person: UserBrief; size?: number }>(), { size: 32 })
</script>

<template>
  <el-avatar class="person" :size="size" aria-hidden="true" :style="{ '--tone': `var(--lab-chart-${1 + person.id % 6})` }">{{ person.name.slice(0, 1) }}</el-avatar>
</template>

<style scoped>
.person {
  flex: none;
  background: color-mix(in srgb, var(--tone) 14%, var(--lab-bg-card));
  color: color-mix(in srgb, var(--tone) 70%, var(--lab-text));
  font-weight: 600;
}
</style>
