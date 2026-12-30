<script setup lang="ts">
import { useTemplateRef } from 'vue'
import PageHeader from '@/components/PageHeader.vue'
import SkillsPanel from '@/components/SkillsPanel.vue'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const panel = useTemplateRef('panel')
</script>

<template>
  <el-card class="form-page" shadow="never">
    <template #header>
      <PageHeader :back="{ name: 'security' }" title="组内 skill">
        <el-button v-if="auth.isManager" type="primary" @click="panel?.publish()">发布</el-button>
      </PageHeader>
    </template>
    <SkillsPanel ref="panel" :manages="auth.isManager" />
  </el-card>
</template>
