// A tip hangs from an edge of its button, which may stand at an edge of the window: the tip is moved back in as
// it shows. Else it is cut off, or the page gets as wide as it needs, with a bar to scroll sideways.
import { onBeforeUnmount, onMounted } from 'vue'

const EDGE = 4 // px, to the edge of the window

function shown({ target }: Event): void {
  const tip = target instanceof Element ? target.closest('.button')?.querySelector<HTMLElement>(':scope > .tip') : null
  if (!tip) return
  tip.style.translate = ''
  const { left, right, width } = tip.getBoundingClientRect()
  if (!width) return // it does not show
  const side = tip.closest('.beside-page')?.getBoundingClientRect() // it cuts off what is over its edge
  const [from, to] = [(side?.left ?? 0) + EDGE, (side?.right ?? document.documentElement.clientWidth) - EDGE]
  const by = Math.max(from - left, Math.min(0, to - right))
  if (by) tip.style.translate = `${Math.round(by)}px`
}

/** Keep each tip in the window, for as long as the page is open. */
export function useTips(): void {
  const when = ['pointerover', 'focusin'] as const
  onMounted(() => { for (const one of when) document.addEventListener(one, shown) })
  onBeforeUnmount(() => { for (const one of when) document.removeEventListener(one, shown) })
}
