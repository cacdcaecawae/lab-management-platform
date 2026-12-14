<script setup lang="ts">
defineProps<{ issue?: { message: string; retryable: boolean } }>()
defineEmits<{ retry: [] }>()
</script>

<template>
  <el-alert v-if="issue" :type="issue.retryable ? 'error' : 'warning'" :closable="false" show-icon>
    <template #title>
      {{ issue.message }}
      <el-button v-if="issue.retryable" link type="primary" @click="$emit('retry')">重试</el-button>
    </template>
  </el-alert>
  <div v-else v-loading="true" class="loading" role="status" aria-label="正在加载统计" />
</template>

<style scoped>
.loading {
  min-height: 96px;
}
</style>
