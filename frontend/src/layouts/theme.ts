import { computed, ref, watchEffect } from 'vue'

// 外观 (DESIGN.md): 系统 / 日间 / 黑色, kept per browser. theme.css has the colours of both looks under data-theme.
export type Theme = 'system' | 'light' | 'dark'
const KEY = 'lab.theme'
const saved = localStorage.getItem(KEY)
const choice = ref<Theme>(saved === 'light' || saved === 'dark' ? saved : 'system')
const night = window.matchMedia?.('(prefers-color-scheme: dark)')
const systemDark = ref(night?.matches ?? false)
night?.addEventListener('change', (e) => (systemDark.value = e.matches))

export const dark = computed(() => (choice.value === 'system' ? systemDark.value : choice.value === 'dark'))
export const theme = computed({
  get: () => choice.value,
  set(value: Theme) {
    choice.value = value
    localStorage.setItem(KEY, value)
  },
})
watchEffect(() => { document.documentElement.dataset.theme = dark.value ? 'dark' : 'light' }, { flush: 'sync' })
