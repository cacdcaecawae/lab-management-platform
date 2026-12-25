import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import './nav' // Loaded once before the first test starts its timer: a cold import takes seconds on a busy computer.

const wide = 'lab.sidebar.folded'
const narrow = 'lab.sidebar.narrow.folded'
beforeEach(() => vi.resetModules())
afterEach(() => {
  localStorage.clear()
  vi.unstubAllGlobals()
})

it('starts compact only on a narrow desktop and remembers explicit choices by width', async () => {
  let resize!: (event: { matches: boolean }) => void
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.includes('1100px'),
    addEventListener: (_: string, handler: typeof resize) => {
      if (query.includes('1100px')) resize = handler
    },
  }))
  const { sidebarFolded } = await import('./nav')
  expect(sidebarFolded.value).toBe(true)
  resize({ matches: false })
  expect(sidebarFolded.value).toBe(false)
  expect(localStorage.getItem(wide)).toBeNull()
  expect(localStorage.getItem(narrow)).toBeNull()

  sidebarFolded.value = true
  resize({ matches: true })
  sidebarFolded.value = false
  resize({ matches: false })
  expect(sidebarFolded.value).toBe(true)
  resize({ matches: true })
  expect(sidebarFolded.value).toBe(false)
  expect(localStorage.getItem(wide)).toBe('1')
  expect(localStorage.getItem(narrow)).toBe('0')
})

it('keeps a previous desktop choice when media queries are unavailable', async () => {
  localStorage.setItem(wide, '1')
  vi.stubGlobal('matchMedia', undefined)
  const { sidebarFolded } = await import('./nav')
  expect(sidebarFolded.value).toBe(true)
  sidebarFolded.value = false
  expect(localStorage.getItem(wide)).toBe('0')
  expect(localStorage.getItem(narrow)).toBeNull()
})
