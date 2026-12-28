// A Lissajous figure like the logo's (3 : 2) as a CSS mask. Each module has its own ratio (layouts/nav.ts); loading and
// empty states show it (theme.css).
export function figure([a, b]: readonly [number, number]) {
  const shift = a % 2 ? (b % 2 ? Math.PI / 4 : Math.PI / 2) : 0 // any other shift folds the curve onto itself
  const points = Array.from({ length: 120 }, (_, i) => {
    const s = (i / 120) * 2 * Math.PI
    return `${(24 + 20 * Math.sin(a * s + shift)).toFixed(1)} ${(24 + 20 * Math.sin(b * s)).toFixed(1)}`
  })
  const svg = `<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 48 48'><path d='M${points.join('L')}Z' fill='none' stroke='#000' stroke-width='2.6' stroke-linejoin='round'/></svg>`
  return `url("data:image/svg+xml,${encodeURIComponent(svg)}")`
}
