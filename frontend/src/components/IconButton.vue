<script setup lang="ts">
import { ref, watch, type Component } from 'vue'
import { Refresh } from '@element-plus/icons-vue'

// A tool action (DESIGN.md): copy, regenerate, history, print, export, statistics, edit, re-check. Only an icon;
// its name shows in a tooltip and is read out by screen readers. Decisions (保存、提交、通过、删除、新建、发送)
// keep their words. Other attributes (v-if, @click, :disabled, tag / href) go to the button.
// loading is for 刷新: the arrows keep turning and another press waits.
defineOptions({ inheritAttrs: false })
const props = defineProps<{ icon: Component; label: string; placement?: 'top' | 'bottom'; loading?: boolean }>()
// A finger enters but never leaves: the name would stay on the screen after a tap.
const touch = ref(false)
// Whole turns only: an answer within 100 ms would otherwise look as if nothing had happened.
const turning = ref(false)
watch(() => props.loading, on => { if (on) turning.value = true }, { immediate: true })
</script>

<template>
  <!-- trigger-keys: by default the tooltip takes Enter and Space (preventDefault), and the keyboard cannot press the button -->
  <el-tooltip popper-class="lab-icon-hint" :enterable="false" :content="label" :placement="placement ?? 'bottom'" :show-after="300" :trigger-keys="[]" :disabled="touch">
    <!-- the span takes the hover, so a disabled button still says what it does -->
    <span class="icon-button" :class="{ turning }" @pointerenter="touch = $event.pointerType === 'touch'"
      @click.capture="loading && $event.stopPropagation()" @click="turning = icon === Refresh" @animationiteration="turning = loading">
      <el-button v-bind="$attrs" class="icon-only" :icon="icon" :aria-label="label" :aria-busy="loading || undefined" text circle />
    </span>
  </el-tooltip>
</template>

<style scoped>
/* A background action can change under the pointer while a confirmation opens. */
:global(body:has(.el-overlay-message-box) .lab-icon-hint) {
  visibility: hidden;
}
.icon-button {
  display: inline-flex;
}
/* reverse: the arrows of this icon point anticlockwise */
.turning :deep(.el-icon) {
  animation: rotating 0.8s linear infinite reverse;
}
</style>
