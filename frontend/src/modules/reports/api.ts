import { api, type Page } from '@/api/client'
import { uploadForm } from '@/modules/datasets/api'
import type { ListQuery, Owed, Reporter, WeeklyReport, WeeklyReportDigest } from '@/api/types'

function formOf(fields: Record<string, string | File>) {
  const form = new FormData()
  for (const [name, value] of Object.entries(fields)) form.append(name, value)
  return form
}

const list = (q?: ListQuery) => api.get<Page<WeeklyReport>>('/api/reports/', q)

export const reportsApi = {
  // Every report of one member, the latest first: a page holds two years.
  async all(owner?: number) {
    const found: WeeklyReport[] = []
    for (let page = 1; ; page++) {
      const { results, next } = await list({ owner, page, page_size: 100 })
      found.push(...results)
      if (!next) return found
    }
  },
  get: (id: number) => api.get<WeeklyReport>(`/api/reports/${id}/`),
  // Handed in as soon as it has arrived; the same week again replaces the package.
  handIn: (week_start: string, file: File, onProgress?: (percent: number) => void, signal?: AbortSignal) =>
    uploadForm<WeeklyReport>('/api/reports/package/', formOf({ week_start, file }), onProgress, signal),
  pageUrl: (packageId: number, page: number) => `/api/report-packages/${packageId}/pages/${page}/`,
  packageUrl: (packageId: number, part: 'package' | 'ppt') => `/api/report-packages/${packageId}/${part}/`,
  // The advisor has been through this package: the last slide, a download, or on to the next one. 409 once it was replaced.
  markRead: (id: number, packageId: number | null) => api.post<WeeklyReport>(`/api/reports/${id}/read/`, { package: packageId }),
  // Read too, when it is about the package that is there now.
  feedback: (id: number, content: string, packageId: number | null) => api.post<WeeklyReport>(`/api/reports/${id}/feedback/`, { content, package: packageId }),
  remindMissing: (week_start: string) => api.post<{ reminded: number; already: number }>('/api/reports/remind-missing/', { week_start }),
  owed: (owner?: number) => api.get<Owed>('/api/reports/owed/', { owner }), // someone else's: only the group's advisor
  reporters: () => api.get<Reporter[]>('/api/reports/reporters/'),
  setReporters: (changes: Pick<Reporter, 'id' | 'required'>[]) => api.patch<Reporter[]>('/api/reports/reporters/', changes),
  digest: (week_start?: string, signal?: AbortSignal) => api.get<WeeklyReportDigest>('/api/reports/digest/', { week_start }, signal),
  templateUrl: '/api/reports/template/',
  setTemplate: (file: File) => uploadForm<Pick<Owed, 'template'>>('/api/reports/template/', formOf({ file })),
}
