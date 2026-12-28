<script setup lang="ts">
// The outline of a slide where there is no picture: a week without a report, or a preview still being made (busy).
defineProps<{ busy?: boolean }>()
</script>

<template>
  <span class="page" :class="{ busy }">
    <svg viewBox="0 0 400 208" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <rect x="18" y="16" width="132" height="10" rx="5" opacity=".34" />
      <rect x="18" y="40" width="364" height="152" rx="10" opacity=".1" />
      <g opacity=".2"><rect x="42" y="124" width="22" height="50" rx="4" /><rect x="76" y="98" width="22" height="76" rx="4" /><rect x="110" y="136" width="22" height="38" rx="4" /><rect x="268" y="112" width="22" height="62" rx="4" /><rect x="302" y="78" width="22" height="96" rx="4" /><rect x="336" y="100" width="22" height="74" rx="4" /></g>
      <path d="M36 108C62 100 74 72 102 80s52 46 98 46 62-62 98-66 40 14 66 8" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" opacity=".34" />
    </svg>
    <span v-if="busy" class="busy-words">正在生成预览</span>
    <slot />
  </span>
</template>

<style scoped>
.page {
  position: relative;
  display: flex;
  overflow: hidden;
  align-items: center;
  justify-content: center;
  background: linear-gradient(135deg, color-mix(in srgb, var(--lab-mod-reporting) 5%, var(--lab-bg-card)), color-mix(in srgb, var(--lab-mod-reporting) 15%, var(--lab-bg-card)));
  color: var(--lab-mod-reporting);
}
svg {
  position: absolute;
  width: 100%;
  height: 100%;
  fill: currentColor;
}
.busy::before {
  position: absolute;
  z-index: 1;
  background: linear-gradient(100deg, transparent 32%, color-mix(in srgb, var(--lab-bg-card) 75%, transparent) 50%, transparent 68%);
  animation: sweep 2s ease-in-out infinite;
  content: '';
  inset: 0;
}
@keyframes sweep {
  from { transform: translateX(-100%); }
  to { transform: translateX(100%); }
}
.busy-words {
  z-index: 2;
  padding: 6px 14px;
  border-radius: var(--lab-radius);
  background: var(--lab-bg-card);
  box-shadow: 0 6px 20px color-mix(in srgb, var(--lab-mod-reporting) 22%, transparent);
  color: var(--lab-text-2);
  font-size: var(--lab-caption);
}
@media (max-width: 768px) {
  .busy-words {
    padding: 4px 10px;
  }
}
@media (prefers-reduced-motion: reduce) {
  .busy::before {
    display: none;
  }
}
</style>
