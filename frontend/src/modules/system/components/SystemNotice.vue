<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import type { SiteNotice } from '@/api/types'
import { systemApi } from '@/modules/system/api'
import { useAuthStore } from '@/stores/auth'
import { useFieldErrors } from '@/utils/errors'
import { useUnsavedGuard } from '@/composables/useUnsavedGuard'

// The banner above every signed-in page (layouts/SiteNotice.vue). Publishing new words makes a new notice, which
// shows again to whoever closed the last one; others get it when they next load a page.
const form = reactive({ text: '', detail: '' })
const saved = ref<SiteNotice | null>(null)
const saving = ref<'publish' | 'remove' | null>(null)
const errors = useFieldErrors(['text', 'detail'])
const auth = useAuthStore()
const { markSaved } = useUnsavedGuard(form, () => !!saved.value)

function fill(notice: SiteNotice) {
  saved.value = notice
  Object.assign(form, { text: notice.text, detail: notice.detail })
  markSaved()
  if (auth.user) auth.user.notice = notice.text ? notice : null // the ops account sees it at once
}

onMounted(async () => {
  try {
    fill(await systemApi.notice())
  } catch (e) {
    errors.handle(e)
  }
})

async function save(remove: boolean) {
  if (!saved.value || saving.value || (!remove && !form.text.trim())) return
  saving.value = remove ? 'remove' : 'publish'
  try {
    fill(await systemApi.saveNotice(remove ? { text: '', detail: '' } : { ...form }))
    errors.clear()
    ElMessage.success(remove ? '已撤下' : '已发布，其他人刷新页面后可见')
  } catch (e) {
    errors.handle(e)
  } finally {
    saving.value = null
  }
}
</script>

<template>
  <h3 class="section">公告</h3>
  <el-form class="notice-form" label-position="top" :disabled="!saved || !!saving" @submit.prevent="save(false)">
    <el-form-item label="横幅文字" :error="errors.fe('text')">
      <el-input v-model="form.text" maxlength="120" show-word-limit placeholder="如 Phase 已更新到 v0.6.0，今晚 22:00 停机 10 分钟" />
    </el-form-item>
    <el-form-item label="详情" :error="errors.fe('detail')">
      <el-input v-model="form.detail" type="textarea" :autosize="{ minRows: 4, maxRows: 12 }" maxlength="2000" show-word-limit />
    </el-form-item>
    <el-alert v-for="msg in errors.others.value" :key="msg" :title="msg" type="error" :closable="false" />
    <div class="actions">
      <el-button type="primary" native-type="submit" :loading="saving === 'publish'" :disabled="!form.text.trim()">发布</el-button>
      <el-button v-if="saved?.text" :loading="saving === 'remove'" @click="save(true)">撤下</el-button>
    </div>
  </el-form>
</template>

<style scoped>
.section {
  margin: 28px 0 12px;
  font-size: var(--el-font-size-medium);
}
.notice-form {
  max-width: 560px;
}
</style>
