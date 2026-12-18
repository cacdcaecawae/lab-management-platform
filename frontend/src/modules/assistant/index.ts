import type { RouteRecordRaw } from 'vue-router'

export const routes: RouteRecordRaw[] = [
  // /ai is a new chat, /ai/<id> one conversation; all of them are the one Phase AI tab (nav.ts tabPath).
  { path: 'ai/:id(\\d+)?', name: 'ai', component: () => import('./views/ChatView.vue'), meta: { title: 'Phase AI' } },
  { path: 'ai/usage', name: 'ai-usage', component: () => import('./views/UsageView.vue'), meta: { title: 'AI 管理' } },
]
