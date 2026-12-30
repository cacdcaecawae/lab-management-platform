<script setup lang="ts">
import { computed, watch } from 'vue'
import { useRoute } from 'vue-router'
import SystemAccounts from '@/modules/system/components/SystemAccounts.vue'
import SystemAI from '@/modules/system/components/SystemAI.vue'
import SystemGroups from '@/modules/system/components/SystemGroups.vue'
import SystemMail from '@/modules/system/components/SystemMail.vue'
import SystemModules from '@/modules/system/components/SystemModules.vue'
import SystemSkills from '@/modules/system/components/SystemSkills.vue'
import SystemStorage from '@/modules/system/components/SystemStorage.vue'
import SystemNotice from '@/modules/system/components/SystemNotice.vue'
import SystemVersion from '@/modules/system/components/SystemVersion.vue'
import SystemEvents from '../components/SystemEvents.vue'
import SystemLoginEvents from '@/components/SystemLoginEvents.vue'
import { useOpsStore } from '@/stores/ops'

// Every 系统管理 page (modules/system/index.ts), one per sidebar item. The status and the version are the ones the
// sidebar marks, so these pages read and refresh them in the shared store.
const route = useRoute()
const page = computed(() => route.name)
const ops = useOpsStore()
// On every page: this view stays mounted while moving between them (RoutePage), and a check that failed is asked again.
watch(page, () => ops.load(), { immediate: true })
</script>

<template>
  <SystemAI v-if="page === 'system-ai'" />
  <el-card v-else class="card">
    <SystemStorage v-if="page === 'system-storage'" v-model:info="ops.storage" />
    <SystemAccounts v-else-if="page === 'system-accounts'" />
    <SystemGroups v-else-if="page === 'system-groups'" />
    <SystemModules v-else-if="page === 'system-modules'" />
    <SystemSkills v-else-if="page === 'system-skills'" />
    <SystemMail v-else-if="page === 'system-mail'" />
    <template v-else-if="page === 'system-version'">
      <SystemVersion v-model:info="ops.version" />
      <SystemNotice />
    </template>
    <SystemLoginEvents v-else-if="page === 'system-logins'" />
    <SystemEvents v-else-if="page === 'system-events'" />
  </el-card>
</template>
