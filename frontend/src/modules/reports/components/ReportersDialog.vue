<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import type { Reporter } from '@/api/types'
import { IDENTITY_LABELS, ROLE_LABELS } from '@/utils/format'
import { showError } from '@/utils/errors'
import FormDialog from '@/components/FormDialog.vue'
import TemplateButtons from './TemplateButtons.vue'
import { reportsApi } from '../api'

// Who owes a weekly report: every student at first, 其他 only when ticked here. The rest are in no list of missing ones and get no reminder.
const open = defineModel<boolean>({ required: true })
const emit = defineEmits<{ saved: [students: Reporter[]] }>()
const students = ref<Reporter[]>([])
const template = ref('')
const picked = reactive(new Set<number>())
const loading = ref(false)
const saving = ref(false)

watch(open, async (now) => {
  if (!now) return
  loading.value = true
  try {
    const [found, { template: name }] = await Promise.all([reportsApi.reporters(), reportsApi.owed()])
    students.value = found
    template.value = name
    picked.clear()
    for (const s of students.value) if (s.required) picked.add(s.id)
  } catch (e) {
    open.value = false
    showError(e)
  } finally {
    loading.value = false
  }
})

const KINDS: Record<string, string> = { ...IDENTITY_LABELS, student: '未填身份', other: ROLE_LABELS.other! }
const groups = computed(() => Object.entries(KINDS).map(([kind, name]) => {
  const people = students.value.filter((s) => (s.identity || s.role) === kind)
  return { name, people, count: people.filter((s) => picked.has(s.id)).length }
}).filter((g) => g.people.length))
const set = (people: Reporter[], on: unknown) => { for (const { id } of people) if (on) picked.add(id); else picked.delete(id) }

async function save() {
  // Only what was changed: someone who joins meanwhile keeps their own setting.
  const changes = students.value.filter((s) => s.required !== picked.has(s.id)).map(({ id }) => ({ id, required: picked.has(id) }))
  if (!changes.length) return void (open.value = false)
  saving.value = true
  try {
    emit('saved', await reportsApi.setReporters(changes))
    open.value = false
    ElMessage.success('已保存')
  } catch (e) {
    showError(e)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <FormDialog v-model="open" title="周报设置" :loading="saving" :disabled="loading" @submit="save">
    <div v-loading="loading" class="groups">
      <h3>周报模板</h3>
      <TemplateButtons v-if="!loading" v-model="template" />
      <h3>谁要交</h3>
      <section v-for="g in groups" :key="g.name">
        <el-checkbox class="all" :model-value="g.count === g.people.length" :indeterminate="g.count > 0 && g.count < g.people.length" @change="(on) => set(g.people, on)">
          {{ g.name }}<span>{{ g.count }} / {{ g.people.length }}</span>
        </el-checkbox>
        <div class="people">
          <el-checkbox v-for="s in g.people" :key="s.id" :model-value="picked.has(s.id)" @change="(on) => set([s], on)">{{ s.name }}</el-checkbox>
        </div>
      </section>
    </div>
  </FormDialog>
</template>

<style scoped>
.groups {
  display: grid;
  min-height: 160px;
  gap: 20px;
}
h3 {
  margin: 0;
  font-size: var(--lab-heading);
  font-weight: 600;
}
.all {
  height: 32px;
  font-weight: 600;
}
.all span {
  margin-left: 8px;
  color: var(--lab-text-3);
  font-variant-numeric: tabular-nums;
  font-weight: 400;
}
.people {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(104px, 1fr));
  gap: 0 8px;
  padding-left: 24px;
}
.people .el-checkbox {
  height: 36px;
  margin: 0;
}
/* the ticks say who; thirty blue names would shout */
.groups :deep(.el-checkbox__label) {
  color: var(--lab-text);
}
</style>
