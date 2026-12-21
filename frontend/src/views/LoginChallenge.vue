<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'

interface Turnstile {
  render(element: HTMLElement, options: Record<string, unknown>): string
  remove(id: string): void
}

const props = defineProps<{ siteKey: string }>()
const token = defineModel<string>({ required: true })
const container = ref<HTMLElement>()
const failed = ref(false)
const provider = window as Window & { turnstile?: Turnstile }
let script: HTMLScriptElement | undefined
let widget: string | undefined

function fail() {
  token.value = ''
  failed.value = true
}

function clear() {
  script?.remove()
  if (widget) provider.turnstile?.remove(widget)
  widget = undefined
}

function render() {
  if (!container.value) return
  try {
    widget = provider.turnstile!.render(container.value, {
      sitekey: props.siteKey, action: 'login', size: 'compact',
      callback: (value: string) => { token.value = value },
      'expired-callback': () => { token.value = '' },
      'error-callback': fail, 'timeout-callback': fail, retry: 'never',
    })
  } catch {
    fail()
  }
}

function load() {
  clear()
  failed.value = false
  if (provider.turnstile) return render()
  script = document.createElement('script')
  script.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'
  script.onload = render
  script.onerror = fail
  document.head.appendChild(script)
}

onMounted(load)
onBeforeUnmount(clear)
</script>

<template>
  <div v-show="!failed" ref="container" class="challenge" />
  <button v-if="failed" type="button" @click="load">人机验证未完成，点击重试</button>
</template>

<style scoped>
.challenge { display: flex; justify-content: center; }
</style>
