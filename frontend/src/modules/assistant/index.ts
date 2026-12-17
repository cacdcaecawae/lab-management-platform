import type { RouteRecordRaw } from 'vue-router'

export const routes: RouteRecordRaw[] = [
  { path: 'ai', name: 'ai', component: () => import('./views/ChatView.vue'), meta: { title: 'Phase AI' } },
  { path: 'ai/usage', name: 'ai-usage', component: () => import('./views/UsageView.vue'), meta: { title: 'AI 管理' } },
]
