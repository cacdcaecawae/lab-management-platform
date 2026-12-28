<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import type { UploadFile } from 'element-plus'
import { ChatLineSquare, Collection, Folder, Memo } from '@element-plus/icons-vue'
import type { Owed, WeeklyReport } from '@/api/types'
import { formatSize, formatTime, labDate } from '@/utils/format'
import { showError } from '@/utils/errors'
import StatusTag from '@/components/StatusTag.vue'
import CardGrid from './CardGrid.vue'
import PackageCard from './PackageCard.vue'
import PersonMark from './PersonMark.vue'
import ReplaceButton from './ReplaceButton.vue'
import TemplateButtons from './TemplateButtons.vue'
import { reportsApi } from '../api'
import { ACCEPT, FORMATS, packageOf, useHandIn } from '../handIn'
import { dateInName, dayLabel, monday, saturday, shift, weekLabel, weekOf } from '../week'

// The student's page: this week on top, the earlier ones below. A missed week takes its package in its own card.
const newest = monday(labDate())
const owed = ref<Owed>({ required: false, weeks: [], template: '' })

const reports = ref<WeeklyReport[] | null>(null)
const loading = ref(false)
let timer = 0
let turn = 0
onBeforeUnmount(() => { turn = -1; clearTimeout(timer) })
const waiting = () => reports.value?.some((r) => r.package?.preview === 'waiting')
async function load() {
  clearTimeout(timer)
  const mine = ++turn // a hand-in meanwhile asks again: this answer would not have it yet
  loading.value = true
  try {
    const [found, due] = await Promise.all([reportsApi.all(), reportsApi.owed()])
    if (mine !== turn) return
    reports.value = found
    owed.value = due
  } catch (e) {
    if (mine === turn && !waiting()) showError(e)
  } finally {
    if (mine === turn) {
      loading.value = false
      if (waiting()) timer = window.setTimeout(load, 3000) // after a failed answer too
    }
  }
}
void load()
const reportOf = (w: string) => reports.value?.find((r) => r.week_start === w && r.status !== 'draft') // an old draft is not handed in
const current = computed(() => reportOf(newest))
const missed = computed(() => owed.value.weeks.filter((w) => !reportOf(w)))
function saved(report: WeeklyReport) {
  reports.value = [report, ...(reports.value ?? []).filter((r) => r.week_start !== report.week_start)].sort((a, b) => b.week_start.localeCompare(a.week_start))
  void load()
}
const earlier = computed(() => (reports.value ?? []).filter((r) => r !== current.value))
const comments = computed(() => (reports.value ?? []).flatMap((r) => r.feedback.filter((f) => f.content).map((f) => ({ ...f, report: r }))).sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 3))
const OPTIONAL = ['02_数据', '03_图件', '04_代码', '05_其他附件']
const daysLeft = computed(() => Math.round((Date.parse(saturday(newest)) - Date.parse(labDate())) / 864e5))
const due = computed(() => daysLeft.value > 0 ? `还有 ${daysLeft.value} 天` : daysLeft.value === 0 ? '今天交' : `晚了 ${-daysLeft.value} 天`)

const file = ref<File | null>(null)
const format = computed(() => file.value?.name.split('.').pop()!.toLowerCase() ?? '')
const week = ref(newest) // where the chosen file goes: read from its name, open to change
const weeks = Array.from({ length: 8 }, (_, i) => shift(newest, -7 * i))
const { percent, handIn, cancel } = useHandIn((report) => { file.value = null; saved(report) })
function choose(picked: UploadFile) {
  const found = packageOf(picked)
  if (!found) return
  const date = dateInName(found.name)
  const named = date && weekOf(date)
  week.value = named && named < newest ? named : newest
  if (!weeks.includes(week.value)) weeks.push(week.value)
  file.value = found
}
</script>

<template>
  <div class="mine" :class="{ alone: !comments.length }">
    <el-card v-loading="loading && !reports" class="card hand-in">
      <div class="head">
        <el-icon class="usage-icon" aria-hidden="true"><Memo /></el-icon>
        <h1>本周周报</h1>
        <span class="date">{{ weekLabel(newest) }}截止</span>
        <StatusTag v-if="current" :status="current.status" />
        <el-tag v-else-if="reports && owed.required" class="status-tag" :type="daysLeft > 0 ? 'info' : 'warning'" disable-transitions>{{ due }}</el-tag>
        <TemplateButtons v-if="reports" v-model="owed.template" class="template" />
      </div>

      <div v-if="file" class="chosen">
        <span class="kinds" aria-hidden="true"><span :class="format">{{ format.toUpperCase() }}</span></span>
        <span class="name"><strong>{{ file.name }}</strong><span class="muted">{{ formatSize(file.size) }}</span></span>
        <div v-if="percent !== null" class="actions">
          <el-progress :percentage="percent" :stroke-width="10" color="var(--lab-mod-reporting)" />
          <el-button v-if="percent < 100" size="large" @click="cancel">取消</el-button>
        </div>
        <div v-else class="actions">
          <span>交到</span>
          <el-select v-model="week" size="large" aria-label="哪一周">
            <el-option v-for="w in weeks" :key="w" :value="w" :label="weekLabel(w) + (reportOf(w) ? ' · 已交' : '')" />
          </el-select>
          <el-button type="primary" size="large" @click="handIn(week, file)">{{ reportOf(week) ? '替换' : '提交' }}</el-button>
          <el-button size="large" @click="file = null">重选</el-button>
        </div>
      </div>

      <div v-else-if="current" class="handed">
        <PackageCard :report="current" />
        <div class="facts">
          <dl>
            <div><dt>提交时间</dt><dd>{{ formatTime(current.submitted_at) }}</dd></div>
            <div v-if="current.package"><dt>压缩包</dt><dd>{{ current.package.name }}<span class="muted">{{ formatSize(current.package.size) }}</span></dd></div>
            <div v-if="current.package"><dt>{{ current.package.available ? '压缩包保留到' : '压缩包已删除' }}</dt><dd>{{ dayLabel(current.package.kept_until) }}</dd></div>
            <div v-for="note in current.package?.notes" :key="note" class="note"><dt>提示</dt><dd>{{ note }}</dd></div>
          </dl>
          <ReplaceButton :week="newest" @saved="saved" />
        </div>
      </div>

      <el-upload v-else-if="reports" class="drop" drag :accept="ACCEPT" :auto-upload="false" :show-file-list="false" :on-change="choose">
        <span class="kinds"><span v-for="f in FORMATS" :key="f" :class="f">{{ f.toUpperCase() }}</span></span>
        <strong>把周报压缩包拖到这里</strong>
        <span class="el-button el-button--primary el-button--large">选择压缩包</span>
        <span class="folders">
          <span>必交<span class="usage-chip must"><el-icon><Folder /></el-icon>01_周报 · PPT</span></span>
          <span>可选<span v-for="f in OPTIONAL" :key="f" class="usage-chip"><el-icon><Folder /></el-icon>{{ f }}</span></span>
        </span>
      </el-upload>
      <el-result v-else-if="!loading" icon="warning" title="周报加载失败"><template #extra><el-button @click="load">重试</el-button></template></el-result>
    </el-card>

    <el-card v-if="comments.length" class="card comments">
      <h2><el-icon class="usage-icon small" aria-hidden="true"><ChatLineSquare /></el-icon>老师的评语</h2>
      <RouterLink v-for="c in comments" :key="c.id" :to="{ name: 'report-edit', params: { id: c.report.id } }">
        <PersonMark :person="c.author" />
        <span class="body"><span class="muted">{{ dayLabel(saturday(c.report.week_start)) }}</span><span class="text">{{ c.content }}</span></span>
      </RouterLink>
    </el-card>
  </div>

  <section v-if="earlier.length || missed.length">
    <h2><el-icon class="usage-icon small" aria-hidden="true"><Collection /></el-icon>以前的周报<span class="muted">{{ earlier.length + missed.length }} 周</span></h2>
    <CardGrid :reports="earlier" :missed="missed" by="week" :least="340" @saved="saved" />
  </section>
</template>

<style scoped>
.mine {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 340px;
  gap: 20px;
}
.mine.alone {
  grid-template-columns: minmax(0, 1fr);
}
.mine .card {
  margin: 0;
}
.hand-in {
  background-origin: border-box;
  background-image: linear-gradient(115deg, color-mix(in srgb, var(--lab-mod-reporting) 9%, var(--lab-bg-card)), var(--lab-bg-card) 46%);
}
.head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 12px;
  margin-bottom: 18px;
}
h1 {
  margin: 0;
  font-size: var(--lab-usage-value);
  font-weight: 600;
}
.date {
  color: var(--lab-text-2);
}
.template {
  margin-left: auto;
}
.usage-icon {
  --usage-color: var(--lab-mod-reporting);
}
/* nothing chosen, chosen, handed in: the same box, so the page below stays where it is */
.drop :deep(.el-upload-dragger),
.chosen {
  display: flex;
  box-sizing: border-box;
  min-height: 276px;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 18px 16px 20px;
  border: 2px dashed color-mix(in srgb, var(--lab-mod-reporting) 32%, var(--lab-border));
  border-radius: var(--lab-radius-lg);
  background: color-mix(in srgb, var(--lab-bg-card) 70%, transparent);
}
.chosen {
  border-style: solid;
}
.drop :deep(.el-upload-dragger:hover) {
  border-color: var(--lab-mod-reporting);
}
.drop strong {
  font-size: var(--lab-heading);
  font-weight: 600;
}
.kinds {
  display: flex;
  height: 92px;
  align-items: center;
  justify-content: center;
}
/* The formats as three sheets, fanned. */
.kinds span {
  --kind: var(--lab-mod-reporting);
  position: relative;
  display: flex;
  box-sizing: border-box;
  width: 60px;
  height: 78px;
  align-items: flex-end;
  justify-content: center;
  margin: 0 -5px;
  padding-bottom: 12px;
  border: 1px solid color-mix(in srgb, var(--kind) 34%, var(--lab-bg-card));
  border-radius: 10px 20px 10px 10px;
  background: linear-gradient(160deg, var(--lab-bg-card), color-mix(in srgb, var(--kind) 22%, var(--lab-bg-card)));
  box-shadow: 0 6px 16px color-mix(in srgb, var(--kind) 18%, transparent);
  color: color-mix(in srgb, var(--kind) 78%, var(--lab-text));
  font-size: var(--lab-caption);
  font-weight: 700;
  transition: transform 0.2s;
}
.kinds span::before {
  position: absolute;
  top: 16px;
  left: 12px;
  width: 24px;
  height: 14px;
  border-block: 3px solid color-mix(in srgb, var(--kind) 40%, var(--lab-bg-card));
  content: '';
}
.kinds .zip {
  --kind: var(--lab-mod-research);
}
.kinds .rar {
  --kind: var(--lab-mod-lab);
}
.drop .kinds span:first-child {
  transform: translateY(4px) rotate(-10deg);
}
.drop .kinds span:nth-child(2) {
  z-index: 1;
  transform: translateY(-6px);
}
.drop .kinds span:last-child {
  transform: translateY(4px) rotate(10deg);
}
.drop :deep(.el-upload-dragger:hover) .kinds span:first-child {
  transform: translate(-7px, 3px) rotate(-14deg);
}
.drop :deep(.el-upload-dragger:hover) .kinds span:last-child {
  transform: translate(7px, 3px) rotate(14deg);
}
.folders,
.folders > span {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 8px;
}
.folders {
  gap: 8px 28px;
  margin-top: 6px;
  color: var(--lab-text-3);
  font-size: var(--lab-caption);
}
.folders .usage-chip {
  --usage-color: var(--lab-text-3);
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-weight: 400;
}
.folders .must {
  --usage-color: var(--lab-mod-reporting);
  font-weight: 600;
}
.folders .el-icon {
  color: var(--lab-mod-reporting);
}
.folders .usage-chip:nth-child(1) .el-icon {
  color: var(--lab-mod-research);
}
.folders .usage-chip:nth-child(2) .el-icon {
  color: var(--lab-mod-money);
}
.folders .usage-chip:nth-child(3) .el-icon {
  color: var(--lab-mod-lab);
}
.folders .usage-chip:nth-child(4) .el-icon {
  color: var(--lab-text-3);
}
.folders .must.usage-chip .el-icon {
  color: inherit;
}
.name {
  display: flex;
  flex-direction: column;
  align-items: center;
  overflow-wrap: anywhere;
  text-align: center;
}
.actions {
  display: flex;
  max-width: 100%;
  min-height: 40px;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 8px;
  margin-top: 8px;
}
.actions .el-button {
  margin: 0;
}
.actions .el-progress {
  width: 360px;
  max-width: 100%;
}
.actions :deep(.el-progress__text) {
  min-width: 40px;
}
.name strong {
  font-weight: 600;
}
.name .muted {
  font-size: var(--lab-caption);
}
.chosen .el-select {
  width: 208px;
}
.handed {
  display: grid;
  grid-template-columns: minmax(0, 380px) minmax(0, 1fr);
  gap: 28px;
}
dl {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 12px;
  margin: 4px 0 20px;
}
dl > div {
  display: grid;
  grid-template-columns: 88px minmax(0, 1fr);
  gap: 12px;
}
dt {
  color: var(--lab-text-3);
}
dd {
  margin: 0;
  overflow-wrap: anywhere;
}
dd .muted {
  margin-left: 8px;
}
.note dd {
  color: var(--el-color-warning);
}
h2 {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 28px 0 12px;
  font-size: var(--lab-heading);
  font-weight: 600;
}
h2 .muted {
  font-size: var(--lab-caption);
  font-weight: 400;
}
.comments h2 {
  min-height: 36px; /* level with 本周周报 beside it */
  gap: 10px;
  margin: 0 0 14px;
}
.comments a {
  display: flex;
  gap: 12px;
  margin: 0 -10px;
  padding: 10px;
  border-radius: var(--lab-radius-inner);
  color: var(--lab-text);
  text-decoration: none;
}
.comments a:hover {
  background: var(--lab-bg-subtle);
}
.body {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 2px;
}
.body .muted {
  font-size: var(--lab-caption);
}
.text {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  line-height: 1.55;
}
@media (max-width: 1100px) {
  .mine {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 768px) {
  .mine {
    gap: 12px;
  }
  .handed {
    grid-template-columns: minmax(0, 1fr);
    gap: 16px;
  }
  .head > .usage-icon,
  h2 > .usage-icon {
    display: none;
  }
  .template {
    margin-left: 0;
  }
  .kinds {
    margin-bottom: 10px;
  }
  .drop :deep(.el-upload-dragger) {
    padding: 28px 12px 22px;
  }
  .drop strong {
    display: none;
  }
  h2 {
    margin: 20px 8px 12px;
  }
  .comments h2 {
    margin: 0 0 14px;
  }
}
</style>
