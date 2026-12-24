<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage, type UploadFile } from 'element-plus'
import { Download } from '@element-plus/icons-vue'
import { showActionError } from '@/utils/errors'
import { useAuthStore } from '@/stores/auth'
import { reportsApi } from '../api'

// The group's own form of a report: everyone downloads it, an advisor or a manager puts it here.
const name = defineModel<string>({ required: true })
const auth = useAuthStore()
const sending = ref(false)
async function put(picked: UploadFile) {
  if (!picked.raw) return
  sending.value = true
  try {
    name.value = (await reportsApi.setTemplate(picked.raw)).template
    ElMessage.success('模板已更新')
  } catch (e) {
    showActionError(e)
  } finally {
    sending.value = false
  }
}
</script>

<template>
  <div v-if="name || auth.isSupervisor" class="template">
    <el-upload v-if="auth.isSupervisor" :auto-upload="false" :show-file-list="false" :disabled="sending" :on-change="put">
      <el-button :text="!!name" :loading="sending">{{ name ? '更换模板' : '上传周报模板' }}</el-button>
    </el-upload>
    <el-button v-if="name" :icon="Download" tag="a" :href="reportsApi.templateUrl">下载周报模板</el-button>
  </div>
</template>

<style scoped>
.template {
  display: flex;
  align-items: center;
  gap: 8px;
}
.template .el-button {
  margin: 0;
}
</style>
