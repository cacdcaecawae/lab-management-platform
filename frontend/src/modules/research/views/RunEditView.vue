<script setup lang="ts">
import { replaceSavedEditor } from '@/router/saved-editor'
import { computed, reactive, ref, useTemplateRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { datasetsApi } from '@/modules/datasets/api'
import { projectsApi } from '@/modules/projects/api'
import { experimentsApi, runsApi } from '@/modules/research/api'
import { confirmFailedUploads, confirmSavedProject } from '@/modules/research/confirm'
import type { CitedExperiment, DatasetReferences, Experiment, ProcessingRun, ProjectBrief, RunWrite } from '@/api/types'
import { useOptions } from '@/composables/useOptions'
import { useRemoteOptions } from '@/composables/useRemoteOptions'
import { useAuthStore } from '@/stores/auth'
import { formatTime, mergeById } from '@/utils/format'
import { errorMessage, showError, useFieldErrors } from '@/utils/errors'
import { singleFlight } from '@/utils/singleFlight'
import StatusTag from '@/components/StatusTag.vue'
import ParamsEditor from '@/modules/research/components/ParamsEditor.vue'
import HistoryDrawer from '@/components/HistoryDrawer.vue'
import PinnedDatasets from '@/components/PinnedDatasets.vue'
import PageHeader from '@/components/PageHeader.vue'
import DataFilesPanel, { type DataFilesApi } from '@/components/DataFilesPanel.vue'
import { closeTab } from '@/layouts/nav'
import { useUnsavedGuard } from '@/composables/useUnsavedGuard'
import { Clock, CopyDocument } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'

const auth = useAuthStore()
const back = computed(() => ({ name: auth.focused ? 'reports' : 'runs' }))
const route = useRoute()
const router = useRouter()

const record = ref<ProcessingRun | null>(null)
const copiedFrom = ref<ProcessingRun | null>(null)
const loadError = ref('') // replaces the page; 404 reads 记录不存在或无权查看
const loading = ref(false)
// While a save is out the form is read-only: its answer fills the form again, and text typed meanwhile would be lost
// (a first upload saves a new record by itself, so the owner may well be typing).
const saving = ref(false)
const historyOpen = ref(false)
const paramsEditor = ref<InstanceType<typeof ParamsEditor>>()
const scriptFiles = useTemplateRef<InstanceType<typeof DataFilesPanel>>('scriptFiles')
const resultFiles = useTemplateRef<InstanceType<typeof DataFilesPanel>>('resultFiles')
// Submitting pins the files as they are now: not while a batch is still going up.
const filesBusy = computed(() => !!scriptFiles.value?.busy || !!resultFiles.value?.busy)

const form = reactive<RunWrite>({
  project_id: null,
  title: '',
  experiment_ids: [],
  input_ids: undefined,
  script_dataset_id: undefined,
  script_repo: '',
  script_commit: '',
  script_path: '',
  method: '',
  method_version: '',
  params: {},
  environment: '',
  conclusion: '',
})
// experiments / script / results: what a submit finds missing
const errors = useFieldErrors([...Object.keys(form), 'experiments', 'script', 'results'])
const experimentsError = computed(() => errors.fe('experiment_ids') || errors.fe('experiments'))
const scriptError = computed(() => errors.fe('script') || errors.fe('script_repo') || errors.fe('script_commit'))

// No record yet only means "new" on the -new route; a failed load must not turn into a create form.
const isNew = computed(() => !route.params.id)
const mine = computed(() => record.value ? record.value.owner.id === auth.user?.id : isNew.value)
const isOwner = computed(() => !auth.focused && mine.value)
const myDraft = computed(() => mine.value && (!record.value || record.value.status === 'draft'))
const editable = computed(() => !auth.focused && myDraft.value)
const canDelete = computed(() => !!record.value && editable.value)
// Ask before leaving with unsaved changes (fill() takes the snapshot).
// a parameter value without a name is not in form.params yet
// Switching to a compact menu must not skip the leave prompt for an open draft.
const { markSaved } = useUnsavedGuard(form, () => myDraft.value, () => paramsEditor.value?.validate() === false)
const canReturn = computed(() => !auth.focused && record.value?.status === 'submitted' && auth.isAdvisor)
const readonlyHint = computed(() => {
  const r = record.value
  if (!r || editable.value) return ''
  if (r.status === 'draft') return `${r.owner.name} 的草稿，只有本人可以编辑。`
  return `${r.owner.name} 于 ${formatTime(r.submitted_at)} 提交，记录已锁定${isOwner.value ? '；如需修改，请联系导师退回。' : '。'}`
})

const projects = useOptions(() => projectsApi.list({ page_size: 100 }), () => auth.showModule('projects'))
const projectOptions = computed(() => mergeById<ProjectBrief>(projects.value, [record.value?.project, copiedFrom.value?.project]))
// One's own records and the ones shared through a project; the server checks again.
const experiments = useRemoteOptions<Experiment | CitedExperiment>((search) => experimentsApi.list({ search, page_size: 20 }))
const experimentOptions = computed(() =>
  experiments.options([
    ...form.experiment_ids, ...(record.value?.experiments ?? []),
    ...(copiedFrom.value?.experiments ?? []).filter((e) => form.experiment_ids.includes(e.id)), // what the copy took
  ]),
)
// A saved run's earlier input datasets, or the ones an unsaved copy carries over.
const legacyInputs = computed(() => record.value?.inputs ?? (form.input_ids?.length ? copiedFrom.value?.inputs : undefined) ?? [])
const label = (e: Experiment | CitedExperiment) =>
  `${e.code} ${e.title}${e.owner.id === auth.user?.id ? '' : `（${e.owner.name}）`}`
// What a submitted run pinned of a cited experiment: its raw data and, for a record from before records held their own
// files, each dataset it linked then (its own raw data is empty, so that link alone would lead to no files).
const pinnedData = (e: CitedExperiment) =>
  [{ id: e.dataset_id, code: '', version: e.version }, ...e.datasets].filter(
    (d): d is { id: number; code: string; version: string } => !!d.id && !!d.version,
  )

function fill(r: ProcessingRun) {
  record.value = r
  copiedFrom.value = null
  Object.assign(form, {
    project_id: r.project?.id ?? null,
    title: r.title,
    experiment_ids: r.experiments.map((e) => e.id),
    input_ids: undefined,
    script_dataset_id: undefined,
    script_repo: r.script_repo,
    script_commit: r.script_commit,
    script_path: r.script_path,
    method: r.method,
    method_version: r.method_version,
    params: { ...r.params },
    environment: r.environment,
    conclusion: r.conclusion,
  })
  markSaved()
}

// A copy of one's own run cites the same data and shares its uploaded scripts; the results are its own.
function prefillCopy(src: ProcessingRun) {
  record.value = null
  copiedFrom.value = src
  const own = src.owner.id === auth.user?.id
  Object.assign(form, {
    project_id: auth.showModule('projects') ? src.project?.id ?? null : null,
    title: `${src.title}（复制）`,
    experiment_ids: own ? src.experiments.map((e) => e.id) : [],
    input_ids: own && src.inputs.length ? src.inputs.map((d) => d.id) : undefined, // cited before runs cited experiments
    script_dataset_id: own ? src.script_dataset?.id : undefined,
    script_repo: src.script_repo,
    script_commit: src.script_commit,
    script_path: src.script_path,
    method: src.method,
    method_version: src.method_version,
    params: { ...src.params },
    environment: src.environment,
    conclusion: '',
  })
  markSaved()
}

async function load(id: number) {
  loading.value = true
  try {
    fill(await runsApi.get(id))
  } catch (e) {
    loadError.value = errorMessage(e)
  } finally {
    loading.value = false
  }
}

async function loadCopy(copyId: number) {
  loading.value = true
  try {
    const src = await runsApi.get(copyId)
    prefillCopy(src)
    ElMessage.info(`已从 ${src.code} 带入配置，请上传结果文件后保存`)
  } catch (e) {
    showError(e)
  } finally {
    loading.value = false
  }
}

function copyAsDraft() {
  if (!record.value) return
  void router.push({ name: 'run-new', query: { copy: String(record.value.id) } })
}

// One save at a time: uploading scripts and results to an unsaved run asks twice, and two creates would make two runs.
const save = singleFlight(async (): Promise<ProcessingRun | null> => {
  if (paramsEditor.value && !paramsEditor.value.validate()) {
    ElMessage.error('处理参数有误，请检查')
    return null
  }
  saving.value = true
  try {
    const source = router.currentRoute?.value
    const body = { ...form }
    if (!auth.showModule('projects')) {
      const project = record.value?.project
      if ((body.project_id ?? null) !== (project?.id ?? null) && !await confirmSavedProject(project)) return null
      delete body.project_id
    }
    const r = record.value
      ? await runsApi.update(record.value.id, body, record.value.project?.id ?? null)
      : await runsApi.create(body)
    errors.clear()
    // Replace right away so a second click updates this draft instead of creating another one.
    if (!record.value && source) void replaceSavedEditor(router, source, { name: 'run-edit', params: { id: r.id } })
    fill(r)
    return r
  } catch (e) {
    errors.handle(e)
    return null
  } finally {
    saving.value = false
  }
})

async function saveDraft() {
  if (await save()) ElMessage.success('草稿已保存')
}

// From the click to the answer the file panels start no upload: the submit pins the files as they are then.
const submitting = ref(false)
async function submit() {
  if (submitting.value || filesBusy.value) return
  submitting.value = true
  try {
    if (!(await confirmFailedUploads((scriptFiles.value?.failed ?? 0) + (resultFiles.value?.failed ?? 0)))) return
    const r = await save()
    if (!r) return
    saving.value = true
    fill(await runsApi.submit(r.id, r.project?.id ?? null))
    ElMessage.success('已提交，记录已锁定')
  } catch (e) {
    errors.handle(e) // reproducibility check: errors name what is missing
  } finally {
    saving.value = false
    submitting.value = false
  }
}

async function removeDraft() {
  if (!record.value) return
  // The server deletes the folders this run alone holds: one another record holds stays. Asked again now: the other
  // record may have been deleted in another tab since the page opened, and then its files go with this run.
  const here = route.fullPath
  let folders: [string, string | null][]
  saving.value = true // no save or submit while this is asked: the question is about the draft as it is now
  try {
    const [scripts, results] = await Promise.all([scriptsAlsoIn(), resultsAlsoIn()])
    folders = [['脚本', scripts], ['结果', results]]
  } finally {
    saving.value = false
  }
  // Meanwhile the owner left for another page (the question would open over that one) or began an upload.
  if (route.fullPath !== here || filesBusy.value) return
  const kept = folders.filter(([, others]) => others).map(([files, others]) => `${files}文件与 ${others} 共用`)
  const deleted = folders.filter(([, others]) => !others).map(([files]) => files)
  const goes = folders.some(([, others]) => others === null)
    ? '只属于它的脚本和结果文件会一起删除，无法恢复。'
    : [deleted.length && `它的${deleted.join('和')}文件会一起删除，无法恢复`, kept.length && `${kept.join('，')}，会保留`]
        .filter(Boolean).join('；') + '。'
  try {
    await ElMessageBox.confirm(`确定删除这条记录？${goes}`, '删除记录', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  saving.value = true
  try {
    await runsApi.remove(record.value.id)
    markSaved()
    closeTab(route.path)
    ElMessage.success('记录已删除')
    await router.push({ name: 'runs' })
  } catch (e) {
    showError(e)
  } finally {
    saving.value = false
  }
}

async function returnToDraft() {
  let reason = ''
  try {
    ;({ value: reason } = await ElMessageBox.prompt('退回后记录回到草稿状态，由本人修改后重新提交。', '退回数据处理记录', {
      inputType: 'textarea',
      inputPlaceholder: '退回原因（必填）',
      inputValidator: (v) => !!v?.trim() || '请填写退回原因',
    }))
  } catch {
    return
  }
  try {
    fill(await runsApi.returnToDraft(record.value!.id, reason.trim()))
    ElMessage.success('已退回')
  } catch (e) {
    showError(e)
  }
}

// ---- script and result files: a record not saved yet is saved first ----
const filesApi: DataFilesApi = {
  files: datasetsApi.files,
  upload: (id, file, onProgress, path) => datasetsApi.uploadFile(id, file, onProgress, path),
  remove: datasetsApi.removeFile,
  zipUrl: datasetsApi.downloadZipUrl,
}
const prepareScripts = async () => (await save())?.script_dataset?.id ?? null
const prepareResults = async () => (await save())?.output_dataset?.id ?? null

// Who else holds a folder of this run's files. A copy shares its source's script folder, and runs from before records
// held their own files can share either folder: a file added or deleted here is added or deleted there too, and
// deleting this run leaves a folder another record holds (research.views.used_by_this_record_only). Asked for the
// owner, who is the one writing. null: not known (not asked yet, or the request failed).
async function holdersOf(folder: number) {
  try {
    return await datasetsApi.references(folder)
  } catch (e) {
    showError(e)
    return null
  }
}
// The other runs, whichever this one is now: following the link to another run keeps the page and the folder.
const otherRuns = (held: DatasetReferences) => held.runs.filter((r) => r.id !== record.value?.id)
// As a delete confirmation names them: '' nobody else, null not known.
const alsoIn = (held: DatasetReferences | null) =>
  held && [...otherRuns(held), ...held.experiments].map((r) => r.code).concat(held.reports.length ? ['周报'] : []).join('、')

// The script folder's, kept for the row above the script files; asked again before a deletion (a copy saved or
// deleted in another tab since the page opened).
const scriptHolders = ref<DatasetReferences | null>(null)
const sharers = computed(() => scriptHolders.value && otherRuns(scriptHolders.value))
const scriptFolder = computed(() => (isOwner.value ? (record.value?.script_dataset?.id ?? form.script_dataset_id) : undefined))
async function scriptsAlsoIn() {
  const folder = scriptFolder.value
  const held = folder ? await holdersOf(folder) : null
  if (folder === scriptFolder.value) scriptHolders.value = held
  return alsoIn(held)
}
watch(scriptFolder, () => ((scriptHolders.value = null), void scriptsAlsoIn()), { immediate: true })
async function resultsAlsoIn() {
  const folder = record.value?.output_dataset?.id
  return folder ? alsoIn(await holdersOf(folder)) : '' // no folder yet: nothing in it
}

watch(
  () => [route.params.id, route.query.copy] as const,
  ([idParam, copyParam]) => {
    if (idParam) {
      const num = Number(idParam)
      if (record.value?.id !== num) {
        loadError.value = ''
        load(num)
      }
    } else if (typeof copyParam === 'string' && Number(copyParam) > 0) {
      loadError.value = ''
      loadCopy(Number(copyParam))
    }
  },
)

if (route.params.id) load(Number(route.params.id))
else if (typeof route.query.copy === 'string' && Number(route.query.copy) > 0) loadCopy(Number(route.query.copy))
</script>

<template>
  <el-result v-if="loadError" icon="warning" :title="loadError">
    <template #extra><el-button @click="router.push(back)">返回{{ auth.focused ? '周报' : '数据处理' }}</el-button></template>
  </el-result>
  <el-card v-else v-loading="loading" class="card">
    <template #header>
        <PageHeader :back="back">
        <template #title><template v-if="record"><span class="code">{{ record.code }}</span> {{ record.title }}</template><template v-else-if="isNew">新建数据处理</template></template>
        <template v-if="record" #tags><StatusTag :status="record.status" /></template>
          <IconButton v-if="record && !auth.focused" :icon="CopyDocument" label="复制为新草稿" @click="copyAsDraft" />
        <IconButton v-if="record" :icon="Clock" label="修改历史" @click="historyOpen = true" />
        <el-button v-if="canReturn" type="warning" @click="returnToDraft">退回</el-button>
        <template v-if="editable">
          <el-button v-if="canDelete" type="danger" plain :loading="saving" :disabled="filesBusy" @click="removeDraft">删除记录</el-button>
          <el-button :loading="saving" @click="saveDraft">保存草稿</el-button>
          <el-button type="primary" :loading="saving" :disabled="filesBusy" @click="submit">提交</el-button>
        </template>
      </PageHeader>
    </template>
    <el-alert v-if="readonlyHint" :title="readonlyHint" type="info" :closable="false" class="notice" />
    <el-alert v-for="msg in errors.others.value" :key="msg" :title="msg" type="error" :closable="false" class="notice" />
    <div v-if="record || isNew" class="form-page">
      <el-form :disabled="!editable || saving" label-position="top">
        <div class="form-grid">
          <el-form-item v-if="!auth.showModule('projects') && record?.project" class="span-2" label="所属项目">
            {{ record.project.name }}（提交后项目成员可见）
          </el-form-item>
          <el-form-item v-if="auth.showModule('projects')" class="span-2" label="项目" :error="errors.fe('project_id')">
            <el-select v-model="form.project_id" filterable clearable :value-on-clear="null" placeholder="选填；关联项目并提交后，项目成员可以查看">
              <el-option v-for="p in projectOptions" :key="p.id" :label="p.name" :value="p.id" />
            </el-select>
          </el-form-item>
          <el-form-item class="span-2" label="任务名称" :error="errors.fe('title')" required>
            <el-input v-model="form.title" />
          </el-form-item>
        </div>
        <el-form-item label="引用的原始数据" :error="experimentsError" required>
          <el-select
            v-if="editable"
            v-model="form.experiment_ids"
            multiple
            filterable
            remote
            :remote-method="experiments.search"
            :loading="experiments.loading.value"
            placeholder="选择实验与原始数据，可搜编号、名称；也能选项目里队友已提交的"
          >
            <el-option v-for="e in experimentOptions" :key="e.id" :label="label(e)" :value="e.id" />
          </el-select>
          <div v-else class="cited">
            <div v-for="e in record?.experiments ?? []" :key="e.id" class="actions">
              <RouterLink :to="{ name: 'experiment-edit', params: { id: e.id } }"><span class="code">{{ e.code }}</span> {{ e.title }}</RouterLink>
              <span v-if="e.owner.id !== auth.user?.id" class="muted">{{ e.owner.name }}</span>
              <!-- the files this run pinned; the experiment page shows the version the experiment pinned -->
              <RouterLink
                v-for="d in pinnedData(e)"
                :key="d.id"
                :to="{ name: 'dataset-detail', params: { id: d.id }, query: { version: d.version } }"
                class="mono"
                :aria-label="`${e.code}${d.code ? ` 早期关联的 ${d.code}` : ''} 在这次处理里固定的数据版本 ${d.version.slice(0, 12)}`"
              >{{ d.code }} @ {{ d.version.slice(0, 12) }}</RouterLink>
              <el-tag v-if="e.changed || e.datasets.some((d) => d.changed)" size="small" type="warning" disable-transitions>提交后有新增</el-tag>
            </div>
            <span v-if="!record?.experiments.length" class="muted">无</span>
          </div>
        </el-form-item>
      </el-form>
      <template v-if="legacyInputs.length">
        <div class="section-title">早期引用的数据集</div>
        <PinnedDatasets v-if="record?.status === 'submitted'" :datasets="legacyInputs" />
        <div v-else class="actions">
          <RouterLink v-for="d in legacyInputs" :key="d.id" :to="{ name: 'dataset-detail', params: { id: d.id } }">
            <span class="code">{{ d.code }}</span> {{ d.name }}
          </RouterLink>
        </div>
      </template>

      <div class="section-title">处理算法</div>
      <div v-if="scriptError" class="field-error">{{ scriptError }}</div>
      <div v-if="sharers?.length" class="actions shared">
        <span>脚本文件与</span>
        <RouterLink v-for="r in sharers" :key="r.id" :to="{ name: 'run-edit', params: { id: r.id } }">
          <span class="code">{{ r.code }}</span> {{ r.title }}
        </RouterLink>
        <span>共用</span>
      </div>
      <DataFilesPanel
        ref="scriptFiles"
        :hold="submitting"
        :also-in="scriptsAlsoIn"
        title="脚本文件"
        :dataset-id="record?.script_dataset?.id ?? null"
        :api="filesApi"
        :editable="isOwner"
        :version="record?.script_dataset?.version ?? null"
        :prepare="prepareScripts"
      />
      <el-form :disabled="!editable || saving" label-position="top" class="after-files">
        <el-form-item label="git 仓库">
          <div class="script-ref">
            <el-input v-model="form.script_repo" placeholder="仓库地址" aria-label="git 仓库地址" />
            <el-input v-model="form.script_commit" placeholder="commit" aria-label="git commit" />
            <el-input v-model="form.script_path" placeholder="入口脚本，如 src/run.py" aria-label="入口脚本" />
          </div>
        </el-form-item>
        <el-form-item label="软件/方法说明" :error="errors.fe('method')">
          <el-input v-model="form.method" type="textarea" :autosize="{ minRows: 3 }" placeholder="用 Origin、Excel 或仪器软件处理时，写下做了哪些操作" />
        </el-form-item>
        <div class="form-grid">
          <el-form-item class="span-2" label="方法版本" :error="errors.fe('method_version')">
            <el-input v-model="form.method_version" />
          </el-form-item>
          <el-form-item class="span-2" label="运行环境" :error="errors.fe('environment')">
            <el-input v-model="form.environment" placeholder="如 Python 3.11 + numpy 2.1，MATLAB R2024b" />
          </el-form-item>
        </div>
        <el-form-item label="处理参数" :error="errors.fe('params')">
          <ParamsEditor ref="paramsEditor" v-model="form.params" :disabled="!editable || saving" />
        </el-form-item>
      </el-form>

      <div class="section-title">处理结果</div>
      <div v-if="errors.fe('results')" class="field-error">{{ errors.fe('results') }}</div>
      <DataFilesPanel
        ref="resultFiles"
        :hold="submitting"
        :also-in="resultsAlsoIn"
        title="结果文件"
        :dataset-id="record?.output_dataset?.id ?? null"
        :api="filesApi"
        :editable="isOwner"
        :version="record?.output_dataset?.version ?? null"
        :prepare="prepareResults"
        thumbnails
      />
      <el-form :disabled="!editable || saving" label-position="top" class="after-files">
        <el-form-item label="结论" :error="errors.fe('conclusion')">
          <el-input v-model="form.conclusion" type="textarea" :autosize="{ minRows: 4 }" />
        </el-form-item>
      </el-form>
    </div>
  </el-card>
  <HistoryDrawer v-if="record" v-model="historyOpen" :load="() => runsApi.history(record!.id)" />
</template>

<style scoped>
.notice {
  margin-bottom: 16px;
}
.section-title {
  margin: 20px 0 8px;
  padding-top: 16px;
  border-top: 1px solid var(--lab-border);
  font-weight: 600;
  color: var(--lab-text-2);
}
.field-error {
  margin-bottom: 8px;
  color: var(--el-color-danger);
  font-size: var(--el-font-size-small);
}
.shared {
  margin-bottom: 8px;
}
.shared a {
  min-width: 0; /* a long title wraps inside the card instead of widening the row */
  overflow-wrap: anywhere;
}
.after-files {
  margin-top: 12px;
}
.cited {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.script-ref {
  display: grid;
  grid-template-columns: 5fr 3fr 4fr;
  gap: 8px;
  width: 100%;
}
@media (max-width: 768px) {
  .script-ref {
    grid-template-columns: 1fr;
  }
}
</style>
