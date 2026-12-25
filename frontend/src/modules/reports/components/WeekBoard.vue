<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ArrowLeft, ArrowRight, Bell, ChatLineSquare, CircleCheck, Setting, View } from '@element-plus/icons-vue'
import type { Reporter, WeeklyReport, WeeklyReportDigest } from '@/api/types'
import { formatTime, labDate } from '@/utils/format'
import { showError } from '@/utils/errors'
import IconButton from '@/components/IconButton.vue'
import CardGrid from './CardGrid.vue'
import PersonMark from './PersonMark.vue'
import ReportersDialog from './ReportersDialog.vue'
import { reportsApi } from '../api'
import { dayLabel, dueWeek, isLate, monday, remember, reminded, saturday, shift, weekName } from '../week'

// The advisor's page in one column, in the order of the work: how many are left and one button, who is missing,
// the unread ones, and at the end what has been read. Or one member's reports over the weeks.
const route = useRoute()
const router = useRouter()
const latest = dueWeek(labDate())
const newest = monday(labDate()) // some hand in before Saturday
const recent = Array.from({ length: 26 }, (_, i) => shift(newest, -7 * i))
// An older one only when a report handed in very late waits there, or the address asks for it.
const weeks = computed(() => {
  const asked = String(route.query.week ?? '')
  const older = (data.value?.unread ?? []).map((u) => u.week_start)
  if (asked < newest && monday(asked) === asked) older.push(asked)
  return [...new Set([...recent, ...older])].sort().reverse()
})
// Both live in the address: the tab, 返回, the browser's back and a reload all lead to the same place.
const go = (query: { week?: string; member?: number }) => void router.replace({ query: { ...route.query, ...query } })
const week = computed({
  get: () => weeks.value.find((w) => w === route.query.week) ?? latest,
  set: (w) => go({ week: w }),
})
const member = computed<number | ''>({
  get: () => Number(route.query.member) || '',
  set: (m) => go({ member: m || undefined }),
})
const students = ref<Reporter[]>([])
reportsApi.reporters().then((found) => { students.value = found }, showError)

const data = ref<WeeklyReportDigest | null>(null)
const skipped = ref<string[]>([]) // the weeks this member did not hand in
const loading = ref(false)
let controller: AbortController | null = null
let timer = 0
async function load(quiet = false) {
  if (route.name !== 'reports') return // the address is already the next page's
  clearTimeout(timer)
  controller?.abort()
  const mine = (controller = new AbortController())
  loading.value = !quiet
  try {
    const [found, owed] = member.value
      ? await Promise.all([reportsApi.all(member.value).then((reports) => ({ week_start: '', missing: [], unread: [], reports })), reportsApi.owed(member.value)])
      : [await reportsApi.digest(week.value, mine.signal), null]
    if (mine.signal.aborted) return
    data.value = found
    skipped.value = owed?.weeks ?? []
  } catch (e) {
    if (mine.signal.aborted || quiet) return // the page stays
    data.value = null
    showError(e)
  } finally {
    if (!mine.signal.aborted) {
      loading.value = false
      if (data.value?.reports.some((r) => r.package?.preview === 'waiting')) timer = window.setTimeout(() => load(true), 3000)
    }
  }
}
watch([week, member], () => load(), { immediate: true })
onBeforeUnmount(() => { controller?.abort(); clearTimeout(timer) })

const reports = computed(() => data.value?.reports ?? [])
const unread = computed(() => reports.value.filter((r) => r.status === 'submitted'))
const read = computed(() => reports.value.filter((r) => r.status !== 'submitted'))
const missing = computed(() => data.value?.missing ?? [])
const parts = computed(() => [
  { name: '已阅', value: read.value.length },
  { name: '未看', value: unread.value.length },
  { name: '未交', value: missing.value.length },
])
// A late one lands in a week nobody looks at any more: the week list says so, and so does this page once it is done.
const left = (w: string) => data.value?.unread.find((u) => u.week_start === w)?.count
const elsewhere = computed(() => weeks.value.find((w) => w !== week.value && left(w)))
const owing = computed(() => students.value.filter((s) => s.required).length)
const step = (by: number) => { week.value = weeks.value[weeks.value.indexOf(week.value) - by] ?? week.value }

watch([unread, read], () => remember(member.value ? [reports.value] : [unread.value, read.value], route.query))
const open = (r: WeeklyReport | undefined) => { if (r) void router.push({ name: 'report-edit', params: { id: r.id } }) }
const said = (r: WeeklyReport) => r.feedback.find((f) => f.content)?.content
const summary = (r: WeeklyReport) => r.package?.topics.join('；') || r.package?.direction || r.package?.name || '文字周报'

const choosing = ref(false)
function chosen(found: Reporter[]) {
  students.value = found
  reminded.value = '' // someone new may be missing
  void load()
}

const reminding = ref(false)
const round = () => `${labDate()} ${week.value}`
async function remind() {
  reminding.value = true
  try {
    const asked = round()
    const sent = await reportsApi.remindMissing(week.value)
    reminded.value = asked
    if (sent.reminded) ElMessage.success(`已提醒 ${sent.reminded} 人`)
    else ElMessage.info('今天已经提醒过这些同学')
  } catch (e) {
    showError(e)
  } finally {
    reminding.value = false
  }
}
</script>

<template>
  <div v-loading="loading" class="board">
    <el-card class="card hero">
      <div class="bar">
        <div class="call">
          <h1 v-if="member">{{ students.find((s) => s.id === member)?.name }}</h1>
          <h1 v-else-if="!data">周报</h1>
          <h1 v-else-if="unread.length">还有 <b>{{ unread.length }}</b> 份没看</h1>
          <h1 v-else>{{ reports.length ? '都看完了' : '还没有人交' }}</h1>
          <span v-if="member && data" class="count">{{ reports.length }} 份周报</span>
          <el-button v-if="member" @click="member = ''">回到全组</el-button>
          <el-button v-if="!member && unread.length" type="primary" size="large" :icon="View" @click="open(unread[0])">开始看</el-button>
          <el-button v-else-if="!member && elsewhere" type="primary" size="large" :icon="View" @click="week = elsewhere">{{ dayLabel(saturday(elsewhere)) }}还有 {{ left(elsewhere) }} 份</el-button>
        </div>
        <div class="controls">
          <div v-if="!member" class="week">
            <IconButton :icon="ArrowLeft" label="上一周" :disabled="week === weeks.at(-1)" @click="step(-1)" />
            <el-select v-model="week" aria-label="哪一周">
              <el-option v-for="w in weeks" :key="w" :value="w" :label="weekName(w)"><span class="option">{{ weekName(w) }}<span v-if="left(w)">{{ left(w) }} 份没看</span></span></el-option>
            </el-select>
            <IconButton :icon="ArrowRight" label="下一周" :disabled="week === weeks[0]" @click="step(1)" />
          </div>
          <el-select v-model="member" class="member" aria-label="成员" placeholder="全部成员" filterable>
            <el-option v-for="m in students" :key="m.id" :value="m.id" :label="m.name" />
          </el-select>
        </div>
      </div>

      <template v-if="data && !member">
        <div v-if="parts.some((p) => p.value)" class="track" aria-hidden="true"><i v-for="p in parts" v-show="p.value" :key="p.name" :style="{ flexGrow: p.value }" /></div>
        <ul class="legend">
          <li v-for="p in parts" :key="p.name"><i aria-hidden="true" />{{ p.name }}<b>{{ p.value }}</b></li>
          <li class="total"><el-button text :icon="Setting" @click="choosing = true">{{ owing }} 人要交</el-button></li>
        </ul>
        <div v-if="missing.length" class="missing">
          <span class="label">未交</span>
          <ul><li v-for="u in missing" :key="u.id"><PersonMark :person="u" :size="28" />{{ u.name }}</li></ul>
          <el-button :icon="Bell" :loading="reminding" :disabled="reminded === round()" @click="remind">{{ reminded === round() ? '已提醒' : `提醒这 ${missing.length} 人` }}</el-button>
        </div>
      </template>
      <div v-else-if="data && skipped.length" class="missing">
        <span class="label">未交</span>
        <ul><li v-for="w in skipped" :key="w">{{ dayLabel(saturday(w)) }}</li></ul>
      </div>
    </el-card>

    <template v-if="data && member">
      <div v-if="reports.length" class="one"><CardGrid :key="member" :reports="reports" by="week" :least="340" /></div>
      <el-card v-else class="card"><el-empty description="暂无周报" /></el-card>
    </template>

    <template v-else-if="data">
      <section v-if="unread.length">
        <h2><el-icon class="usage-icon small" aria-hidden="true"><View /></el-icon>未看</h2>
        <CardGrid :key="week" :reports="unread" by="person" :least="270" />
      </section>

      <section v-if="read.length">
        <h2><el-icon class="usage-icon small done" aria-hidden="true"><CircleCheck /></el-icon>已阅</h2>
        <el-card class="card read">
          <RouterLink v-for="r in read" :key="r.id" class="row" :to="{ name: 'report-edit', params: { id: r.id } }">
            <PersonMark :person="r.owner" />
            <strong>{{ r.owner.name }}</strong>
            <span class="what"><el-icon v-if="said(r)" role="img" aria-label="评语"><ChatLineSquare /></el-icon>{{ summary(r) }}</span>
            <el-tag v-if="isLate(r)" class="status-tag" type="warning" disable-transitions>迟交</el-tag>
            <time>{{ formatTime(r.submitted_at).slice(5, 10) }}</time>
          </RouterLink>
        </el-card>
      </section>
    </template>

    <el-card v-else-if="!loading" class="card">
      <el-result icon="warning" title="周报加载失败"><template #extra><el-button @click="load()">重试</el-button></template></el-result>
    </el-card>

    <ReportersDialog v-model="choosing" @saved="chosen" />
  </div>
</template>

<style scoped>
/* One column: every block has the same left and right edge, every row is centred on one line. */
.board {
  min-height: 320px;
}
.hero {
  background-origin: border-box;
  background-image: linear-gradient(115deg, color-mix(in srgb, var(--lab-mod-reporting) 9%, var(--lab-bg-card)), var(--lab-bg-card) 46%);
}
.hero :deep(.el-card__body) {
  padding: 24px;
}
.bar,
.call,
.controls,
.week {
  display: flex;
  align-items: center;
}
.bar {
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 16px 32px;
}
.call {
  min-height: 40px;
  gap: 24px;
}
h1 {
  margin: 0;
  font-size: var(--lab-display);
  font-weight: 600;
  line-height: 40px;
}
h1 b {
  color: var(--lab-mod-reporting);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
.controls {
  gap: 8px;
}
.count {
  color: var(--lab-text-3);
}
.week {
  gap: 4px;
}
.week .el-select {
  width: 168px;
}
.member {
  width: 144px;
}
.track {
  display: flex;
  height: 10px;
  gap: 3px;
  margin-top: 24px;
}
.track i {
  min-width: 10px;
  border-radius: 5px;
}
/* the colours these states have everywhere else: read is green, still to read is this page's purple */
.track i:nth-child(1), .legend li:nth-child(1) i { background: color-mix(in srgb, var(--el-color-success) 62%, var(--lab-bg-card)); }
.track i:nth-child(2), .legend li:nth-child(2) i { background: var(--lab-mod-reporting); }
.track i:nth-child(3), .legend li:nth-child(3) i { background: var(--el-border-color); }
ul {
  margin: 0;
  padding: 0;
  list-style: none;
}
.legend {
  display: flex;
  flex-wrap: wrap;
  gap: 0 24px;
  margin-top: 8px;
  color: var(--lab-text-2);
}
.legend li {
  display: flex;
  align-items: center;
  gap: 8px;
}
.legend i {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.legend b {
  color: var(--lab-text);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
/* its words end on the card's right edge, not its hover shape */
.legend .total {
  margin: 0 -12px 0 auto;
}
.total .el-button {
  height: 32px;
  padding: 0 12px;
}
.one {
  margin-top: 20px;
}
.missing {
  display: flex;
  align-items: flex-start;
  gap: 24px;
  margin-top: 12px;
  padding-top: 20px;
  border-top: 1px solid var(--lab-border);
}
.bar + .missing {
  margin-top: 20px;
}
.missing .label {
  flex: none;
  font-weight: 600;
  line-height: 32px;
}
.missing ul {
  display: grid;
  flex: 1;
  grid-template-columns: repeat(auto-fill, minmax(96px, 1fr));
  gap: 8px;
}
/* 已提醒 is shorter: the names beside it must not move */
.missing .el-button {
  min-width: 132px;
}
.missing li {
  display: flex;
  height: 32px;
  align-items: center;
  gap: 8px;
}
h2 {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 28px 0 12px;
  font-size: var(--lab-heading);
  font-weight: 600;
}
.usage-icon {
  --usage-color: var(--lab-mod-reporting);
}
.usage-icon.done {
  --usage-color: var(--el-color-success);
}
.option {
  display: flex;
  justify-content: space-between;
  gap: 24px;
}
.option span {
  color: var(--lab-mod-reporting);
  font-size: var(--lab-caption);
}
.read :deep(.el-card__body) {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(440px, 1fr));
  gap: 4px 24px;
  padding: 12px;
}
.row {
  display: flex;
  min-width: 0;
  min-height: 48px;
  box-sizing: border-box;
  align-items: center;
  gap: 12px;
  padding: 8px 12px;
  border-radius: 12px;
  color: var(--lab-text);
  text-decoration: none;
}
.row:hover {
  background: var(--lab-bg-subtle);
}
.row strong {
  flex: none;
  width: 3.4em;
  font-weight: 500;
}
.what {
  overflow: hidden;
  flex: 1;
  color: var(--lab-text-3);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.what .el-icon {
  margin-right: 8px;
  color: var(--lab-mod-reporting);
  font-size: 16px;
  vertical-align: -3px;
}
time {
  color: var(--lab-text-3);
  font-size: var(--lab-caption);
  font-variant-numeric: tabular-nums;
}
@media (max-width: 768px) {
  .hero :deep(.el-card__body) {
    padding: 16px;
  }
  .call,
  .controls {
    width: 100%;
  }
  .call {
    gap: 12px;
    justify-content: space-between;
  }
  .call .el-button {
    padding: 0 16px;
  }
  .controls {
    flex-wrap: wrap;
  }
  .week {
    flex: 1 1 144px;
  }
  .week .el-select {
    width: 100%;
  }
  .member {
    width: auto;
    flex: 1 1 112px;
  }
  .week :deep(.icon-button) {
    display: none;
  }
  .track {
    margin-top: 20px;
  }
  .legend {
    gap: 0 12px;
  }
  .missing {
    flex-wrap: wrap;
    gap: 12px 16px;
    margin-top: 8px;
    padding-top: 16px;
  }
  .missing .label {
    flex: 1;
  }
  .missing ul {
    flex-basis: 100%;
    order: 1;
  }
  /* under the page's name in the top bar */
  h2 {
    margin: 20px 8px 12px;
  }
  h2 > .usage-icon {
    display: none;
  }
  .read :deep(.el-card__body) {
    grid-template-columns: minmax(0, 1fr);
    padding: 8px;
  }
}
@media (max-width: 360px) {
  h1 {
    font-size: 20px;
  }
  .legend .total {
    margin-left: -12px;
  }
}
</style>
