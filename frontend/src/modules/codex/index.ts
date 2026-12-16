import type { RouteRecordRaw } from 'vue-router'

export const routes: RouteRecordRaw[] = [
  { path: 'codex', name: 'codex', component: () => import('./views/CodexView.vue'), meta: { title: '本地 Codex' } },
]
