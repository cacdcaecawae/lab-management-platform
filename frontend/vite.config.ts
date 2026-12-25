/// <reference types="vitest/config" />
import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const backend = process.env.VITE_BACKEND ?? 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [vue()],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  // The app CSP only permits same-origin fonts, including KaTeX's smallest files.
  build: { assetsInlineLimit: (file) => /\.(woff2?|ttf)$/i.test(file) ? false : undefined },
  // Same-origin in dev: the browser only talks to Vite, which forwards API/admin to Django,
  // so session + CSRF cookies work exactly as behind Nginx in production.
  server: {
    port: 5173,
    proxy: {
      '/ws/codex/': { target: 'ws://127.0.0.1:8091', ws: true },
      '/api': backend,
      '/.well-known/oauth-': backend,
      '/admin': backend,
      '/static': backend,
    },
  },
  test: { environment: 'jsdom' },
})
