<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Finished, Refresh } from '@element-plus/icons-vue'
import { ApiError } from '@/api/client'
import IconButton from '@/components/IconButton.vue'
import FormDialog from '@/components/FormDialog.vue'
import { errorMessage, showActionError } from '@/utils/errors'
import { systemApi, type FirstUseHold } from '../api'

const holds = ref<FirstUseHold[]>([])
const failure = ref('')
const steps = { create: '创建调用方', limit: '设置额度', key: '配置密钥' }
const selected = ref<FirstUseHold>()
const reviewing = ref(false)
const confirmed = ref(false)
const saving = ref(false)

async function load() {
  holds.value = []
  failure.value = ''
  try {
    holds.value = await systemApi.firstUseHolds()
  } catch (e) {
    failure.value = errorMessage(e)
  }
}
onMounted(load)

function review(row: FirstUseHold) {
  selected.value = row
  confirmed.value = false
  reviewing.value = true
}

async function confirm() {
  if (saving.value || !reviewing.value || !confirmed.value || !selected.value) return
  saving.value = true
  try {
    await systemApi.confirmFirstUse(selected.value)
    ElMessage.success(`已核对，请${selected.value.member}重新尝试开通`)
  } catch (e) {
    showActionError(e)
    confirmed.value = false
    if (!(e instanceof ApiError && [404, 409].includes(e.status))) return
  } finally {
    saving.value = false
  }
  reviewing.value = false
  await load()
}
</script>

<template>
  <el-alert v-if="failure" type="error" :closable="false" :title="'开通记录读取失败。' + failure">
    <IconButton label="重试" :icon="Refresh" @click="load" />
  </el-alert>
  <section v-else-if="holds.length" class="holds" aria-label="首次开通待核对">
    <h3>首次开通待核对</h3>
    <el-table :data="holds" empty-text="暂无待核对成员" row-key="id">
      <el-table-column prop="member" label="成员" />
      <el-table-column prop="group" label="课题组" />
      <el-table-column label="待核对步骤">
        <template #default="{ row }">{{ steps[(row as FirstUseHold).stage] }}</template>
      </el-table-column>
      <el-table-column label="操作" fixed="right" width="72" align="center">
        <template #default="{ row }">
          <IconButton :label="'核对 ' + row.member" :icon="Finished" :disabled="saving" @click="review(row as FirstUseHold)" />
        </template>
      </el-table-column>
    </el-table>
    <FormDialog v-model="reviewing" title="核对首次开通" size="sm" confirm-text="确认核对" :loading="saving"
      :disabled="!confirmed" :before-close="(done: () => void) => { if (!saving) done() }" @submit="confirm">
      <template v-if="selected">
        <p>{{ selected.group }} · {{ selected.member }} · {{ steps[selected.stage] }}</p>
        <el-form-item label="Magpie 调用方">
          <code class="mono">{{ selected.label }}</code>
        </el-form-item>
        <el-checkbox v-model="confirmed" :disabled="saving">已确认旧请求结束且没有重复记录</el-checkbox>
      </template>
    </FormDialog>
  </section>
</template>

<style scoped>
.holds { margin-bottom: 24px; }
h3 { margin: 0 0 8px; font-size: var(--el-font-size-medium); font-weight: 600; }
p { margin: 0 0 16px; overflow-wrap: anywhere; }
code { user-select: all; }
</style>
