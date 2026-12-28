<script setup lang="ts">
import { computed } from 'vue'
import { Monitor, Moon, Sunny } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'
import { theme } from './theme'

defineProps<{ folded?: boolean }>()
const looks = [
  { value: 'system', label: '系统', icon: Monitor },
  { value: 'light', label: '日间', icon: Sunny },
  { value: 'dark', label: '黑色', icon: Moon },
] as const
const look = computed(() => looks.findIndex((l) => l.value === theme.value))
</script>

<template>
  <!-- folded there is room for one: it shows the look in use, a click takes the next -->
  <div class="look" :class="{ one: folded }">
    <IconButton v-if="folded" :icon="looks[look]!.icon" :label="'外观：' + looks[look]!.label" placement="top" @click="theme = looks[(look + 1) % 3]!.value" />
    <el-radio-group v-else v-model="theme" aria-label="外观">
      <el-radio-button v-for="l in looks" :key="l.value" :value="l.value" :title="l.label">
        <el-icon><component :is="l.icon" /></el-icon><span>{{ l.label }}</span>
      </el-radio-button>
    </el-radio-group>
  </div>
</template>

<style scoped>
.look.one {
  display: grid;
  place-items: center;
}
.look .el-radio-group {
  display: flex;
  flex-wrap: nowrap;
}
.look .el-radio-button {
  flex: 1;
}
.look :deep(.el-radio-button__inner) {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  width: 100%;
  height: 32px;
  padding: 0;
  font-size: var(--lab-caption);
}
.look .el-icon {
  font-size: var(--lab-heading);
}
.look :deep(.is-active .el-icon) {
  color: var(--lab-selected-fg);
}
</style>
