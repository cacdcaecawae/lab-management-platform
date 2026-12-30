<script setup lang="ts">
import { computed, onMounted, ref, useTemplateRef } from 'vue'
import type { SystemGroup } from '@/api/types'
import PageToolbar from '@/components/PageToolbar.vue'
import SkillsPanel from '@/components/SkillsPanel.vue'
import { loadOptions } from '@/composables/useOptions'
import { showError } from '@/utils/errors'
import { systemApi } from '../api'

const groups = ref<SystemGroup[]>()
const picked = ref<number>()
const group = computed(() => groups.value?.find((g) => g.id === picked.value) ?? groups.value?.[0])
const panel = useTemplateRef('panel')
onMounted(async () => {
  try {
    groups.value = await loadOptions(systemApi.groups({ page_size: 100 }))
  } catch (e) {
    showError(e)
  }
})
</script>

<template>
  <template v-if="group">
    <PageToolbar :foldable="false">
      <el-select :model-value="group.id" aria-label="课题组" filterable @update:model-value="picked = $event">
        <el-option v-for="g in groups" :key="g.id" :label="g.name" :value="g.id" />
      </el-select>
      <template #actions><el-button type="primary" @click="panel?.publish()">发布</el-button></template>
    </PageToolbar>
    <SkillsPanel ref="panel" :group="group" manages />
  </template>
  <el-empty v-else-if="groups" description="暂无课题组" :image-size="64" />
</template>
