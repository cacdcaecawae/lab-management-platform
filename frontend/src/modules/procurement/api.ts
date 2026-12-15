import { api, withQuery, type Page } from '@/api/client'
import type {
  Attachment,
  AttachmentKind,
  Fund,
  FundWrite,
  HistoryEntry,
  ListQuery,
  Purchase,
  PurchaseDetail,
  PurchaseWrite,
  Reimbursement,
  ReimbursementStats,
  ReimbursementStatus,
  ReimbursementWrite,
  ReviewWrite,
} from '@/api/types'

function upload(path: string, file: File, kind: AttachmentKind) {
  const form = new FormData()
  form.append('file', file)
  form.append('kind', kind)
  return api.post<Attachment>(path, form)
}

export const fundsApi = {
  list: (q?: ListQuery) => api.get<Page<Fund>>('/api/funds/', q),
  create: (body: FundWrite) => api.post<Fund>('/api/funds/', body),
  update: (id: number, body: Partial<FundWrite>) => api.patch<Fund>(`/api/funds/${id}/`, body),
}

export const purchasesApi = {
  // q: status, mine=1, todo=1 (waiting for my review), search
  list: (q?: ListQuery) => api.get<Page<Purchase>>('/api/purchases/', q),
  get: (id: number) => api.get<PurchaseDetail>(`/api/purchases/${id}/`),
  // a plain link: the list as .xlsx with the same filters and order
  exportUrl: (q: ListQuery) => withQuery('/api/purchases/export/', q),
  create: (body: PurchaseWrite) => api.post<PurchaseDetail>('/api/purchases/', body),
  update: (id: number, body: Partial<PurchaseWrite>) => api.patch<PurchaseDetail>(`/api/purchases/${id}/`, body),
  remove: (id: number) => api.delete(`/api/purchases/${id}/`),
  submit: (id: number) => api.post<PurchaseDetail>(`/api/purchases/${id}/submit/`),
  withdraw: (id: number) => api.post<PurchaseDetail>(`/api/purchases/${id}/withdraw/`),
  review: (id: number, body: ReviewWrite) => api.post<PurchaseDetail>(`/api/purchases/${id}/review/`, body),
  markPurchased: (id: number) => api.post<PurchaseDetail>(`/api/purchases/${id}/purchased/`),
  markArrived: (id: number) => api.post<PurchaseDetail>(`/api/purchases/${id}/arrived/`),
  upload: (id: number, file: File, kind: AttachmentKind) => upload(`/api/purchases/${id}/attachments/`, file, kind),
  history: (id: number) => api.get<HistoryEntry[]>(`/api/purchases/${id}/history/`),
}

export const attachmentsApi = {
  remove: (id: number) => api.delete(`/api/attachments/${id}/`),
}

export const reimbursementsApi = {
  // q: status, category, fund, owner, month (YYYY-MM), from / to (YYYY-MM-DD); stats and export take the same filters
  list: (q?: ListQuery) => api.get<Page<Reimbursement>>('/api/reimbursements/', q),
  get: (id: number) => api.get<Reimbursement>(`/api/reimbursements/${id}/`),
  create: (body: ReimbursementWrite) => api.post<Reimbursement>('/api/reimbursements/', body),
  update: (r: Reimbursement, body: Partial<ReimbursementWrite>) =>
    api.patch<Reimbursement>(`/api/reimbursements/${r.id}/`, { ...body, updated_at_seen: r.updated_at }),
  remove: (id: number) => api.delete(`/api/reimbursements/${id}/`),
  advance: (r: Reimbursement, status: ReimbursementStatus) =>
    api.post<Reimbursement>(`/api/reimbursements/${r.id}/advance/`, { status, updated_at_seen: r.updated_at }),
  upload: (id: number, file: File, kind: AttachmentKind) => upload(`/api/reimbursements/${id}/attachments/`, file, kind),
  history: (id: number) => api.get<HistoryEntry[]>(`/api/reimbursements/${id}/history/`),
  stats: (q: ListQuery) => api.get<ReimbursementStats>('/api/reimbursements/stats/', q),
  // a plain link: the browser downloads the .xlsx with the session cookie
  exportUrl: (q: ListQuery) => withQuery('/api/reimbursements/export/', q),
  // several at once; each moves on its own and the ones that cannot are listed with the reason
  batchAdvance: (rows: Reimbursement[], status: 'submitted' | 'paid') =>
    api.post<{ done: number[]; failed: { id: number; code: string; reason: string }[] }>('/api/reimbursements/batch-advance/', {
      ids: rows.map((r) => r.id),
      status,
      updated_at_seen: Object.fromEntries(rows.map((r) => [r.id, r.updated_at])),
    }),
  remindFinance: () => api.post<{ sent: number; to: string }>('/api/reimbursements/remind-finance/'),
  financeEmail: () => api.get<{ finance_email: string }>('/api/reimbursements/finance-email/'),
  setFinanceEmail: (finance_email: string) =>
    api.patch<{ finance_email: string }>('/api/reimbursements/finance-email/', { finance_email }),
}
