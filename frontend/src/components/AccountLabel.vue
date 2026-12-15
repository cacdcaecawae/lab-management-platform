<script setup lang="ts">
// Callers pass the login name only when the viewer may see it.
defineProps<{ name: string; login?: string }>()
</script>

<template>
  <span class="account-label">
    <strong>{{ name }}</strong>
    <span v-if="login" class="table-detail" title="学号 / 工号">{{ login }}</span>
  </span>
</template>

<style scoped>
.account-label {
  overflow-wrap: anywhere;
}
.account-label strong {
  font-weight: 600;
}
</style>
