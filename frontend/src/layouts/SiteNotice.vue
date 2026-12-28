<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useTemplateRef, watch } from 'vue'
import { Close } from '@element-plus/icons-vue'
import { NOTICE_CLOSED, useAuthStore } from '@/stores/auth'

// The ops account's notice (系统管理 → 版本) above every signed-in page. × hides it in this browser until the next
// sign-in (stores/auth clears the key) or a new notice. It scrolls away with the page; --lab-notice-h is the part
// still on screen, so the sticky sidebar and the full-height pages leave room for it.
const auth = useAuthStore()
const notice = computed(() => auth.user?.notice ?? null)
const closed = ref(localStorage.getItem(NOTICE_CLOSED))
const shown = computed(() => !!notice.value?.text && notice.value.at !== closed.value)
const detailOpen = ref(false)
const bar = useTemplateRef<HTMLElement>('bar')

function close() {
  closed.value = notice.value!.at
  localStorage.setItem(NOTICE_CLOSED, closed.value ?? '')
}

const root = document.documentElement.style
function fit() {
  if (bar.value) root.setProperty('--lab-notice-h', `${Math.max(0, bar.value.offsetHeight - window.scrollY)}px`)
  else root.removeProperty('--lab-notice-h')
}
watch(() => shown.value && `${notice.value!.text}|${!!notice.value!.detail}`, fit, { flush: 'post' }) // words or 查看详情 may wrap
onMounted(() => {
  fit()
  window.addEventListener('scroll', fit, { passive: true })
  window.addEventListener('resize', fit) // the text wraps to more lines on a narrower window
})
onBeforeUnmount(() => {
  window.removeEventListener('scroll', fit)
  window.removeEventListener('resize', fit)
  root.removeProperty('--lab-notice-h')
})
</script>

<template>
  <template v-if="shown">
    <div ref="bar" class="site-notice" role="region" aria-label="公告">
      {{ notice!.text }}<button v-if="notice!.detail" type="button" class="more" @click="detailOpen = true">查看详情</button>
      <button type="button" class="close" aria-label="关闭公告" @click="close"><el-icon><Close /></el-icon></button>
    </div>
    <el-dialog v-model="detailOpen" title="公告" width="min(520px, 95vw)">
      <p class="detail">{{ notice!.detail }}</p>
    </el-dialog>
  </template>
</template>

<style scoped>
/* DeepSeek-style: one blue band across the whole window, the words centred whatever the × takes on the right. */
.site-notice {
  position: relative;
  padding: 9px 52px;
  background: var(--el-color-primary);
  color: var(--el-color-white);
  text-align: center;
  overflow-wrap: anywhere;
}
.more {
  margin-left: 8px;
  padding: 0;
  border: 0;
  background: none;
  color: inherit;
  font: inherit;
  text-decoration: underline;
  text-underline-offset: 3px;
  white-space: nowrap;
  cursor: pointer;
}
.close {
  position: absolute;
  top: 50%;
  right: 12px;
  transform: translateY(-50%);
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  padding: 0;
  border: 0;
  border-radius: var(--lab-radius);
  background: none;
  color: inherit;
  font-size: var(--lab-heading);
  cursor: pointer;
}
.close:hover,
.close:focus-visible {
  background: color-mix(in srgb, var(--el-color-white) 18%, transparent);
}
.more:focus-visible,
.close:focus-visible {
  outline: 2px solid var(--el-color-white);
  outline-offset: 2px;
}
.detail {
  margin: 0;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  line-height: 1.7;
}
@media (max-width: 768px) {
  .site-notice {
    padding: 8px 40px;
    font-size: var(--lab-caption);
  }
  .close {
    right: 6px;
  }
}
</style>
