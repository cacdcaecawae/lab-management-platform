import { onBeforeUnmount, onMounted, type Ref } from 'vue'

export type Spot = { x: number; y: number }

// Gives the content another size and scrolls the box, so that what is under the spot stays there. The browser scrolls
// by whole pixels only: what is left over is kept for the next step, or a slow pinch would drift away.
export function holder() {
  let rest = { x: 0, y: 0 }
  return async (box: HTMLElement, content: Element, at: Spot, resize: () => unknown) => {
    const edge = box.getBoundingClientRect(), before = content.getBoundingClientRect()
    const x = edge.left + at.x, y = edge.top + at.y
    const across = (x - before.left + rest.x) / before.width, down = (y - before.top + rest.y) / before.height
    await resize()
    const after = content.getBoundingClientRect()
    const left = box.scrollLeft + after.left + across * after.width - x, top = box.scrollTop + after.top + down * after.height - y
    box.scrollLeft = left
    box.scrollTop = top
    const small = (over: number) => Math.abs(over) < 1 ? over : 0
    rest = { x: small(left - box.scrollLeft), y: small(top - box.scrollTop) }
  }
}

// Ctrl + wheel (also what a touchpad sends for two fingers), two fingers on a screen, and a double click.
// Spots count from the top left corner of the box.
export function useGestures(box: Ref<HTMLElement | undefined>, on: { zoom: (factor: number, at: Spot) => void
  move: (x: number, y: number) => void; double: (at: Spot) => void }) {
  let last: { apart: number; at: Spot } | undefined
  const spot = (x: number, y: number) => {
    const edge = box.value!.getBoundingClientRect()
    return { x: x - edge.left, y: y - edge.top }
  }
  function wheel(event: WheelEvent) {
    if (!event.ctrlKey && !event.metaKey) return
    event.preventDefault() // the browser would enlarge the whole site
    const delta = event.deltaMode ? event.deltaY * 20 : event.deltaY
    on.zoom(Math.exp(-Math.max(-24, Math.min(24, delta)) / 100), spot(event.clientX, event.clientY))
  }
  function fingers(event: TouchEvent) {
    const [a, b] = event.touches
    if (!a || !b) { last = undefined; return }
    if (event.cancelable) event.preventDefault() // not once the browser is scrolling with the first finger
    const now = { apart: Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY) || 1,
      at: spot((a.clientX + b.clientX) / 2, (a.clientY + b.clientY) / 2) }
    if (last) {
      on.move(last.at.x - now.at.x, last.at.y - now.at.y)
      on.zoom(now.apart / last.apart, now.at)
    }
    last = now
  }
  const double = (event: MouseEvent) => on.double(spot(event.clientX, event.clientY))
  const touches = ['touchstart', 'touchmove', 'touchend', 'touchcancel'] as const
  let el: HTMLElement | undefined
  onMounted(() => {
    el = box.value!
    el.addEventListener('wheel', wheel, { passive: false })
    for (const name of touches) el.addEventListener(name, fingers, { passive: false })
    el.addEventListener('dblclick', double)
  })
  onBeforeUnmount(() => {
    el?.removeEventListener('wheel', wheel)
    for (const name of touches) el?.removeEventListener(name, fingers)
    el?.removeEventListener('dblclick', double)
  })
}
