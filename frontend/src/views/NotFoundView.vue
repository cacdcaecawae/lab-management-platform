<script setup lang="ts">
import icon from '@/assets/phase-icon.png'
</script>

<template>
  <main class="auth-page">
    <section class="auth-panel">
      <img class="auth-logo" :src="icon" alt="Phase" />
      <h2>页面不存在</h2>
      <p class="auth-sub">请检查链接是否正确</p>
      <el-button type="primary" size="large" class="auth-submit" @click="$router.push('/')">回到首页</el-button>
    </section>
  </main>
</template>
