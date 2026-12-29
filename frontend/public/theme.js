// Before the first paint, so a dark page does not flash white on every load. layouts/theme.ts takes over from here.
try {
  const look = localStorage.getItem('lab.theme')
  const dark = look === 'dark' || (look !== 'light' && matchMedia('(prefers-color-scheme: dark)').matches)
  document.documentElement.dataset.theme = dark ? 'dark' : 'light'
} catch {}
