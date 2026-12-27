// Ticks on the day: one after the other, in the order they were pressed. Pressing again what is on its
// way is no second one, and neither is the second press of a double one, where the next row has come under
// the pointer by then (`moment.ts`). By keys the page's rows see to that: `rows.ts`.
import { nextTick, shallowReactive } from 'vue'
import { give } from '../../focus'
import { changes } from '../../moment'
import { goOn } from '../../rows'

/** Whether the row known by this id is being ticked, or by the id of a task, that is marked done. */
export type OnTheWay = (id: string) => boolean
export function useTicks() {
  const going = shallowReactive(new Map<string, string | null>()) // rows, each with the task that its tick closes
  /** Do `work`, which ticks the row known by `id` and marks `task` done, unless it is on its way. Another
   * row about the same task is another tick. */
  async function once(id: string, task: string | null, work: () => Promise<boolean>): Promise<boolean> {
    if (going.has(id)) return false
    changes()
    going.set(id, task)
    try {
      return await work()
    } finally {
      going.delete(id)
    }
  }
  const isGoing: OnTheWay = (id) => going.has(id) || [...going.values()].includes(id)
  return { isGoing, once }
}

/** Once the box in `row` was ticked, and can be no more: the next one of its list has the focus, else the
 * one before, else the row. */
export async function goOnFrom(row: HTMLElement | null): Promise<void> {
  await nextTick()
  const its = row?.querySelector<HTMLInputElement>('input[type=checkbox]')
  if (!row?.isConnected || !its?.disabled) return
  if (document.activeElement === its) give(its) // some browsers leave it there, which is nowhere to go on from
  const boxes = [...row.closest('[data-rows]')?.querySelectorAll<HTMLElement>('input[type=checkbox]:not(:disabled)') ?? []]
  const next = boxes.find((one) => row.compareDocumentPosition(one) & Node.DOCUMENT_POSITION_FOLLOWING) ?? boxes.at(-1)
  if (!next) row.tabIndex = -1
  goOn(next ?? row)
}
