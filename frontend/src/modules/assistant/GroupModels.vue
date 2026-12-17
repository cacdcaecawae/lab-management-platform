<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Star, StarFilled, Refresh } from '@element-plus/icons-vue'
import { ApiError } from '@/api/client'
import IconButton from '@/components/IconButton.vue'
import PageToolbar from '@/components/PageToolbar.vue'
import { errorMessage, showActionError } from '@/utils/errors'
import { assistant, type ModelSettings } from './api'

const settings = ref<ModelSettings>()
const selected = ref<string[]>([])
const failure = ref('')
const busy = ref(false)
const changed = computed(() => JSON.stringify(settings.value?.selected) !== JSON.stringify(selected.value))

async function load() {
  busy.value = true
  failure.value = ''
  try {
    settings.value = await assistant.models()
    selected.value = [...settings.value.selected]
  } catch (e) {
    failure.value = errorMessage(e)
  } finally {
    busy.value = false
  }
}
onMounted(load)

async function save() {
  if (!settings.value || busy.value) return
  const current = settings.value.selected
  if ((current.length !== selected.value.length || current.some(m => !selected.value.includes(m)))
    && !await ElMessageBox.confirm(
    '网页和电脑将使用这一组模型。现有电脑密钥和未激活的配置包会失效，需要重新领取。', '更新本组模型',
    { confirmButtonText: '保存', cancelButtonText: '取消' },
  ).then(() => true, () => false)) return
  busy.value = true
  try {
    settings.value = await assistant.saveModels(settings.value.revision, selected.value)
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
  <section v-loading="busy">
    <PageToolbar :foldable="false">
      <strong>本组可用模型</strong>
      <template #actions>
        <el-button v-if="changed && settings" type="primary" :disabled="!selected.length || busy" @click="save">保存</el-button>
        <IconButton v-else label="刷新模型" :icon="Refresh" :disabled="busy" @click="load" />
      </template>
    </PageToolbar>
    <el-alert v-if="failure" :title="failure" type="error" :closable="false" />
    <el-checkbox-group v-else-if="settings" v-model="selected" :disabled="busy" aria-label="本组可用模型">
      <div v-for="m in settings.models" :key="m" class="model">
        <el-checkbox :value="m" :label="m" />
        <el-tag v-if="selected[0] === m" type="primary">默认</el-tag>
        <IconButton :label="selected[0] === m ? '默认模型' : '设为默认模型'"
          :icon="selected[0] === m ? StarFilled : Star" :disabled="busy || !selected.includes(m) || selected[0] === m"
          @click="selected = [m, ...selected.filter(v => v !== m)]" />
      </div>
    </el-checkbox-group>
    <el-empty v-if="settings && !settings.models.length" description="尚未接入模型" />
  </section>
</template>

<style scoped>
.model { display: flex; align-items: center; gap: 12px; border-top: 1px solid var(--lab-border); padding: 12px 0; }
.model .el-checkbox { flex: 1; min-width: 0; height: auto; margin: 0; }
.model :deep(.el-checkbox__label) { white-space: normal; overflow-wrap: anywhere; }
</style>
