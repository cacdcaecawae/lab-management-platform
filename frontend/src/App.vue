<script setup lang="ts">
import { onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import icon from '@/assets/phase-icon.png'

const auth = useAuthStore()
const router = useRouter()
const retrying = ref(false)
const slow = ref(false)
const timer = setTimeout(() => { slow.value = !auth.loaded }, 600)
onUnmounted(() => clearTimeout(timer))

async function retry() {
  if (retrying.value) return
  retrying.value = true
  try {
    // The guard stopped the first navigation. The address still holds the original link.
    await router.replace(router.options.history.location)
  } finally {
    retrying.value = false
  }
}
</script>

<template>
  <main v-if="!auth.loaded && (auth.unavailable || slow)" class="auth-page">
    <div class="auth-panel">
      <img class="auth-logo" :src="icon" alt="Phase" />
      <template v-if="auth.unavailable">
        <h2 role="alert">暂时无法确认登录状态</h2>
        <p class="auth-sub">请检查网络后重试，原来的页面地址已保留。</p>
        <el-button type="primary" size="large" class="auth-submit" :loading="retrying" @click="retry">重试</el-button>
      </template>
      <h2 v-else role="status">正在确认登录状态…</h2>
    </div>
  </main>
  <RouterView v-else />
</template>
