// Where the cursor of a document was last: the server keeps it, a line and a letter, and nothing of
// what stands there, so that the page opens there the next day too. Not to have it is no failure: the
// text opens under its first heading.
import { onBeforeUnmount, ref } from 'vue'
import { inLevel, post, sayLast } from '../../api'
import type { Spot } from '../../editor/starts'
import { useLastWord } from '../../lastword'

const RESTS = 2000 // ms after the last step
/** What is on its way to the server: a page that is opened again at once knows better than it. */
const waiting = new Map<string, Spot>()
const nameOf = (level: string, id: string) => `${level} ${id}`
export const placeKept = (level: string, id: string, said: Spot | null | undefined): Spot | null => waiting.get(nameOf(level, id)) ?? said ?? null

/** `now`: where it is; null when that is not to be kept. It gives what is to be called as it moves. */
export function usePlace(of: () => { level: string; id: string }, now: () => Spot | null): () => void {
  const moved = ref(false)
  let timer: number | undefined
  const taken = (): [path: string, name: string, at: Spot] | null => {
    window.clearTimeout(timer)
    const at = moved.value ? now() : null
    moved.value = false
    const { level, id } = of()
    return at && [inLevel(level, 'documents', id, 'place'), nameOf(level, id), at]
  }
  async function tell(): Promise<void> {
    const [path, name, at] = taken() ?? []
    if (!path || !name || !at) return
    waiting.set(name, at)
    await post(path, at).catch(() => undefined)
    if (waiting.get(name) === at) waiting.delete(name)
  }
  useLastWord(() => moved.value, () => {
    const [path, , at] = taken() ?? []
    if (path && at) sayLast(path, at)
  })
  onBeforeUnmount(() => void tell())
  return () => {
    moved.value = true
    window.clearTimeout(timer)
    timer = window.setTimeout(() => void tell(), RESTS)
  }
}
