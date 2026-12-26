// Ticks on the day: one after the other, in the order they were pressed. Pressing again what is on its
// way is no second one, and neither is the second press of a double one, where the next row has come under
// the pointer by then. (By keys the page's rows see to that: `rows.ts`.)
import { nextTick, reactive } from 'vue'
import { give } from '../../focus'
import { goOn } from '../../rows'

const DOUBLE = 500 // ms
const NEAR = 5 // px

let last = { x: 0, y: 0, at: -Infinity }
/** Whether a click is the second of a double one: there and then, whatever stands there now. */
export function isSecond({ detail, clientX: x, clientY: y }: MouseEvent): boolean {
  if (!detail) return false // of a key
  const at = performance.now()
  const is = at - last.at < DOUBLE && Math.abs(x - last.x) < NEAR && Math.abs(y - last.y) < NEAR
  last = { x, y, at }
  return is
}

export type OnTheWay = ReadonlySet<string>
/** What is being ticked, by the ids of the rows that it is of. */
export function useTicks() {
  const going = reactive(new Set<string>())
  /** Do `work`, which ticks the rows known by `ids`, unless one of them is being ticked. */
  async function once(ids: string[], work: () => Promise<boolean>): Promise<boolean> {
    if (ids.some((id) => going.has(id))) return false
    for (const id of ids) going.add(id)
    try {
      return await work()
    } finally {
      for (const id of ids) going.delete(id)
    }
  }
  return { going: going as OnTheWay, once }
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
