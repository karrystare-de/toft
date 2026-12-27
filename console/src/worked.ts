// Which level its owner works in, said to the console as they do something there: they open a page
// of it, come back to its tab or window, or change something in it from Global. What starts with no
// level at all begins in the last one (`toft capture --window`), so what a page does by itself says
// nothing: one that is only left open, or a tab that wakes where nobody looks, takes no level from
// another.
import { onUnmounted, watch } from 'vue'
import { onAnswer, post } from './api'
import type { Told } from './undos'

const HOLDS = 5_000 // ms that what was said last is not said again, while the window keeps the focus
const LOOK = 500 // ms
const LONGEST = 10_000 // ms, for the answer

let own: string | null = null // the level of the page: none in Global
let last: { level: string; at: number } | null = null // that the console noted, since the window has the focus

/** Its owner does something in `level` now. */
function works(level: string | null): void {
  if (level === null || !document.hasFocus()) return
  const at = Date.now()
  if (last?.level === level && at - last.at < HOLDS) return
  const mine = (last = { level, at })
  const forget = () => { if (last === mine) last = null } // what they do next says it again
  post<{ noted: boolean }>('/api/worked', { level, at }, { signal: AbortSignal.timeout(LONGEST) })
    .then(({ noted }) => { if (!noted) forget() }, forget)
}

/** Say which level the page's owner works in: `level` is the page's, and null in Global or while it is
 * not known; `page` is another one with each page that is opened. */
export function useWorked(level: () => string | null, page: () => unknown): void {
  let timer: number | undefined
  let had = true // the focus, at the last look
  const look = () => {
    const has = document.hasFocus()
    if (has && !had) comes()
    had = has
  }
  const comes = () => { last = null; works(own) }
  // JupyterLab's page and a PDF are frames in this one: the window has the focus with them, but it
  // hears of none that they get back
  const goes = () => {
    had = false
    window.clearInterval(timer)
    timer = window.setInterval(look, LOOK)
  }
  const isBack = () => {
    window.clearInterval(timer)
    had = true
    comes()
  }
  const seen = () => { if (!document.hidden) look() }
  window.addEventListener('blur', goes)
  window.addEventListener('focus', isBack)
  document.addEventListener('visibilitychange', seen)
  watch([level, page], () => { works((own = level())) }, { immediate: true })
  onUnmounted(() => {
    window.clearInterval(timer)
    window.removeEventListener('blur', goes)
    window.removeEventListener('focus', isBack)
    document.removeEventListener('visibilitychange', seen)
    own = last = null
  })
}

/** Something was changed: in the page's level, or from Global, which is none itself, in any. What came
 * of a call for a level that was left meanwhile is no work in that one. */
onAnswer((said) => {
  for (const { level } of (said as Told | null)?.runs_made ?? []) if (own === null || level === own) works(level)
})
