<script setup lang="ts">
import { ZoomIn, ZoomOut } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'

const zoom = defineModel<number>({ required: true })
</script>

<template>
  <div class="zoom" role="group" aria-label="预览缩放">
    <IconButton :icon="ZoomOut" label="缩小" :disabled="zoom <= 50" @click="zoom -= 25" />
    <button type="button" :aria-label="'当前 ' + zoom + '%，重置缩放'" title="重置缩放" @click="zoom = 100">{{ zoom }}%</button>
    <IconButton :icon="ZoomIn" label="放大" :disabled="zoom >= 300" @click="zoom += 25" />
  </div>
</template>

<style scoped>
.zoom { display: flex; justify-content: center; align-items: center; font-variant-numeric: tabular-nums; }
button[title] { font: inherit; font-size: var(--lab-caption); color: var(--lab-text-2); min-height: 36px; min-width: 50px;
  border: none; border-radius: var(--lab-radius); background: none; cursor: pointer; }
button[title]:hover { background: var(--lab-bg-subtle); }
</style>
