import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, expect, it, vi } from 'vitest'

afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.removeItem('lab.theme')
  delete document.documentElement.dataset.theme
})

it('keeps the palette, typography and radii in DESIGN.md in sync with both themes', () => {
  const css = readFileSync(resolve(import.meta.dirname, '../styles/theme.css'), 'utf8')
  const design = readFileSync(resolve(import.meta.dirname, '../../../DESIGN.md'), 'utf8')
  const rows = [...design.matchAll(/`(--[\w-]+)` *\| *`(#[\da-f]{6})` *\| *`(#[\da-f]{6})`/gi)]
  const day = css.match(/:root\s*\{([^}]+)\}/)?.[1]
  const night = css.match(/:root\[data-theme=['"]dark['"]\]\s*\{([^}]+)\}/)?.[1]
  const fonts = day?.match(/--lab-font:([^;]+);/)?.[1]
  expect(fonts).toContain('Microsoft YaHei UI')
  expect(fonts?.split('Microsoft YaHei UI')[0]).not.toContain('Noto Sans SC')
  expect(rows.map(([, token]) => token)).toContain('--el-color-primary')
  for (const [, token, light, dark] of rows) {
    expect(day).toMatch(new RegExp(`${token}:\\s*${light}\\s*;`, 'i'))
    expect(night).toMatch(new RegExp(`${token}:\\s*${dark}\\s*;`, 'i'))
  }
  const sizes = [...design.matchAll(/`(--[\w-]+)` *\| *(\d+px) *\|/g)]
  expect(sizes.map(([, token]) => token)).toEqual(expect.arrayContaining(['--lab-radius', '--lab-heading']))
  for (const [, token, size] of sizes) {
    expect(day).toMatch(new RegExp(`${token}:\\s*${size}\\s*;`))
    expect(night).not.toContain(`${token}:`)
  }
})

it.each([
  ['dark', false, 'dark'], ['light', true, 'light'], [null, true, 'dark'], [null, false, 'light'],
])('paints the first frame in the saved look (%s, dark computer %s)', (saved, matches, look) => {
  if (saved) localStorage.setItem('lab.theme', saved)
  vi.stubGlobal('matchMedia', () => ({ matches }))
  new Function(readFileSync(resolve(import.meta.dirname, '../../public/theme.js'), 'utf8'))()
  expect(document.documentElement.dataset.theme).toBe(look)
})

it('follows the OS only in system mode and remembers the explicit choice', async () => {
  const os = new EventTarget()
  vi.stubGlobal('matchMedia', () => os)
  const system = (matches: boolean) => os.dispatchEvent(Object.assign(new Event('change'), { matches }))
  const { theme } = await import('./theme')
  const html = document.documentElement
  expect(theme.value).toBe('system')
  system(true)
  expect(html.dataset.theme).toBe('dark')
  theme.value = 'light'
  expect(localStorage.getItem('lab.theme')).toBe('light')
  system(false)
  system(true)
  expect(html.dataset.theme).toBe('light')
  theme.value = 'system'
  expect(html.dataset.theme).toBe('dark')
  system(false)
  expect(html.dataset.theme).toBe('light')
})
