<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import PageToolbar from '@/components/PageToolbar.vue'
import AIUsagePanel from '@/components/AIUsagePanel.vue'
import { errorMessage } from '@/utils/errors'
import { systemApi, type AIService } from '../api'
import AIGatewayForm from './AIGatewayForm.vue'
import AIHealth from './AIHealth.vue'
import FirstUseHolds from './FirstUseHolds.vue'

const panel = ref<AIService>()
const route = useRoute()
const router = useRouter()
const failure = ref<{ message: string; groupsOnly: boolean }>()
const loading = ref(false)

async function load(groupsOnly = false) {
  if (loading.value) return
  loading.value = true
  failure.value = undefined
  try {
    const next = await systemApi.ai()
    // Refreshing a usage tab must not replace a connection draft or its revision.
    if (groupsOnly && panel.value) panel.value.groups = next.groups
    else panel.value = next
  } catch (e) {
    failure.value = { message: errorMessage(e), groupsOnly }
  } finally {
    loading.value = false
  }
}
onMounted(load)

async function closeSettings(data?: AIService) {
  const navigation = router.replace({ query: { ...route.query, tab: 'health' } })
  // On first setup the panel mounts immediately and would fetch the site ledger on the default tab.
  if (!panel.value?.managed) await navigation
  if (data) panel.value = data
}
</script>

<template>
  <section v-loading="loading" class="service" aria-label="AI 服务">
    <el-alert v-if="failure" type="error" :closable="false" :title="failure.message">
      <el-button link type="primary" @click="load(failure.groupsOnly)">重试</el-button>
    </el-alert>
    <el-card v-if="panel && !panel.managed" shadow="never">
      <AIGatewayForm :key="panel.revision" :panel="panel" @saved="closeSettings" @reload="load" />
    </el-card>
    <AIUsagePanel v-else-if="panel" :groups="panel.groups" @refresh-groups="load(true)">
      <template #health>
        <PageToolbar :foldable="false">
          <h2>Magpie</h2>
          <span class="source">{{ panel.options.url === panel.local_url ? '同一服务器' : '其他服务器' }}</span>
        </PageToolbar>
        <FirstUseHolds v-if="!loading && !failure" :key="'holds-' + panel.revision" />
        <AIHealth v-if="!loading" :key="panel.revision" :panel="panel" @saved="panel = $event" @reload="load" />
      </template>
      <template #settings>
        <AIGatewayForm :key="panel.revision" :panel="panel" @saved="closeSettings" @cancel="closeSettings()" @reload="load" />
      </template>
    </AIUsagePanel>
  </section>
</template>

<style scoped>
.service { min-height: 180px; }
h2 { margin: 0; font-size: var(--el-font-size-large); font-weight: 600; }
.source { color: var(--lab-text-3); }
</style>
