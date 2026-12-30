<script setup lang="ts">
import { ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { CopyDocument, Notebook } from '@element-plus/icons-vue'
import { skillsApi, type Skill, type SkillRow, type SkillVersion } from '@/api/agent'
import AnswerText from '@/components/AnswerText.vue'
import IconButton from '@/components/IconButton.vue'
import { phone } from '@/layouts/phone'
import { copyText } from '@/utils/clipboard'
import { errorMessage, showActionError } from '@/utils/errors'
import { formatSize, formatTime } from '@/utils/format'
import SkillDialog from './SkillDialog.vue'

// The skills of one group: the member's own, or the one ops picked. The page around it has the 发布 button.
const props = defineProps<{ manages: boolean; group?: { id: number; name: string } }>()
const rows = ref<SkillRow[]>([])
const loading = ref(false)
const failure = ref('')
const shown = ref<Skill>()
const editing = ref<{ skill?: Skill }>()
const busy = ref(false)

async function load() {
  const group = props.group?.id
  loading.value = true
  failure.value = ''
  try {
    const found = await skillsApi.list(group)
    if (group === props.group?.id) rows.value = found
  } catch (e) {
    if (group === props.group?.id) failure.value = errorMessage(e)
  } finally {
    if (group === props.group?.id) loading.value = false
  }
}
watch(() => props.group?.id, () => {
  rows.value = []
  void load()
}, { immediate: true })
defineExpose({ publish: () => { editing.value = {} } })

async function act<T>(work: () => Promise<T>): Promise<T | undefined> {
  if (busy.value) return
  busy.value = true
  try {
    return await work()
  } catch (e) {
    showActionError(e)
  } finally {
    busy.value = false
  }
}
async function open(row: SkillRow) {
  shown.value = await act(() => skillsApi.get(row.id, props.group?.id))
}
function saved(skill: Skill) {
  editing.value = undefined
  shown.value = skill
  void load()
}
const agreed = (text: string, title: string) => ElMessageBox.confirm(text, title, {
  type: 'warning', confirmButtonText: title, cancelButtonText: '取消',
}).then(() => true, () => false)
async function restore(skill: Skill, version: SkillVersion) {
  if (!await agreed(`第 ${version.number} 版的内容会成为新的第 ${skill.version + 1} 版。`, '恢复')) return
  const next = await act(() => skillsApi.restore(skill.id, version.number, props.group?.id))
  if (next) saved(next)
}
async function remove(skill: Skill) {
  if (!await agreed(`${skill.name} 和它的 ${skill.versions.length} 个版本会一起删除，不能恢复。`, '删除')) return
  await act(async () => {
    await skillsApi.remove(skill.id, props.group?.id)
    ElMessage.success('已删除')
    shown.value = undefined
    await load()
  })
}
</script>

<template>
  <el-result v-if="failure" icon="error" :title="failure"><template #extra><el-button @click="load">重试</el-button></template></el-result>
  <div v-else v-loading="loading" class="list">
    <div v-for="row in rows" :key="row.id" class="item">
      <button type="button" class="open" @click="open(row)">
        <el-icon class="symbol"><Notebook /></el-icon>
        <span class="copy">
          <strong>{{ row.name }}</strong>
          <span class="about">{{ row.description }}</span>
          <small>第 {{ row.version }} 版 · {{ row.author }} · <span class="when">{{ formatTime(row.updated_at) }}</span></small>
        </span>
      </button>
      <IconButton :icon="CopyDocument" label="复制用法" @click="copyText(`用课题组的 ${row.name}，帮我`)" />
    </div>
    <el-empty v-if="!rows.length && !loading" description="暂无 skill" :image-size="64" />
  </div>

  <el-dialog :model-value="!!shown && !editing" :title="shown?.name" width="min(800px, 95vw)" :fullscreen="phone" @update:model-value="shown = undefined">
    <div v-if="shown" v-loading="busy" class="skill">
      <p>{{ shown.description }}</p>
      <div class="sheet"><AnswerText :text="shown.text" /></div>
      <template v-if="shown.files.length">
        <h3>其他文件 {{ shown.files.length }} 个</h3>
        <ul class="files" tabindex="0" aria-label="其他文件">
          <li v-for="file in shown.files" :key="file.name"><span>{{ file.name }}</span><small>{{ formatSize(file.size) }}</small></li>
        </ul>
      </template>
      <h3>版本</h3>
      <ul class="versions">
        <li v-for="(version, i) in shown.versions" :key="version.number">
          <span>第 {{ version.number }} 版</span><small>{{ version.author }} · {{ formatTime(version.created_at) }}</small>
          <el-tag v-if="!i" class="status-tag" type="success">使用中</el-tag>
          <el-button v-else-if="manages" link type="primary" @click="restore(shown, version)">恢复</el-button>
        </li>
      </ul>
    </div>
    <template v-if="shown && manages" #footer>
      <div class="form-dialog-footer">
        <el-button type="danger" plain :disabled="busy" @click="remove(shown)">删除</el-button>
        <span class="grow" />
        <el-button @click="shown = undefined">关闭</el-button>
        <el-button type="primary" :disabled="busy" @click="editing = { skill: shown }">更新</el-button>
      </div>
    </template>
  </el-dialog>
  <SkillDialog v-if="editing" :skill="editing.skill" :group="group" @close="editing = undefined" @saved="saved" />
</template>

<style scoped>
.list { min-height: 170px; }
.item { display: flex; align-items: center; gap: 8px; }
.item + .item { margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--lab-border); }
.open { display: flex; flex: 1; align-items: flex-start; gap: 12px; min-width: 0; padding: 8px; border: 0; border-radius: var(--lab-radius); background: none; color: inherit; font: inherit; text-align: left; cursor: pointer; }
.open:hover { background: var(--lab-bg-hover); }
.symbol { flex: none; width: 36px; height: 36px; border-radius: var(--lab-radius); background: var(--lab-selected-bg); color: var(--lab-selected-fg); font-size: var(--lab-heading); }
.copy { display: grid; gap: 4px; min-width: 0; overflow-wrap: anywhere; }
.about { display: -webkit-box; overflow: hidden; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; line-height: 1.6; }
small { color: var(--lab-text-3); font-size: var(--lab-caption); }
.when { white-space: nowrap; }
.skill p { margin: 0 0 16px; overflow-wrap: anywhere; }
.sheet { max-height: 45vh; padding: 16px; overflow: auto; border: 1px solid var(--lab-border); border-radius: var(--lab-radius); }
h3 { margin: 20px 0 8px; font-size: var(--el-font-size-base); }
ul { margin: 0; padding: 0; list-style: none; }
.files { max-height: 160px; overflow: auto; line-height: 1.8; }
.files li { display: flex; justify-content: space-between; gap: 12px; }
.files span { min-width: 0; overflow-wrap: anywhere; }
.versions li { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; min-height: 32px; }
.versions .status-tag, .versions .el-button { margin-left: auto; }
.grow { flex: 1; }
</style>
