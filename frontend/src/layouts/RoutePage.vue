<script setup lang="ts">
import { provide, ref, toRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { consumeSavedEditorReplacement } from '@/router/saved-editor'
import { moduleClosed } from '@/composables/useUnsavedGuard'

// Only the business page is paused. Account dialogs in the sidebar remain available.
const props = defineProps<{ closed?: boolean; keepChat?: boolean }>()
provide(moduleClosed, toRef(() => !!props.closed))
const router = useRouter()
const instance = ref(0)
watch(router.currentRoute, (to, from) => {
  // Reselecting another record must reload setup data. Only the initiating
  // save can retain its editor instance across a create -> saved replacement.
  if (to.params.id !== from.params.id && !consumeSavedEditorReplacement(router, from, to)) instance.value++
}, { flush: 'sync' })
</script>

<template>
  <RouterView v-slot="{ Component, route }">
    <KeepAlive :include="keepChat ? 'ChatView' : []">
      <component :is="Component" :key="route.name === 'ai' ? 'ai' : instance" />
    </KeepAlive>
  </RouterView>
</template>
