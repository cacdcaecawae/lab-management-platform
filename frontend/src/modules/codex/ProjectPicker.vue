<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import FormDialog from '@/components/FormDialog.vue'
import { phone } from '@/layouts/phone'
import type { Computer } from './computer'
import ProjectInfo from './ProjectInfo.vue'
import { Check, ChevronDown, Close, Folder, Plus, Search } from './icons'

const props = defineProps<{ link: Computer; device: string; selected?: string; disabled: boolean }>()
const emit = defineEmits<{ choose: [key?: string] }>()
const trigger = ref<HTMLButtonElement>()
const panel = ref<HTMLElement>()
watch(panel, el => el?.focus({ preventScroll: true }))
const creating = defineModel<boolean>('creating', { required: true })
const search = ref('')
const space = computed(() => props.link.state.space)
const selected = computed(() => space.value?.projects.find(p => p.key === props.selected))
const matches = computed(() => {
  const term = search.value.trim().toLowerCase()
  return space.value?.projects.filter(p => p.name.toLowerCase().includes(term) || (p.path ?? p.hint)?.toLowerCase().includes(term)) ?? []
})
const options = computed(() => {
  const choices = new Map<string, { name: string; parent?: string; thread?: string }>()
  if (space.value) choices.set(space.value.folder, { name: space.value.home })
  for (const row of [...props.link.state.recent, ...props.link.state.rows]) {
    if (row.folder && !choices.has(row.folder)) choices.set(row.folder, { name: row.project, parent: row.parent, thread: row.id })
  }
  return Array.from(choices, ([key, entry]) => ({ key, ...entry }))
})
const folder = ref('')
const name = ref('')
const saving = ref(false)
const chosen = computed(() => options.value.find(o => o.key === folder.value))
const valid = computed(() => (!folder.value || !!chosen.value) && !!(name.value.trim() || chosen.value))
let retry: { input: string; id: string } | undefined
watch(creating, open => {
  if (open) {
    folder.value = name.value = ''
    retry = undefined
  }
})
function changeFolder(key: string) {
  const auto = !name.value.trim() || name.value === chosen.value?.name
  folder.value = key
  if (auto) name.value = chosen.value?.name ?? ''
}
async function create() {
  if (saving.value || !valid.value) return
  const text = name.value.trim()
  const input = JSON.stringify([text, folder.value])
  if (retry?.input !== input) retry = { input, id: crypto.randomUUID() }
  const request = retry
  saving.value = true
  try {
    const key = await props.link.createProject(request.id, text, chosen.value?.key, chosen.value?.thread)
    if (creating.value && retry === request) {
      creating.value = false
      emit('choose', key)
    }
  } catch (error) {
    if (creating.value) ElMessage.warning((error as Error).message)
  } finally { saving.value = false }
}
</script>

<template>
  <el-popover trigger="click" role="dialog" placement="top-start" :show-arrow="false" :persistent="false" :trigger-keys="[]"
    :disabled="disabled" :width="phone ? 'calc(100vw - 16px)' : 280" popper-class="remote-projects"
    :popper-style="{ borderRadius: '18px', padding: '6px', boxShadow: 'var(--lab-composer-shadow)' }"
    @before-enter="search = ''">
    <template #reference>
      <button ref="trigger" class="project" type="button" :disabled="disabled" aria-label="选择项目">
        <el-icon><Folder /></el-icon><span>{{ selected?.name ?? (props.selected ? '项目不可用' : '选择项目') }}</span>
        <el-icon><ChevronDown /></el-icon>
      </button>
    </template>
    <template #default="{ hide }">
      <div ref="panel" tabindex="-1" class="choices" @keydown.esc.stop.prevent="hide(); trigger?.focus()">
        <el-input v-model="search" :prefix-icon="Search" aria-label="搜索项目" placeholder="搜索项目" clearable />
        <div class="projects">
          <ProjectInfo v-for="item in matches" :key="item.key" :project="item">
            <button type="button" :aria-pressed="item.key === props.selected" :aria-description="item.path || item.hint"
              @click="hide(); emit('choose', item.key)">
              <el-icon><Folder /></el-icon><span>{{ item.name }}</span>
              <el-icon v-if="item.key === props.selected"><Check /></el-icon>
            </button>
          </ProjectInfo>
          <div v-if="!matches.length" class="empty">{{ search ? '没有匹配的项目' : '暂无项目' }}</div>
        </div>
        <button v-if="space?.create" type="button" @click="hide(); creating = true">
          <el-icon><Plus /></el-icon>新建项目
        </button>
        <small v-else class="empty">电脑未提供创建项目的接口</small>
        <button type="button" :aria-pressed="!props.selected" @click="hide(); emit('choose')">
          <el-icon><Close /></el-icon><span>不在项目中工作</span>
          <el-icon v-if="!props.selected"><Check /></el-icon>
        </button>
      </div>
    </template>
  </el-popover>
  <FormDialog v-if="creating" v-model="creating" title="新建项目" size="sm" confirm-text="创建" append-to-body
    :disabled="!valid" :loading="saving" @submit="create">
    <el-form-item :label="'文件夹 · ' + device">
      <el-select :model-value="folder" aria-label="项目文件夹" placeholder="不关联文件夹" filterable clearable
        :value-on-clear="''" :disabled="saving" @change="changeFolder">
        <el-option v-for="item in options" :key="item.key" :value="item.key"
          :label="item.parent && options.some(o => o.name === item.name && o.key !== item.key) ? item.parent + '/' + item.name : item.name" />
      </el-select>
    </el-form-item>
    <el-form-item label="项目名称">
      <el-input v-model="name" aria-label="项目名称" :placeholder="chosen?.name || '输入项目名称'" :disabled="saving" maxlength="120" />
    </el-form-item>
  </FormDialog>
</template>

<style scoped>
button { display: flex; align-items: center; gap: 8px; padding: 8px 10px; cursor: pointer; text-align: left;
  background: transparent; border: 0; border-radius: var(--lab-radius); color: var(--lab-text); font: inherit; }
button:disabled { cursor: default; }
button:not(:disabled):hover { background: var(--lab-bg-hover); }
button span, small { flex: 1; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
button.project { min-width: 0; gap: 6px; padding: 6px 8px; }
.choices { display: flex; flex-direction: column; max-height: min(60dvh, 420px); }
.choices button { width: 100%; min-width: 0; }
.choices :deep(.el-input__wrapper) { box-shadow: none; }
.projects { overflow: auto; border-block: 1px solid var(--lab-border); padding: 4px 0; margin-block: 4px; }
.choices button[aria-pressed=true] .el-icon:last-child { color: var(--lab-selected-fg); }
.empty, small { display: block; color: var(--lab-text-3); font-size: var(--lab-caption); }
.empty { padding: 10px; text-align: center; }
@media (max-width: 768px) {
  :global(.el-popper.remote-projects) { position: fixed !important; inset: auto 8px max(8px, env(safe-area-inset-bottom)) !important;
    transform: none !important; box-shadow: 0 0 0 100vmax var(--el-overlay-color-lighter) !important; }
  .choices { max-height: 62dvh; }
  .choices::before { content: ''; width: 36px; height: 4px; border-radius: 4px; background: var(--lab-border); margin: 2px auto 4px; }
  .choices button { min-height: 44px; }
}
</style>
