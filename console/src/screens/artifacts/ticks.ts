// What is ticked in a list, for one change to all of it. The list is read again every few seconds, and
// other windows change what is in it: what was ticked stays ticked until the filters say something else, a
// change is for those that show alone, and the server leaves one that is no longer what its reader ticked
// (`seen` in `toft.artifacts.many`).
import { computed, shallowRef, watch } from 'vue'
import { useKept } from '../../visits'

/** A row that can be ticked, whichever list it is of. */
export interface Row {
  id: string
  type: string
  /** Its name, without its level. */
  name: string
  kind: string | null
  status: string
  stage: string | null
  tags: string[]
  /** The mark of its last change, as the list says it. */
  mark: string
}
/** As many as one change takes: `AT_ONCE` in `toft.artifacts.many`. */
export const MOST_AT_ONCE = 200

/** All that a row says of itself, but that it was changed. */
const says = (row: Row): string => JSON.stringify({ ...row, mark: '' })

/** `rows`: those that show and can be ticked. `of`: what the list is asked for; with other filters nothing
 * is ticked any more. */
export function useTicks(rows: () => Row[], of: () => string) {
  const ticked = shallowRef<ReadonlyMap<string, Row>>(new Map())
  useKept('ticked', ticked, true) // for who looks at one of them and comes back; in another order too
  const none = () => { ticked.value = new Map() }
  watch(of, none)
  watch(rows, (now) => {
    // Its text was changed, or a link of it, and all that shows here is the same: it is still what was ticked.
    // One that has another name, kind or tag by now is not: the server is told of it as it was.
    const moved = now.filter((row) => {
      const was = ticked.value.get(row.id)
      return was && was.mark !== row.mark && says(was) === says(row)
    })
    if (moved.length) ticked.value = new Map([...ticked.value, ...moved.map((row): [string, Row] => [row.id, row])])
  })

  const tickedNow = shallowRef<{ id: string } | null>(null)
  const chosen = computed(() => rows().flatMap(({ id }) => ticked.value.get(id) ?? []))
  const isAll = computed(() => !!chosen.value.length && chosen.value.length === rows().length)
  function set(those: readonly Row[], on: boolean): void {
    const now = new Map(ticked.value)
    for (const row of those) {
      if (on) now.set(row.id, row)
      else now.delete(row.id)
    }
    ticked.value = now
  }
  return {
    /** Those that are ticked and show, each as it was when it was ticked. */
    chosen,
    /** How many are ticked, and don't show: nothing is done to them. */
    hidden: computed(() => ticked.value.size - chosen.value.length),
    has: (id: string) => ticked.value.has(id),
    toggle: (row: Row) => {
      const on = !ticked.value.has(row.id)
      set([row], on)
      if (on) tickedNow.value = { id: row.id }
    },
    /** The one that its reader ticked last, by itself. */
    tickedNow,
    isAll,
    toggleAll: () => { set(rows(), !isAll.value) },
    none,
    /** Once `those` were changed: only the ones that were `left` stay ticked, as they are now. */
    done: (those: readonly Row[], left: ReadonlySet<string>) => {
      set(those, false)
      set(rows().filter(({ id }) => left.has(id)), true)
    },
  }
}
export type Ticks = ReturnType<typeof useTicks>
