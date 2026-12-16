import { onMounted, onUnmounted, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useNotificationsStore } from '@/stores/notifications'
import { useAuthStore } from '@/stores/auth'

// Keeps the unread count behind the menu's 通知 badge fresh: every minute while the tab is visible, and on navigation.
export function useNotificationPolling() {
  const route = useRoute()
  const store = useNotificationsStore()
  const auth = useAuthStore()
  let poll: ReturnType<typeof setInterval> | undefined

  function refreshIfVisible() {
    if (document.visibilityState === 'visible') void store.refresh()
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
    restart()
  })
  onUnmounted(() => {
    if (poll !== undefined) clearInterval(poll)
    document.removeEventListener('visibilitychange', restart)
    store.reset()
  })
  watch(() => route.fullPath, refreshIfVisible)
}
