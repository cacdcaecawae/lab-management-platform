<script setup lang="ts">
import { ref } from 'vue'
import { EditPen } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import FormDialog from '@/components/FormDialog.vue'
import IconButton from '@/components/IconButton.vue'
import { showActionError } from '@/utils/errors'
import { assistant, type Member } from './api'

defineProps<{ rows: Member[] }>()
const emit = defineEmits<{ saved: [] }>()
const member = ref<Member>()
const open = ref(false)
const busy = ref(false)
const enabled = ref(false)
const unlimited = ref(false)
const limit = ref<number>()

function edit(row: Member) {
  member.value = row
  enabled.value = row.enabled
  unlimited.value = row.monthly_requests === 0
  limit.value = row.monthly_requests || undefined
  open.value = true
}
async function save(row: Member, active: boolean, requests: number) {
  if (busy.value) return
  busy.value = true
  try {
    await assistant.change(row, active, requests)
    open.value = false
    ElMessage.success('已保存网页权限')
    emit('saved')
  } catch (e) {
    showActionError(e)
  } finally {
    busy.value = false
  }
}
function toggle(row: Member) {
  void save(row, !row.enabled, row.monthly_requests)
  return false
}
</script>

<template>
  <table class="members web" aria-label="网页权限">
    <thead><tr><th>成员</th><th>网页对话</th><th>本月请求 / 上限</th><th>本月完成</th><th>启用</th><th>操作</th></tr></thead>
    <tbody>
      <tr v-for="row in rows" :key="row.id!">
        <th scope="row">{{ row.name }}</th>
        <td class="state">
          <el-tag class="status-tag" :type="row.active && row.enabled ? 'success' : 'info'">
            {{ !row.active ? '账号停用' : row.enabled ? '已开通' : '未开通' }}
          </el-tag>
        </td>
        <td class="meter">
          <span class="mobile">本月 </span>{{ (row.usage?.requests ?? 0).toLocaleString() }} / {{ row.monthly_requests ? row.monthly_requests.toLocaleString() : '不限' }}
        </td>
        <td class="completed"><span class="mobile">完成 </span>{{ row.usage?.completed ?? 0 }}</td>
        <td class="switch">
          <el-switch :model-value="row.enabled && row.active" :before-change="() => toggle(row)"
            :disabled="busy || !row.active" :aria-label="row.name + ' 网页对话'" />
        </td>
        <td class="action">
          <IconButton v-if="row.active" :icon="EditPen" label="设置权限" :disabled="busy" @click="edit(row)" />
        </td>
      </tr>
    </tbody>
  </table>
  <el-empty v-if="!rows.length" description="没有匹配的成员" />
  <FormDialog v-model="open" :title="'网页权限 · ' + member?.name" size="sm" :loading="busy"
    :disabled="!unlimited && !limit" :before-close="(done: () => void) => { if (!busy) done() }"
    @submit="member && save(member, enabled, unlimited ? 0 : limit!)">
    <el-form-item label="网页对话"><el-switch v-model="enabled" aria-label="网页对话" :disabled="busy" /></el-form-item>
    <el-form-item label="每月请求上限">
      <el-radio-group v-model="unlimited" aria-label="每月请求上限" :disabled="busy">
        <el-radio-button :value="true">不限</el-radio-button>
        <el-radio-button :value="false">指定次数</el-radio-button>
      </el-radio-group>
    </el-form-item>
    <el-form-item v-if="!unlimited" label="请求次数" required>
      <el-input-number v-model="limit" :min="0" :max="1000000" :controls="false" :precision="0" :disabled="busy" />
    </el-form-item>
  </FormDialog>
</template>
