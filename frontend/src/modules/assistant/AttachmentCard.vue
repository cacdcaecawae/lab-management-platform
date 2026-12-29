<script setup lang="ts">
import { Close, Document } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'
import { formatSize } from '@/utils/format'
import { isImage, previewUrl, type Attachment } from './api'

defineProps<{ file: Attachment; removable?: boolean }>()
defineEmits<{ open: []; remove: [] }>()
</script>

<template>
  <div class="attachment">
    <button type="button" class="open" :aria-label="'预览 ' + file.name" :title="file.name" @click="$emit('open')">
      <img v-if="file.pages || isImage(file)" :src="previewUrl(file)" loading="lazy" alt="" />
      <el-icon v-else class="icon"><Document /></el-icon>
      <span>
        <strong>{{ file.name }}</strong>
        <small>{{ formatSize(file.size) }}{{ file.pages ? ' · 预览 ' + file.pages + ' 页' : '' }}</small>
        <small v-if="file.truncated" class="warning">仅发送前 48,000 字</small>
      </span>
    </button>
    <IconButton v-if="removable" :icon="Close" :label="'移除 ' + file.name" @click="$emit('remove')" />
  </div>
</template>

<style scoped>
.attachment {
  display: flex;
  align-items: center;
  background: var(--lab-bg-card);
  border-radius: var(--lab-radius-inner);
  border: 1px solid var(--lab-border);
  padding: 4px;
  max-width: 100%;
  box-sizing: border-box;
}
.attachment:hover { border-color: var(--el-color-primary-light-3); }
.open {
  display: flex;
  flex: 1;
  align-items: center;
  gap: 12px;
  border: 0;
  background: transparent;
  color: var(--lab-text);
  padding: 4px;
  min-width: 0;
  text-align: left;
  font: inherit;
  cursor: pointer;
}
.open span { min-width: 0; }
.open strong, small {
  display: block;
  max-width: 176px;
  white-space: normal;
  overflow-wrap: anywhere;
}
.open strong { font-weight: 500; }
img, .icon {
  flex: none;
  width: 52px;
  height: 68px;
  object-fit: contain;
  border-radius: 4px;
  box-shadow: var(--lab-shadow-card);
  border: 1px solid var(--lab-border);
}
.icon { color: var(--lab-link); font-size: var(--lab-display); }
small { color: var(--lab-text-3); font-size: var(--lab-caption); margin-top: 4px; }
.warning { color: var(--el-color-warning); }
</style>
