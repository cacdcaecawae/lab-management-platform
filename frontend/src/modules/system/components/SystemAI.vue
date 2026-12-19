<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Setting } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'
import PageToolbar from '@/components/PageToolbar.vue'
import { errorMessage } from '@/utils/errors'
import { systemApi, type AIService } from '../api'
import AIGatewayForm from './AIGatewayForm.vue'
import AIHealth from './AIHealth.vue'
import FirstUseHolds from './FirstUseHolds.vue'

const panel = ref<AIService>()
const editing = ref(false)
const failure = ref('')
const loading = ref(false)

async function load() {
  loading.value = true
  failure.value = ''
  try {
    panel.value = await systemApi.ai()
    editing.value = !panel.value.managed
  } catch (e) {
    failure.value = errorMessage(e)
  } finally {
    loading.value = false
  }
}
onMounted(load)

function saved(data: AIService) {
  panel.value = data
  editing.value = false
}
</script>

<template>
  <section v-loading="loading" class="service" aria-label="AI 服务">
    <el-alert v-if="failure" type="error" :closable="false" :title="failure">
      <el-button link type="primary" @click="load">重试</el-button>
    </el-alert>
    <template v-if="panel">
      <AIGatewayForm v-if="editing" :key="panel.revision" :panel="panel" @saved="saved" @cancel="editing = false" @reload="load" />
      <template v-else>
        <PageToolbar :foldable="false">
          <h2>Magpie</h2>
          <span class="source">{{ panel.options.url === panel.local_url ? '同一服务器' : '其他服务器' }}</span>
          <template #actions>
            <IconButton label="连接设置" :icon="Setting" @click="editing = true" />
          </template>
        </PageToolbar>
        <FirstUseHolds v-if="!loading && !failure" :key="'holds-' + panel.revision" />
        <AIHealth v-if="!loading" :key="panel.revision" :panel="panel" @saved="saved" @reload="load" />
      </template>
    </template>
  </section>
</template>

<style scoped>
.service { min-height: 180px; }
h2 { margin: 0; font-size: var(--el-font-size-large); font-weight: 600; }
.source { color: var(--lab-text-3); }
</style>
