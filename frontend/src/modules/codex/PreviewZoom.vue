<script setup lang="ts">
import { ZoomIn, ZoomOut } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'

// scale: 1 is the file's own size. fitted: it follows the size of the panel.
defineProps<{ scale: number; fitted: boolean }>()
defineEmits<{ zoom: [factor: number]; fit: [] }>()
</script>

<template>
  <div class="zoom" role="group" aria-label="预览缩放">
    <IconButton :icon="ZoomOut" label="缩小" @click="$emit('zoom', .8)" />
    <button type="button" :aria-label="'当前 ' + Math.round(scale * 100) + '%，适应窗口'" title="适应窗口" :disabled="fitted"
      @click="$emit('fit')">{{ Math.round(scale * 100) }}%</button>
    <IconButton :icon="ZoomIn" label="放大" @click="$emit('zoom', 1.25)" />
  </div>
</template>

<style scoped>
.zoom { display: flex; justify-content: center; align-items: center; font-variant-numeric: tabular-nums; }
button[title] { font: inherit; font-size: var(--lab-caption); color: var(--lab-text-2); min-height: 36px; min-width: 50px;
  border: none; border-radius: var(--lab-radius); background: none; cursor: pointer; }
button[title]:disabled { cursor: default; }
button[title]:enabled:hover { background: var(--lab-bg-subtle); }
</style>
