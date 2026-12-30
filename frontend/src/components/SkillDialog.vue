<script setup lang="ts">
import { computed, reactive, ref, useTemplateRef } from 'vue'
import { ElMessage } from 'element-plus'
import { FolderOpened } from '@element-plus/icons-vue'
import { skillsApi, type Skill, type SkillContent, type SkillFile } from '@/api/agent'
import FormDialog from '@/components/FormDialog.vue'
import { droppedFiles, type DroppedFile } from '@/utils/dropped'
import { useFieldErrors } from '@/utils/errors'
import { formatSize } from '@/utils/format'
import { packed, readSkillFolder, type SkillFolder } from '@/utils/skillFolder'

// Publish a skill or a new version of one: choose the zip or the folder, which fills the form, or write the text here.
const props = defineProps<{ skill?: Skill; group?: { id: number; name: string } }>()
const emit = defineEmits<{ close: []; saved: [skill: Skill] }>()
const form = reactive({ name: '', description: props.skill?.description ?? '', text: props.skill?.text ?? '' })
const errors = useFieldErrors(['name', 'description', 'text', 'file'], 'name')
const folder = ref<SkillFolder>()
const writing = ref(!!props.skill) // the form comes with a package; empty fields would look like work to do
const reading = ref(false)
const saving = ref(false)
const over = ref(false)
const directory = useTemplateRef<HTMLInputElement>('directory')
const archive = useTemplateRef<HTMLInputElement>('archive')
const files = computed<SkillFile[]>(() => folder.value
  ? Object.entries(folder.value.files).map(([name, data]) => ({ name, size: data.length })) : props.skill?.files ?? [])

async function take(picked: DroppedFile[] | Promise<DroppedFile[]>) {
  reading.value = true
  try {
    const found = await readSkillFolder(await picked)
    folder.value = found
    writing.value = true
    if (!props.skill) form.name = found.name
    form.description = found.description || form.description
    form.text = found.text
    errors.clear()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '无法读取这个文件夹')
  } finally {
    reading.value = false
  }
}
function choose(event: Event) {
  const field = event.target as HTMLInputElement
  const picked = Array.from(field.files ?? []).map((file) => ({ file, path: file.webkitRelativePath }))
  field.value = '' // the same folder again, after a correction in it
  if (picked.length) void take(picked)
}
function drop(event: DragEvent) {
  over.value = false
  if (event.dataTransfer && !saving.value) void take(droppedFiles(event.dataTransfer))
}

async function save() {
  saving.value = true
  errors.clear()
  const content: SkillContent = { description: form.description, text: form.text, file: folder.value && packed(folder.value.files) }
  try {
    const saved = props.skill ? await skillsApi.update(props.skill.id, content, props.group?.id)
      : await skillsApi.create({ ...content, name: 'phase-' + form.name }, props.group?.id)
    ElMessage.success('已发布')
    emit('saved', saved)
  } catch (e) {
    errors.handle(e)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <FormDialog :model-value="true" :title="(skill ? `更新 ${skill.name}` : '发布 skill') + (group ? ` · ${group.name}` : '')" size="lg" confirm-text="发布" :loading="saving"
    :disabled="reading || !(skill || form.name) || !form.description.trim() || !form.text.trim()"
    @update:model-value="emit('close')" @submit="save">
    <template #before>
      <div v-loading="reading" class="drop" :class="{ over, first: !writing }" @dragover.prevent="over = true" @dragleave.self="over = false" @drop.prevent="drop">
        <el-icon class="symbol"><FolderOpened /></el-icon>
        <span>把 skill 的 zip 或文件夹拖到这里</span>
        <span class="choices">
          <el-button :disabled="saving" @click="archive?.click()">选择 zip</el-button>
          <el-button :disabled="saving" @click="directory?.click()">选择文件夹</el-button>
        </span>
        <el-button v-if="!writing" link type="primary" @click="writing = true">没有现成的，直接写</el-button>
        <input ref="directory" type="file" webkitdirectory hidden @change="choose" />
        <input ref="archive" type="file" accept=".zip,.skill" hidden @change="choose" />
      </div>
      <el-alert v-if="folder?.personal.length" type="warning" :closable="false" title="这些文件里有本机路径或密钥">
        {{ folder.personal.join('、') }}
      </el-alert>
    </template>
    <template v-if="writing">
      <el-form-item v-if="!skill" label="名称" required :error="errors.fe('name')">
        <el-input v-model="form.name" maxlength="58" placeholder="weekly-report-ppt"><template #prepend>phase-</template></el-input>
      </el-form-item>
      <el-form-item label="介绍" required :error="errors.fe('description')">
        <el-input v-model="form.description" type="textarea" autosize maxlength="1024" placeholder="做什么用、什么时候用。AI 靠这句决定要不要用它" />
      </el-form-item>
      <el-form-item label="说明书" required :error="errors.fe('text')">
        <el-input v-model="form.text" type="textarea" class="text" :autosize="{ minRows: 8, maxRows: 11 }" maxlength="200000" placeholder="一步步写清楚怎么做，可以用 Markdown" />
      </el-form-item>
      <el-form-item v-if="files.length || errors.fe('file')" :label="`其他文件 ${files.length} 个`" :error="errors.fe('file')">
        <ul class="files" tabindex="0" aria-label="其他文件">
          <li v-for="file in files" :key="file.name"><span>{{ file.name }}</span><small>{{ formatSize(file.size) }}</small></li>
        </ul>
      </el-form-item>
    </template>
  </FormDialog>
</template>

<style scoped>
.drop {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 12px;
  margin-bottom: 16px;
  padding: 20px 16px;
  border: 1px dashed var(--lab-border);
  border-radius: var(--lab-radius);
  background: var(--lab-bg-subtle);
}
.drop.first { flex-direction: column; gap: 16px; padding: 40px 16px; }
.choices { display: flex; gap: 8px; }
.choices .el-button { margin: 0; }
.drop.over { border-color: var(--el-color-primary); background: var(--lab-selected-bg); }
.symbol { color: var(--lab-text-3); font-size: var(--lab-heading); }
.el-alert { margin-bottom: 16px; }
.el-alert :deep(.el-alert__description) { overflow-wrap: anywhere; }
.text :deep(textarea) { font-family: var(--lab-mono); }
.files { width: 100%; max-height: 160px; margin: 0; padding: 0; overflow: auto; list-style: none; line-height: 1.8; }
.files li { display: flex; justify-content: space-between; gap: 12px; }
.files span { min-width: 0; overflow-wrap: anywhere; }
.files small { flex: none; color: var(--lab-text-3); font-size: var(--lab-caption); }
</style>
