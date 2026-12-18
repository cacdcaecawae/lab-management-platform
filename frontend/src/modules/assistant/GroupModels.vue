<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Star, StarFilled, Refresh } from '@element-plus/icons-vue'
import { ApiError } from '@/api/client'
import IconButton from '@/components/IconButton.vue'
import FormDialog from '@/components/FormDialog.vue'
import { errorMessage, showActionError } from '@/utils/errors'
import { assistant, type ModelSettings } from './api'

const open = defineModel<boolean>({ required: true })
const emit = defineEmits<{ saved: [] }>()
const inherit = ref(true)
const settings = ref<ModelSettings>()
const selected = ref<string[]>([])
const failure = ref('')
const busy = ref(false)
const choices = computed(() => inherit.value ? settings.value?.models ?? [] : selected.value)
const changed = computed(() => inherit.value !== settings.value?.inherit ||
  JSON.stringify(settings.value?.selected) !== JSON.stringify(choices.value))

async function load() {
  busy.value = true
  failure.value = ''
  try {
    settings.value = await assistant.models()
    selected.value = [...settings.value.selected]
    inherit.value = settings.value.inherit
  } catch (e) {
    failure.value = errorMessage(e)
  } finally {
    busy.value = false
  }
}
onMounted(load)
function close(done: () => void) { if (!busy.value) done() }

async function save() {
  if (!settings.value || busy.value) return
  const current = settings.value.selected
  const next = choices.value
  if ((current.length !== next.length || current.some(m => !next.includes(m)))
    && !await ElMessageBox.confirm(
    '网页和电脑将使用这一组模型。现有电脑密钥和未激活的配置包会失效，需要重新领取。', '更新本组模型',
    { confirmButtonText: '保存', cancelButtonText: '取消' },
  ).then(() => true, () => false)) return
  busy.value = true
  try {
    settings.value = await assistant.saveModels(settings.value.revision, next, inherit.value)
    emit('saved')
    open.value = false
    ElMessage.success('已更新本组模型')
  } catch (e) {
    showActionError(e)
    if (e instanceof ApiError && e.status === 409) await load()
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <FormDialog v-model="open" title="本组模型权限" size="sm" :loading="busy" :before-close="close"
    :disabled="!settings || !choices.length || !changed || !!failure" @submit="save">
    <el-alert v-if="failure" :title="failure" type="error" :closable="false">
      <IconButton label="刷新模型" :icon="Refresh" @click="load" />
    </el-alert>
    <template v-else-if="settings">
      <el-radio-group v-model="inherit" aria-label="模型范围" :disabled="busy">
        <el-radio-button :value="true">跟随站点</el-radio-button>
        <el-radio-button :value="false">自选模型</el-radio-button>
      </el-radio-group>
      <el-checkbox-group v-if="!inherit" v-model="selected" :disabled="busy" aria-label="本组可用模型">
        <div v-for="m in settings.models" :key="m" class="model">
          <el-checkbox :value="m" :label="m" />
          <el-tag v-if="selected[0] === m" class="status-tag" type="primary">默认</el-tag>
          <IconButton :label="selected[0] === m ? '默认模型' : '设为默认模型'"
            :icon="selected[0] === m ? StarFilled : Star" :disabled="busy || !selected.includes(m) || selected[0] === m"
            @click="selected = [m, ...selected.filter(v => v !== m)]" />
        </div>
      </el-checkbox-group>
      <template v-else>
        <div v-for="m in settings.models" :key="m" class="model">
          {{ m }} <el-tag v-if="settings.models[0] === m" class="status-tag" type="primary">默认</el-tag>
        </div>
      </template>
      <el-empty v-if="!settings.models.length" description="尚未接入模型" />
    </template>
  </FormDialog>
</template>

<style scoped>
.el-radio-group { margin-bottom: 16px; }
.model { display: flex; overflow-wrap: anywhere; align-items: center; gap: 12px; border-top: 1px solid var(--lab-border); padding: 12px 0; }
.model .el-checkbox { flex: 1; min-width: 0; height: auto; margin: 0; }
.model :deep(.el-checkbox__label) { white-space: normal; overflow-wrap: anywhere; }
</style>
