<script setup lang="ts">
import { useAuthStore } from '@/stores/auth'
import MyReports from '../components/MyReports.vue'
import WeekBoard from '../components/WeekBoard.vue'

const auth = useAuthStore()
</script>

<template>
  <WeekBoard v-if="auth.isAdvisor" />
  <MyReports v-else />
</template>
