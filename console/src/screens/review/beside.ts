// The thing of the row with the focus, shown beside its list: Alt+Enter opens it there, and the focus stays
// in the list. The arrows then show the next one, as long as that side has what this list put there.
import { onBeforeUnmount } from 'vue'
import { ACTS } from '../../acts'
import { matches } from '../../keys'
import type { Place } from '../../looking'
import { rowOf } from '../../rows'
import { beside } from '../../tabs'

const PAUSE = 250 // ms on a row, before it shows: an arrow that is held asks for no page on its way

/** `placeOf`: where the row `id` opens; null when it is not there. To be given each key that is pressed in the
 * list, and each move of the focus to a row. */
export function useBeside(level: () => string, placeOf: (id: string) => Place | null) {
  let mine: { id: string; shown: object } | null = null
  let timer: number | undefined
  onBeforeUnmount(() => { clearTimeout(timer) })

  function show(id: string): void {
    const place = placeOf(id)
    if (place === null) return
    const shown = { level: level(), place }
    beside.value = shown
    mine = { id, shown }
  }
  const isMine = () => mine !== null && beside.value === mine.shown
  function pressed(event: KeyboardEvent): void {
    const row = event.target instanceof Element ? rowOf(event.target) : null
    // from the page beside, the row opens in place of the list, as every row does
    if (!row?.dataset.row || !matches(event, ACTS.openBeside) || row.closest('.beside-page')) return
    event.preventDefault()
    if (!event.repeat) show(row.dataset.row)
  }
  function moved(id: string): void {
    clearTimeout(timer)
    if (isMine() && mine?.id !== id) timer = window.setTimeout(() => { if (isMine()) show(id) }, PAUSE)
  }
  return { pressed, moved }
}
