<script setup lang="ts">
import { computed } from 'vue'
import { ChatLineSquare, Document } from '@element-plus/icons-vue'
import type { WeeklyReport } from '@/api/types'
import { formatTime } from '@/utils/format'
import { reportsApi } from '../api'
import { dayLabel, isLate, saturday } from '../week'
import PageOutline from './PageOutline.vue'
import PersonMark from './PersonMark.vue'
import ReportStatus from './ReportStatus.vue'

// One report as a picture of its result and what was done, named by its owner, by its week, or not at all.
const props = defineProps<{ report: WeeklyReport; by?: 'person' | 'week' }>()
const pack = computed(() => props.report.package)
const late = computed(() => isLate(props.report))
const topics = computed(() => pack.value?.topics.join('\n') || pack.value?.name)
const said = computed(() => props.report.feedback.some((f) => f.content))
const NO_PICTURE = { waiting: '', failed: '无法预览', none: '没有 PPT', ready: '' }
</script>

<template>
  <RouterLink class="report-card" :class="{ compact: !pack }" :to="{ name: 'report-edit', params: { id: report.id } }">
    <span class="picture">
      <img v-if="pack?.preview === 'ready'" :src="reportsApi.pageUrl(pack.id, 0)" alt="" loading="lazy" />
      <PageOutline v-else-if="pack?.preview === 'waiting'" busy class="outline" />
      <span v-else class="no-picture"><el-icon><Document /></el-icon>{{ pack ? NO_PICTURE[pack.preview] : '文字周报' }}</span>
    </span>
    <span class="words">
      <span v-if="by" class="line" :class="by">
        <PersonMark v-if="by === 'person'" :person="report.owner" :size="28" />
        <strong>{{ by === 'person' ? report.owner.name : dayLabel(saturday(report.week_start)) }}</strong>
        <span v-if="by === 'person'" class="field">{{ pack?.direction }}</span>
        <span class="tags">
          <el-icon v-if="by === 'week' && said" class="said" role="img" aria-label="有评语"><ChatLineSquare /></el-icon>
          <el-tag v-if="late" class="status-tag" type="warning" disable-transitions>迟交</el-tag>
          <ReportStatus v-if="by === 'week'" :report="report" />
        </span>
      </span>
      <span v-if="topics" class="topics">{{ topics }}</span>
      <time v-if="!pack && report.submitted_at" class="submitted" :datetime="report.submitted_at" :aria-label="`提交于 ${formatTime(report.submitted_at)}`">
        {{ formatTime(report.submitted_at) }}
      </time>
    </span>
  </RouterLink>
</template>

<style scoped>
.report-card {
  display: flex;
  min-width: 0;
  flex-direction: column;
  overflow: hidden;
  border-radius: var(--lab-radius-lg);
  background: var(--lab-bg-card);
  box-shadow: var(--lab-shadow-card);
  color: var(--lab-text);
  text-decoration: none;
  transition: box-shadow 0.18s, transform 0.18s;
}
.report-card:hover {
  box-shadow: var(--lab-shadow-card), var(--lab-composer-shadow);
  text-decoration: none;
  transform: translateY(-2px);
}
.report-card:focus-visible {
  outline: 2px solid var(--el-color-primary);
  outline-offset: 3px;
}
.picture {
  display: block;
  padding-top: 8px;
  overflow: hidden;
  border-bottom: 1px solid var(--lab-border);
}
.picture img {
  display: block;
  width: 100%;
  aspect-ratio: 2 / 1;
  object-fit: cover;
}
.outline,
.no-picture {
  aspect-ratio: 2 / 1;
  margin-top: -8px;
  padding-top: 8px;
}
.no-picture {
  display: flex;
  background: var(--lab-bg-subtle);
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  color: var(--lab-text-3);
  font-size: var(--lab-caption);
}
.no-picture .el-icon {
  font-size: var(--lab-icon-lg);
}
.words {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 8px;
  padding: 14px 16px 16px;
}
.line {
  display: flex;
  min-height: 28px;
  align-items: center;
  gap: 8px;
}
.line.week {
  flex-wrap: wrap;
}
.line strong {
  flex: none;
  font-size: var(--lab-heading);
  font-weight: 600;
}
.field {
  overflow: hidden;
  color: var(--lab-text-3);
  font-size: var(--lab-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tags {
  display: flex;
  flex: none;
  align-items: center;
  gap: 8px;
  margin-left: auto;
}
.topics {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
  min-height: 3.1em; /* two lines: most rows of cards are equally high */
  color: var(--lab-text-2);
  line-height: 1.55;
  overflow-wrap: anywhere;
  white-space: pre-line; /* one piece of work on each line */
}
.said {
  color: var(--lab-mod-reporting);
  font-size: var(--el-font-size-large);
}
.report-card.compact {
  display: grid;
  grid-template-columns: 78px minmax(0, 1fr);
  align-items: center;
  align-self: start;
  padding: 16px;
}
.compact .picture { padding: 0; border: 0; border-radius: var(--lab-radius); }
.compact .no-picture {
  aspect-ratio: auto;
  padding: 10px 0;
  margin: 0;
  gap: 4px;
  color: color-mix(in srgb, var(--lab-mod-reporting) 72%, var(--lab-text));
  background: color-mix(in srgb, var(--lab-mod-reporting) 9%, var(--lab-bg-card));
}
.compact .words { padding: 0 0 0 14px; }
.submitted { font-size: var(--lab-caption); color: var(--lab-text-3); }
@media (max-width: 768px) {
  .report-card.compact { padding: 0; grid-template-columns: 68px minmax(0, 1fr); }
  .report-card {
    display: grid;
    grid-template-columns: 116px minmax(0, 1fr);
    border-radius: 0;
    box-shadow: none;
  }
  .report-card:hover {
    box-shadow: none;
    transform: none;
  }
  .picture {
    align-self: start;
    padding-top: 3px;
    margin-top: 2px;
    border: 1px solid var(--lab-border);
    border-radius: var(--lab-radius);
  }
  .outline,
  .no-picture {
    margin-top: -3px;
    padding-top: 3px;
  }
  .no-picture {
    gap: 2px;
  }
  .no-picture .el-icon {
    font-size: var(--lab-title);
  }
  .topics {
    min-height: 0;
  }
  .words {
    gap: 4px;
    padding: 0 0 0 14px;
  }
  /* no room beside 迟交 and 已阅; the report itself has the comments */
  .said,
  .line :deep(.person) {
    display: none;
  }
  .tags,
  .line {
    gap: 6px;
  }
}
</style>
