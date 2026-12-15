import type { LocationQuery } from 'vue-router'

function id(value: unknown): number | '' {
  const n = Number(value)
  return typeof value === 'string' && Number.isSafeInteger(n) && n > 0 ? n : ''
}

function date(value: unknown) {
  return typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : ''
}

// The workbench links to my pending reports. Explicitly unchecking "只看我的" must survive a refresh too.
export function bookingFilters(query: LocationQuery) {
  const pending = query.pending === '1'
  return {
    mine: (query.mine === '1' || (pending && query.mine == null) ? 1 : '') as 1 | '',
    pending: (pending ? 1 : '') as 1 | '',
    equipment: id(query.equipment),
    project: id(query.project),
    from: date(query.from),
    to: date(query.to),
  }
}

export function listQuery(filters: ReturnType<typeof bookingFilters>) {
  return {
    view: 'list',
    mine: filters.mine || (filters.pending ? '0' : undefined),
    pending: filters.pending || undefined,
    equipment: filters.equipment || undefined,
    project: filters.project || undefined,
    from: filters.from || undefined,
    to: filters.to || undefined,
  }
}
