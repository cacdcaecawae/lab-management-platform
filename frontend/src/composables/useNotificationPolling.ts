import { onMounted, onUnmounted, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useNotificationsStore } from '@/stores/notifications'
import { useAuthStore } from '@/stores/auth'

// The standalone print preview has no sidebar but must also follow module changes.
export function useModulePolling(afterRefresh?: () => void) {
  const auth = useAuthStore()
  let poll: ReturnType<typeof setInterval> | undefined

  function refreshIfVisible() {
    if (document.visibilityState === 'visible') afterRefresh?.()
  }

  async function tick() {
    if (document.visibilityState !== 'visible') return
    if (auth.user?.modules) await auth.refreshModules()
    if (poll !== undefined) refreshIfVisible()
  }

  function restart(event?: Event) {
    if (poll !== undefined) clearInterval(poll)
    poll = undefined
    if (document.visibilityState === 'visible') {
      poll = setInterval(tick, 60_000)
      if (event) void tick()
      else refreshIfVisible()
    }
  }

  onMounted(() => {
    document.addEventListener('visibilitychange', restart)
    window.addEventListener('focus', tick)
    restart()
  })
  onUnmounted(() => {
    if (poll !== undefined) clearInterval(poll)
    document.removeEventListener('visibilitychange', restart)
    window.removeEventListener('focus', tick)
  })
  return refreshIfVisible
}

export function useNotificationPolling() {
  const route = useRoute()
  const store = useNotificationsStore()
  const refreshIfVisible = useModulePolling(() => void store.refresh())
  onUnmounted(() => store.reset())
  watch(() => route.fullPath, refreshIfVisible)
}
