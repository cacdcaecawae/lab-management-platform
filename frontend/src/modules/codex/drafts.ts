import { CODEX_DRAFTS } from '@/stores/auth'
import type { Access } from './handoff'

// access: chosen for a new chat, which exists only here until its first question is sent.
export type Draft = { text: string; quote: string; scope: string; label: string; access?: Access }

// Unsent text outlives a reload, or a phone that drops the tab to save memory. It stays in this tab, for this account,
// until logout. Only what was typed: no title, quotation or anything else the computer sent.
export function loadDrafts(owner: number, computers: string[]) {
  const drafts = new Map<string, Draft>()
  try {
    const saved = JSON.parse(sessionStorage.getItem(CODEX_DRAFTS) ?? '{}')
    if (saved.owner !== owner) sessionStorage.removeItem(CODEX_DRAFTS)
    else for (const [key, text, scope, access] of saved.drafts) {
      if (computers.includes(key.split('/')[0]) && typeof text === 'string') drafts.set(key, { text, scope, quote: '', label: '', access })
    }
  } catch { /* unreadable: start empty */ }
  return drafts
}

export function saveDrafts(owner: number, drafts: Map<string, Draft>) {
  // Full access is never brought back without asking again.
  const typed = [...drafts].filter(([, d]) => d.text.trim())
    .map(([key, d]) => [key, d.text, d.scope, d.access === 'full' ? undefined : d.access])
  try {
    if (typed.length) sessionStorage.setItem(CODEX_DRAFTS, JSON.stringify({ owner, drafts: typed }))
    else sessionStorage.removeItem(CODEX_DRAFTS)
  } catch { /* storage full or blocked: the text is still on screen */ }
}
