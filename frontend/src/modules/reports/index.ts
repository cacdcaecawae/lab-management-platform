import type { RouteRecordRaw } from 'vue-router'

export const routes: RouteRecordRaw[] = [
  { path: 'reports', name: 'reports', component: () => import('./views/ReportsView.vue'), meta: { title: '周报' } },
  { path: 'reports/:id(\\d+)', name: 'report-edit', component: () => import('./views/ReportView.vue'), meta: { title: '周报', menu: 'reports' } },
]
