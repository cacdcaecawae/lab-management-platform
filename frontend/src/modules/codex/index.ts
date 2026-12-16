import type { RouteRecordRaw } from 'vue-router'
import { acceptHandoff } from './handoff'

// Strip the key before the router can copy it into a login redirect or a page tab.
acceptHandoff()
window.addEventListener('popstate', acceptHandoff)
window.addEventListener('hashchange', acceptHandoff)

export const routes: RouteRecordRaw[] = [
  { path: 'codex', name: 'codex', component: () => import('./views/CodexView.vue'), meta: { title: '本地 Codex' } },
]
