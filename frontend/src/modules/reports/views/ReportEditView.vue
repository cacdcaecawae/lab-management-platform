<script setup lang="ts">
import { replaceSavedEditor } from '@/router/saved-editor'
import { computed, reactive, ref, useTemplateRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ApiError } from '@/api/client'
import { experimentsApi, runsApi } from '@/modules/research/api'
import { reportsApi } from '@/modules/reports/api'
import type { ExperimentBrief, ReportWrite, RunBrief, Verdict, WeekRecords, WeeklyReport } from '@/api/types'
import { useRemoteOptions } from '@/composables/useRemoteOptions'
import { useAuthStore } from '@/stores/auth'
import { formatTime, mondayOf, notMonday, toDateStr } from '@/utils/format'
import { errorMessage, showError, useFieldErrors } from '@/utils/errors'
import StatusTag from '@/components/StatusTag.vue'
import HistoryDrawer from '@/components/HistoryDrawer.vue'
import PageHeader from '@/components/PageHeader.vue'
import AttachmentList from '@/components/AttachmentList.vue'
import ReportLinks from '../components/ReportLinks.vue'
import { useUnsavedGuard } from '@/composables/useUnsavedGuard'
import { Clock } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const SECTIONS = [
  { key: 'goals', label: '本周目标' },
  { key: 'done', label: '完成工作' },
  { key: 'findings', label: '主要发现与证据' },
  { key: 'next_plan', label: '下周计划' },
] as const

const record = ref<WeeklyReport | null>(null)
const loadError = ref('') // replaces the page; 404 reads 记录不存在或无权查看
const loading = ref(false)
// While a save or a submit is out the form is read-only (its answer fills the form again: text typed meanwhile would
// be lost) and no attachment is added or deleted (a submitted report refuses it).
const saving = ref(false)
// An attachment still going up would reach a submitted report and be refused: no submit or deletion until it is in.
const fileList = useTemplateRef<InstanceType<typeof AttachmentList>>('fileList')
const filesBusy = computed(() => !!fileList.value?.busy)
const carrying = ref(false)
const historyOpen = ref(false)
const nextPendingId = ref<number | null>(null)

const weekFromQuery = typeof route.query.week_start === 'string' ? route.query.week_start : ''
const form = reactive<Required<ReportWrite>>({
  week_start: weekFromQuery || mondayOf(),
  goals: '',
  done: '',
  findings: '',
  next_plan: '',
  experiment_ids: [],
  dataset_ids: [], // no picker any more: sent back unchanged, so older reports keep their datasets
  run_ids: [],
})
const errors = useFieldErrors(Object.keys(form))

// No record yet only means "new" on the -new route; a failed load must not turn into a create form.
const isNew = computed(() => !route.params.id)
const isOwner = computed(() => (record.value ? record.value.owner.id === auth.user?.id : isNew.value))
const editable = computed(() => (record.value ? isOwner.value && ['draft', 'needs_revision'].includes(record.value.status) : isNew.value))
const canDelete = computed(() => record.value?.status === 'draft' && isOwner.value)
// taken back before an advisor has looked at it
const canWithdraw = computed(() => record.value?.status === 'submitted' && isOwner.value)
// Ask before leaving with unsaved changes (fill() takes the snapshot), the owner's report or a supervisor's feedback.
const { markSaved } = useUnsavedGuard(
  form,
  () => editable.value || canFeedback.value,
  () => canFeedback.value && !!fb.content.trim(),
)
const canFeedback = computed(() => record.value?.status === 'submitted' && auth.isAdvisor && !isOwner.value)
const feedback = computed(() => [...(record.value?.feedback ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at)))
const revisionNote = computed(() => feedback.value.find((f) => f.verdict === 'needs_revision'))

// Links are limited to the report owner's own records (the lists also hold teammates' shared ones); whoever can edit
// is the owner.
const mine = (search: string) => ({ owner: auth.user?.id, search, page_size: 20 })
const research = () => auth.showModule('experiments', 'experiment-edit')
const pendingLinks = computed(() => !research() && (
  form.experiment_ids.join() !== (record.value?.experiments ?? []).map(x => x.id).join()
  || form.run_ids.join() !== (record.value?.runs ?? []).map(x => x.id).join()
))
const experiments = useRemoteOptions<ExperimentBrief>((search) => experimentsApi.list(mine(search)), research)
const runs = useRemoteOptions<RunBrief>((search) => runsApi.list(mine(search)), research)
const brought = ref<WeekRecords>({ experiments: [], runs: [] }) // labels for what 一键带入本周记录 ticked
const experimentOptions = computed(() =>
  experiments.options([...form.experiment_ids, ...(record.value?.experiments ?? []), ...brought.value.experiments]),
)
const runOptions = computed(() => runs.options([...form.run_ids, ...(record.value?.runs ?? []), ...brought.value.runs]))

function fill(r: WeeklyReport) {
  record.value = r
  Object.assign(form, {
    week_start: r.week_start,
    goals: r.goals,
    done: r.done,
    findings: r.findings,
    next_plan: r.next_plan,
    experiment_ids: r.experiments.map((x) => x.id),
    dataset_ids: r.datasets.map((x) => x.id),
    run_ids: r.runs.map((x) => x.id),
  })
  markSaved()
}

let loadSeq = 0
async function load(id: number) {
  const mySeq = ++loadSeq
  loading.value = true
  try {
    const data = await reportsApi.get(id)
    if (mySeq !== loadSeq) return
    fill(data)
  } catch (e) {
    if (mySeq === loadSeq) loadError.value = errorMessage(e)
  } finally {
    if (mySeq === loadSeq) loading.value = false
  }
}

async function carryLastPlan() {
  const week = form.week_start
  const previous = new Date(week + 'T12:00:00')
  if (Number.isNaN(previous.getTime())) return
  previous.setDate(previous.getDate() - 7)
  carrying.value = true
  try {
    const page = await reportsApi.list({ owner: auth.user?.id, week_start: toDateStr(previous), page_size: 1 })
    if (!isNew.value || form.week_start !== week) return
    const detail = page.results[0]
    if (!detail) {
      ElMessage.info('上周没有周报')
      return
    }
    if (!detail.next_plan.trim()) {
      ElMessage.info(`上周（${detail.week_start}）周报没有填写下周计划`)
      return
    }
    if (form.goals.trim()) {
      try {
        await ElMessageBox.confirm('当前「本周目标」已有内容，是否用上周的下周计划覆盖？', '带入上周计划', {
          confirmButtonText: '覆盖',
          cancelButtonText: '取消',
        })
      } catch {
        return
      }
    }
    if (!isNew.value || form.week_start !== week) return
    form.goals = detail.next_plan
    ElMessage.success(`已带入 ${detail.week_start} 周报的下周计划`)
  } catch (e) {
    showError(e)
  } finally {
    carrying.value = false
  }
}

// Ticks the owner's experiments and processing runs created or submitted in the report's week.
const bringing = ref(false)
async function bringWeekRecords() {
  const week = form.week_start
  bringing.value = true
  try {
    const found = await reportsApi.weekRecords(week)
    if (form.week_start !== week || !research()) return
    brought.value = found
    const before = form.experiment_ids.length + form.run_ids.length
    const add = (ids: number[], more: { id: number }[]) => [...new Set([...ids, ...more.map((x) => x.id)])]
    form.experiment_ids = add(form.experiment_ids, found.experiments)
    form.run_ids = add(form.run_ids, found.runs)
    const added = form.experiment_ids.length + form.run_ids.length - before
    if (added) ElMessage.success(`已带入 ${added} 条本周记录`)
    else ElMessage.info(found.experiments.length + found.runs.length ? '本周的记录都已关联' : '这一周没有新建或提交的记录')
  } catch (e) {
    showError(e)
  } finally {
    bringing.value = false
  }
}

async function save(submitting = false): Promise<WeeklyReport | null> {
  saving.value = true
  try {
    const withLinks = research()
    if (pendingLinks.value && !await ElMessageBox.confirm(
      '科研记录已关闭。继续将放弃这次未保存的关联修改，保留上次保存的关联。', '关联记录有变更', {
        type: 'warning', confirmButtonText: submitting ? '继续提交' : '只保存正文', cancelButtonText: '取消',
      }).then(() => true, () => false)) return null
    const source = router.currentRoute?.value
    const { week_start, goals, done, findings, next_plan } = form
    const body = withLinks ? form : { week_start, goals, done, findings, next_plan }
    const r = record.value ? await reportsApi.update(record.value.id, body) : await reportsApi.create(body)
    errors.clear()
    // Replace right away so a second click updates this report instead of creating another one.
    if (!record.value && source) void replaceSavedEditor(router, source, { name: 'report-edit', params: { id: r.id } })
    fill(r)
    return r
  } catch (e) {
    if (e instanceof ApiError && e.body.code === 'conflict') {
      errors.clear()
      ElMessage.error(`${form.week_start} 这一周的周报已经存在，请在周报列表中打开它继续编辑`)
    } else errors.handle(e)
    return null
  } finally {
    saving.value = false
  }
}

async function saveDraft() {
  if (await save()) ElMessage.success('已保存')
}

async function submit() {
  if (filesBusy.value) return
  const r = await save(true)
  if (!r) return
  saving.value = true
  try {
    fill(await reportsApi.submit(r.id))
    ElMessage.success('周报已提交')
  } catch (e) {
    errors.handle(e)
  } finally {
    saving.value = false
  }
}

async function removeDraft() {
  if (!record.value) return
  try {
    await ElMessageBox.confirm('确定删除这份草稿？删除后无法恢复。', '删除草稿', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  saving.value = true
  try {
    await reportsApi.remove(record.value.id)
    markSaved()
    ElMessage.success('草稿已删除')
    await router.push({ name: 'reports' })
  } catch (e) {
    showError(e)
  } finally {
    saving.value = false
  }
}

async function withdraw() {
  try {
    await ElMessageBox.confirm('撤回后可以继续修改，改完需要重新提交。', '撤回修改', {
      confirmButtonText: '撤回',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  saving.value = true
  try {
    fill(await reportsApi.withdraw(record.value!.id))
    ElMessage.success('已撤回，可以修改了')
  } catch (e) {
    showError(e)
  } finally {
    saving.value = false
  }
}

// Only the list of files: reloading the whole report would overwrite what is being typed.
async function reloadFiles() {
  const r = record.value
  if (!r) return
  try {
    r.files = (await reportsApi.get(r.id)).files
  } catch (e) {
    showError(e)
  }
}

// ---- supervisor feedback ----
const fb = reactive({ verdict: 'reviewed' as Verdict, content: '' })
const fbErrors = useFieldErrors(['verdict', 'content'])
const sending = ref(false)

async function sendFeedback() {
  if (!auth.showModule('reports') || sending.value) return
  if (fb.verdict === 'needs_revision' && !fb.content.trim()) {
    ElMessage.error('选择"需补充"时请写明需要补充的内容')
    return
  }
  sending.value = true
  try {
    const currentId = record.value!.id
    fill(await reportsApi.feedback(currentId, fb))
    fb.content = ''
    fbErrors.clear()
    ElMessage.success('反馈已提交')
    try {
      const pending = await reportsApi.list({ status: 'submitted', page_size: 5 })
      const next = pending.results.find((r) => r.id !== currentId && r.owner.id !== auth.user?.id)
      nextPendingId.value = next ? next.id : null
    } catch {
      nextPendingId.value = null
    }
  } catch (e) {
    fbErrors.handle(e)
  } finally {
    sending.value = false
  }
}

function goNextPending() {
  if (!nextPendingId.value) return
  void router.push({ name: 'report-edit', params: { id: nextPendingId.value } })
}

watch(
  () => route.params.id,
  (idParam) => {
    if (!idParam) return
    const num = Number(idParam)
    if (record.value?.id !== num) {
      loadError.value = ''
      nextPendingId.value = null
      load(num)
    }
  },
)

if (route.params.id) load(Number(route.params.id))
</script>

<template>
  <el-result v-if="loadError" icon="warning" :title="loadError">
    <template #extra><el-button @click="router.push({ name: 'reports' })">返回周报</el-button></template>
  </el-result>
  <template v-else>
    <el-card v-loading="loading" class="card">
      <template #header>
        <PageHeader :back="{ name: 'reports' }" :title="record ? `${record.owner.name} · ${record.week_start} 这一周` : isNew ? '写周报' : ''">
          <template v-if="record" #tags><StatusTag :status="record.status" /></template>
          <IconButton v-if="record" :icon="Clock" label="修改历史" @click="historyOpen = true" />
          <el-button v-if="nextPendingId" type="primary" @click="goNextPending">下一份待反馈</el-button>
          <el-button v-if="canWithdraw" :loading="saving" @click="withdraw">撤回修改</el-button>
          <template v-if="editable">
            <el-button v-if="isNew" :loading="carrying" @click="carryLastPlan">带入上周计划</el-button>
            <el-button v-if="canDelete" type="danger" plain :loading="saving" :disabled="filesBusy" @click="removeDraft">删除草稿</el-button>
            <el-button :loading="saving" @click="saveDraft">保存草稿</el-button>
            <el-button type="primary" :loading="saving" :disabled="filesBusy" @click="submit">
              {{ record?.status === 'needs_revision' ? '修改后重新提交' : '提交' }}
            </el-button>
          </template>
        </PageHeader>
      </template>

      <el-alert
        v-if="record?.status === 'needs_revision'"
        type="error"
        show-icon
        :closable="false"
        class="notice"
        :title="`导师要求补充${revisionNote ? `（${revisionNote.author.name}）` : ''}`"
      >
        <pre v-if="revisionNote" class="pre">{{ revisionNote.content }}</pre>
      </el-alert>
      <el-alert v-for="msg in errors.others.value" :key="msg" :title="msg" type="error" :closable="false" class="notice" />
      <el-alert v-if="editable && pendingLinks" type="warning" :closable="false" class="notice"
        title="科研记录已关闭，这次关联修改还未保存。重新开放后可继续编辑。" />

      <el-form v-if="editable" class="form-page" label-position="top" :disabled="saving">
        <el-form-item label="周一日期" :error="errors.fe('week_start')" required>
          <el-date-picker
            v-model="form.week_start"
            type="date"
            value-format="YYYY-MM-DD"
            :disabled-date="notMonday"
            :clearable="false"
            :disabled="!!record"
          />
        </el-form-item>
        <el-form-item v-for="s in SECTIONS" :key="s.key" :label="s.label" :error="errors.fe(s.key)">
          <el-input v-model="form[s.key]" type="textarea" :autosize="{ minRows: 4 }" />
        </el-form-item>
        <el-form-item v-if="research()" label="关联实验与原始数据" :error="errors.fe('experiment_ids')">
          <el-select v-model="form.experiment_ids" multiple filterable remote :remote-method="experiments.search" :loading="experiments.loading.value" placeholder="选择自己的实验与原始数据">
            <el-option v-for="x in experimentOptions" :key="x.id" :label="`${x.code} ${x.title}`" :value="x.id" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="research()" label="关联数据处理" :error="errors.fe('run_ids')">
          <el-select v-model="form.run_ids" multiple filterable remote :remote-method="runs.search" :loading="runs.loading.value" placeholder="选择自己的数据处理记录">
            <el-option v-for="x in runOptions" :key="x.id" :label="`${x.code} ${x.title}`" :value="x.id" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="research() && record?.datasets.length" label="关联数据集">
          <div class="links">
            <RouterLink v-for="x in record.datasets" :key="x.id" :to="{ name: 'dataset-detail', params: { id: x.id } }">{{ x.code }} {{ x.name }}</RouterLink>
          </div>
        </el-form-item>
        <el-button v-if="research()" :loading="bringing" @click="bringWeekRecords">一键带入本周记录</el-button>
      </el-form>

      <template v-else-if="record">
        <div class="meta">提交时间：{{ formatTime(record.submitted_at) || '未提交' }}</div>
        <section v-for="s in SECTIONS" :key="s.key" class="section">
          <h4>{{ s.label }}</h4>
          <pre class="pre">{{ record[s.key] || '（未填写）' }}</pre>
        </section>
      </template>
      <section v-if="record && (!editable || (!research() && (record.experiments.length || record.datasets.length || record.runs.length)))" class="section">
        <h4>关联记录</h4>
        <div class="links"><ReportLinks :report="record" /></div>
      </section>
    </el-card>

    <el-card v-if="record && (editable || record.files.length)" class="card" header="附图与附件">
      <AttachmentList
        ref="fileList"
        :hold="saving"
        :attachments="record.files"
        :with-kinds="false"
        accept=""
        hint="本周进展的截图、曲线、照片等，任意类型，单个不超过 2 GB"
        :upload="editable ? (file, _kind, onProgress) => reportsApi.upload(record!.id, file, onProgress) : undefined"
        :can-delete="() => editable"
        :remove="reportsApi.removeFile"
        @changed="reloadFiles"
      />
    </el-card>

    <el-card v-if="canFeedback" class="card" header="填写反馈">
      <el-form label-position="top" @submit.prevent="sendFeedback">
        <el-form-item label="结论" :error="fbErrors.fe('verdict')">
          <el-radio-group v-model="fb.verdict">
            <el-radio value="reviewed">已阅</el-radio>
            <el-radio value="needs_revision">需补充</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="反馈内容" :error="fbErrors.fe('content')" :required="fb.verdict === 'needs_revision'">
          <el-input
            v-model="fb.content"
            type="textarea"
            :autosize="{ minRows: 3 }"
            :placeholder="fb.verdict === 'needs_revision' ? '写明需要补充什么（必填）' : '可选'"
          />
        </el-form-item>
        <el-alert v-for="msg in fbErrors.others.value" :key="msg" :title="msg" type="error" :closable="false" class="notice" />
        <el-button type="primary" native-type="submit" :loading="sending" :disabled="!auth.showModule('reports')">提交反馈</el-button>
      </el-form>
    </el-card>

    <el-card v-if="feedback.length" class="card" header="导师反馈">
      <el-timeline>
        <el-timeline-item v-for="f in feedback" :key="f.id" :timestamp="formatTime(f.created_at)" placement="top">
          <div class="actions">
            <strong>{{ f.author.name }}</strong>
            <StatusTag :status="f.verdict" />
          </div>
          <pre v-if="f.content" class="pre content">{{ f.content }}</pre>
        </el-timeline-item>
      </el-timeline>
    </el-card>

    <HistoryDrawer v-if="record" v-model="historyOpen" :load="() => reportsApi.history(record!.id)" />
  </template>
</template>

<style scoped>
.notice {
  margin-bottom: 16px;
}
.meta {
  color: var(--el-text-color-secondary);
}
.section h4 {
  margin: 20px 0 8px;
}
.links {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.content {
  margin-top: 6px;
}
</style>
