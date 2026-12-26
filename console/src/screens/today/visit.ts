// When the failures of the day were looked at: as the page opens, is come back to, or is used, and at no
// other time. A page that is left open asks them again and again, and nobody has seen what came by night.
import { onBeforeUnmount, onMounted, watch } from 'vue'
import { inLevel, post } from '../../api'
import type { Part } from './parts'

/** Tell `level` when that was: the moment that what shows was so. What `looks` is for the page's own
 * box: a press or the focus in it. */
export function useLooked(level: string, part: Part<'failures'>): { looks: () => void } {
  let looked = true
  let told: string | null = null
  function tell(): void {
    const { at, is, failure, old } = part
    if (!looked || !at || !is || failure || old || document.hidden || at === told) return
    looked = false
    told = at
    // a level that takes no change keeps none, which is no failure of the page
    void post(inLevel(level, 'today', 'visit'), { at }).catch(() => undefined)
  }
  function looks(): void {
    looked = true
    tell()
  }
  const shown = () => { if (!document.hidden) looked = true } // what shows now is from before: the next answer counts
  onMounted(() => document.addEventListener('visibilitychange', shown))
  onBeforeUnmount(() => document.removeEventListener('visibilitychange', shown))
  watch(() => part.at, tell)
  return { looks }
}
