import { readFileSync } from 'node:fs'
import { expect, it } from 'vitest'
import { routes } from '@/modules/workbench'

// Without a scope an iPhone treats every page but the one that was saved as another site and shows its address bar.
it('opens a home-screen icon on the start page and keeps every page inside the app', () => {
  expect(readFileSync('index.html', 'utf8')).toContain('<link rel="manifest" href="/manifest.json" />')
  const app = JSON.parse(readFileSync('public/manifest.json', 'utf8'))
  expect(app).toMatchObject({ start_url: '/', scope: '/', display: 'standalone' })
  expect(routes[0]!.path).toBe('')
  for (const icon of app.icons) {
    const png = readFileSync('public' + icon.src)
    expect(png.readUInt32BE(16) + 'x' + png.readUInt32BE(20)).toBe(icon.sizes)
  }
})
