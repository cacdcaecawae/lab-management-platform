<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { Calendar, Menu } from '@element-plus/icons-vue'
import { useNav } from './nav'
import { useAuthStore } from '@/stores/auth'
import { useNotificationsStore } from '@/stores/notifications'

// Phone only (DESIGN.md "手机"): the three pages people open most, plus Phase AI for those who have it, then 菜单 for
// the sidebar (Phase and search, every module, the account). 菜单 is the current one on any other page.
const emit = defineEmits<{ menu: [] }>()
const route = useRoute()
const notes = useNotificationsStore()
const auth = useAuthStore()
const { modules } = useNav()
const tabs = computed(() => {
  const pages = modules.value.flatMap(m => m.pages.map(p => ({ ...p, icon: p.icon ?? m.icon })))
  const order = [auth.home, 'ai', 'bookings', 'notifications', 'ai-usage', 'reports', 'codex', ...pages.map(p => p.name)]
  return [...new Set(order)].flatMap(name => {
    const page = pages.find(p => p.name === name)
    if (!page || name.startsWith('system-')) return []
    return name === 'bookings' ? [{ name, label: '预约', icon: Calendar }] : [page]
  }).slice(0, pages.some(p => p.name === 'ai') ? 4 : 3) // five with 菜单, the most a phone bar holds
})
const current = computed(() => tabs.value.find((t) => t.name === route.name)?.name ?? 'menu')
</script>

<template>
  <nav class="tab-bar" aria-label="常用页面">
    <RouterLink
      v-for="t in tabs"
      :key="t.name"
      :to="{ name: t.name }"
      class="item"
      :class="{ on: current === t.name }"
      :aria-current="current === t.name ? 'page' : undefined"
    >
      <el-badge :value="notes.unread" :max="99" :hidden="t.name !== 'notifications' || !notes.unread">
        <el-icon class="icon"><component :is="t.icon" /></el-icon>
      </el-badge>
      <span>{{ t.label }}</span>
    </RouterLink>
    <!-- named like the top bar's menu button it replaces (verify-lab responsive.py finds the drawer by it) -->
    <button type="button" class="item" :class="{ on: current === 'menu' }" aria-label="打开菜单"
      :aria-description="auth.user?.needs_email ? '安全邮箱待设置' : undefined" @click="emit('menu')">
      <el-badge is-dot :hidden="!auth.user?.needs_email"><el-icon class="icon"><Menu /></el-icon></el-badge>
      <span>菜单</span>
    </button>
  </nav>
</template>

<style scoped>
.tab-bar {
  position: fixed;
  inset: auto 0 0;
  z-index: 15;
  display: flex;
  padding-bottom: env(safe-area-inset-bottom);
  border-top: 1px solid var(--lab-border);
  /* frosted like the top bar; solid where blur is off or unwanted */
  background: color-mix(in srgb, var(--lab-bg-card) 90%, transparent);
  backdrop-filter: saturate(180%) blur(12px);
}
@media (prefers-reduced-transparency: reduce), (forced-colors: active) {
  .tab-bar { background: var(--lab-bg); backdrop-filter: none; }
}
.item {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  height: 56px;
  justify-content: center;
  padding: 0;
  border: 0;
  background: none;
  color: var(--lab-text-3);
  font: inherit;
  font-size: var(--lab-caption);
  text-decoration: none;
  cursor: pointer;
}
.item.on {
  color: var(--lab-selected-fg);
  font-weight: 600;
}
.item:focus-visible {
  outline: 2px solid var(--el-color-primary);
  outline-offset: -4px;
  border-radius: var(--lab-radius);
}
.icon {
  font-size: var(--lab-title);
  height: 26px;
  width: 42px;
  border-radius: 13px;
}
.item.on .icon {
  background: var(--lab-selected-bg);
}
.icon :deep(svg) { stroke: currentColor; stroke-width: 20; }
</style>
