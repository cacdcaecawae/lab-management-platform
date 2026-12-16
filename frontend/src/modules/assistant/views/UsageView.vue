<script setup lang="ts">
import { ref, watch } from 'vue'
import PageToolbar from '@/components/PageToolbar.vue'
import FormDialog from '@/components/FormDialog.vue'
import { useAuthStore } from '@/stores/auth'
import { showActionError, showError } from '@/utils/errors'
import { assistant, type Member } from '../api'

const month = ref('')
const auth = useAuthStore()
const members = ref<Member[]>([])
const loading = ref(false)
const saving = ref(false)
const dialog = ref(false)
const member = ref<Member>()
const enabled = ref(false)
const limit = ref(0)
const revision = ref(0)
const number = (n?: number) => (n ?? 0).toLocaleString('zh-CN')

watch(revision, async (_, __, cleanup) => {
  const controller = new AbortController()
  cleanup(() => controller.abort())
  loading.value = true
  members.value = []
  try {
    const data = await assistant.usage(month.value, controller.signal)
    if (!controller.signal.aborted) {
      month.value = data.month
      members.value = data.members
    }
  } catch (e) {
    if (!controller.signal.aborted) showError(e)
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}, { immediate: true })

function edit(row: Member) {
  member.value = row
  enabled.value = row.enabled
  limit.value = row.monthly_requests
  dialog.value = true
}

async function save() {
  if (!member.value?.id || saving.value) return
  saving.value = true
  try {
    await assistant.change(member.value.id, enabled.value, limit.value)
    revision.value++
    dialog.value = false
  } catch (e) {
    showActionError(e)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <el-card shadow="never" v-loading="loading">
    <PageToolbar :foldable="false">
      <el-date-picker v-model="month" type="month" format="YYYY 年 M 月" value-format="YYYY-MM" :clearable="false" aria-label="用量月份" @change="revision++" />
      <span class="unit">网页对话 · 用量单位为 token，缓存已计入输入</span>
      <el-button v-if="auth.showModule('codex') && $router.hasRoute('codex')" @click="$router.push({ name: 'codex' })">本地 Codex 用量</el-button>
    </PageToolbar>
    <el-table :data="members" empty-text="暂无成员">
      <el-table-column label="成员" prop="name" min-width="108" />
      <el-table-column label="网页权限" min-width="96">
        <template #default="{ row }">
          <el-tag class="status-tag" :type="row.active && row.enabled ? 'success' : 'info'">
            {{ !row.active ? '已停用' : row.enabled ? '已开通' : '未开通' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="已请求 / 月上限" min-width="132">
        <template #default="{ row }">{{ number(row.usage?.requests) }} / {{ row.monthly_requests || '不限' }}</template>
      </el-table-column>
      <el-table-column label="已完成" min-width="84">
        <template #default="{ row }">{{ number(row.usage?.completed) }}</template>
      </el-table-column>
      <el-table-column v-for="c in [{ label: '输入', key: 'input_tokens' }, { label: '缓存', key: 'cached_tokens' }, { label: '输出', key: 'output_tokens' }]" :key="c.key" :label="c.label" min-width="96">
        <template #default="{ row }">{{ number(row.usage?.[c.key]) }}</template>
      </el-table-column>
      <el-table-column label="用量未知" min-width="96">
        <template #default="{ row }">{{ row.usage?.unmetered ? row.usage.unmetered + ' 次' : '—' }}</template>
      </el-table-column>
      <el-table-column fixed="right" label="操作" width="112">
        <template #default="{ row }">
          <el-button v-if="row.id && row.active" link type="primary" @click="edit(row as Member)">设置权限</el-button>
        </template>
      </el-table-column>
    </el-table>
  </el-card>
  <FormDialog v-model="dialog" :title="'AI 使用权限 · ' + member?.name" size="sm" :loading="saving" @submit="save">
    <el-form-item label="开通网页对话"><el-switch v-model="enabled" aria-label="开通网页对话" /></el-form-item>
    <el-form-item label="每月网页请求上限（0 表示不限）">
      <el-input-number v-model="limit" :min="0" :max="1000000" :precision="0" :value-on-clear="0" />
    </el-form-item>
  </FormDialog>
</template>

<style scoped>
.unit { color: var(--lab-text-3); font-size: var(--lab-caption); }
</style>
