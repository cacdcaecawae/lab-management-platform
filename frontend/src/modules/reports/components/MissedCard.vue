<script setup lang="ts">
import { ref } from 'vue'
import type { UploadFile } from 'element-plus'
import { Close, Upload } from '@element-plus/icons-vue'
import type { WeeklyReport } from '@/api/types'
import IconButton from '@/components/IconButton.vue'
import PageOutline from './PageOutline.vue'
import { ACCEPT, packageOf, useHandIn } from '../handIn'
import { dayLabel, saturday } from '../week'

// A week without a report: the outline of a page among the others. A package picked or dropped here is that week's,
// whatever date its name has, and the card fills in place.
const props = defineProps<{ week: string }>()
const emit = defineEmits<{ saved: [report: WeeklyReport] }>()
const { percent, handIn, cancel } = useHandIn((r) => emit('saved', r))
const name = ref('')
function choose(picked: UploadFile) {
  const file = packageOf(picked)
  if (!file) return
  name.value = file.name
  void handIn(props.week, file)
}
</script>

<template>
  <div class="missed" :class="{ sending: percent !== null }">
    <el-upload class="take" drag :accept="ACCEPT" :auto-upload="false" :show-file-list="false" :disabled="percent !== null" :on-change="choose">
      <PageOutline class="page">
        <span class="put">
          <el-progress v-if="percent !== null" type="circle" :percentage="percent" :width="64" :stroke-width="5" color="var(--lab-mod-reporting)" />
          <el-icon v-else role="img" aria-label="上传"><Upload /></el-icon>
        </span>
      </PageOutline>
      <span class="words">
        <span class="line"><strong>{{ dayLabel(saturday(week)) }}</strong><el-tag class="status-tag" :type="percent === null ? 'info' : 'primary'" disable-transitions>{{ percent === null ? '未提交' : '上传中' }}</el-tag></span>
        <span class="name">{{ percent === null ? '' : name }}</span>
      </span>
    </el-upload>
    <IconButton v-if="percent !== null && percent < 100" class="cancel" :icon="Close" label="取消上传" @click="cancel" />
  </div>
</template>

<style scoped>
.missed {
  position: relative;
}
.missed,
.take,
.missed :deep(.el-upload) {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
}
.missed :deep(.el-upload) {
  align-items: stretch;
  border-radius: var(--lab-radius-lg);
}
.missed :deep(.el-upload:focus-visible) {
  outline: 2px solid var(--el-color-primary);
  outline-offset: 3px;
}
.missed :deep(.el-upload-dragger) {
  display: flex;
  overflow: hidden;
  flex: 1;
  flex-direction: column;
  padding: 0;
  border: 0;
  border-radius: var(--lab-radius-lg);
  background: var(--lab-bg-card);
  box-shadow: var(--lab-shadow-card);
  color: var(--lab-text);
  text-align: left;
  transition: box-shadow 0.18s, transform 0.18s;
}
.missed :deep(.el-upload-dragger:hover),
.missed :deep(.el-upload-dragger.is-dragover) {
  box-shadow: 0 0 0 1px var(--lab-mod-reporting), 0 10px 28px color-mix(in srgb, var(--lab-mod-reporting) 20%, transparent);
}
.missed:not(.sending) :deep(.el-upload-dragger:hover) {
  transform: translateY(-2px);
}
/* the measures of a report's picture, so the dates of a row are on one line */
.page {
  box-sizing: content-box;
  flex: none;
  aspect-ratio: 2 / 1;
  padding-top: 8px;
  border-bottom: 1px solid var(--lab-border);
}
.put {
  position: relative;
  display: flex;
  width: 64px;
  height: 64px;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: var(--lab-bg-card);
  box-shadow: 0 6px 20px color-mix(in srgb, var(--lab-mod-reporting) 28%, transparent);
  transition: background-color 0.18s, color 0.18s;
}
.put > .el-icon {
  font-size: var(--lab-stat);
}
.put :deep(.el-progress__text) {
  color: var(--lab-text);
  font-size: var(--lab-caption) !important; /* the component writes its own size and a slower ring inline */
  font-weight: 600;
}
.put :deep(.el-progress-circle__path) {
  transition: stroke-dasharray 0.12s linear !important;
}
.missed :deep(.el-upload-dragger:hover) .put:has(> .el-icon),
.missed :deep(.el-upload-dragger.is-dragover) .put:has(> .el-icon) {
  background: var(--lab-mod-reporting);
  color: var(--lab-bg-card);
}
.words {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 14px 16px 16px;
}
.line {
  display: flex;
  min-height: 28px;
  align-items: center;
  gap: 4px 6px;
}
.line strong {
  flex: none;
}
.line .el-tag {
  margin-left: auto;
}
.missed :deep(.cancel) {
  position: absolute;
  top: 10px;
  right: 10px;
  background: var(--lab-bg-card);
}
strong {
  font-size: var(--lab-heading);
  font-weight: 600;
}
.name {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  min-height: 3.1em; /* as high as the two lines of text on the other cards */
  color: var(--lab-text-2);
  line-height: 1.55;
  overflow-wrap: anywhere;
}
@media (max-width: 768px) {
  .missed :deep(.el-upload-dragger) {
    display: grid;
    grid-template-columns: 116px minmax(0, 1fr);
    align-items: center;
    border-radius: var(--lab-radius);
    box-shadow: none;
  }
  .missed.sending :deep(.el-upload-dragger:hover),
  .missed:not(.sending) :deep(.el-upload-dragger:hover) {
    box-shadow: none;
    transform: none;
  }
  .page {
    box-sizing: border-box;
    padding-top: 0;
    border: 1px solid color-mix(in srgb, var(--lab-mod-reporting) 24%, var(--lab-border));
    border-radius: var(--lab-radius);
  }
  .put {
    width: 40px;
    height: 40px;
  }
  .put > .el-icon {
    font-size: var(--el-font-size-large);
  }
  .put :deep(.el-progress) {
    zoom: 0.625;
  }
  .words {
    gap: 4px;
    padding: 0 0 0 14px;
  }
  .line {
    flex-wrap: wrap;
  }
  .sending .words {
    padding-right: 40px;
  }
  .missed :deep(.cancel) {
    top: 0;
    right: 0;
    bottom: 0;
    margin-block: auto;
  }
  .name {
    min-height: 0;
  }
}
</style>
