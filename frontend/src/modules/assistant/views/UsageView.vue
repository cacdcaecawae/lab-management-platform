<script setup lang="ts">
import AIHealthCard from '@/components/AIHealthCard.vue'
import AIUsagePanel from '@/components/AIUsagePanel.vue'
import { useAuthStore } from '@/stores/auth'
import { assistant, modelNames } from '../api'

const auth = useAuthStore()
</script>

<template>
  <AIUsagePanel :load-names="auth.showModule('ai') ? modelNames : undefined">
    <template #health><AIHealthCard :read="assistant.health" /></template>
  </AIUsagePanel>
</template>
