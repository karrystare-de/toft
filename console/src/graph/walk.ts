// Going from one artifact of a picture to another with the arrows.
import type { Places, Point } from './layout'

const WAYS = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowDown: [0, 1], ArrowUp: [0, -1] } as const
export type Arrow = keyof typeof WAYS
export const isArrow = (key: string): key is Arrow => Object.hasOwn(WAYS, key)

/** The nearest that way of `from`: one that is `linked` to it when there is any, else any other.
 * Null when nothing is that way. */
export function toward(from: string, arrow: Arrow, places: Places, linked: ReadonlySet<string>): string | null {
  const here = places.get(from)
  if (!here) return null
  const [right, down] = WAYS[arrow]
  const nearest = (among: Iterable<[string, Point]>) => {
    let found: string | null = null
    let least = Infinity
    for (const [id, at] of among) {
      const along = (at.x - here.x) * right + (at.y - here.y) * down
      const aside = Math.abs((at.x - here.x) * down) + Math.abs((at.y - here.y) * right)
      if (id === from || along <= 0 || aside > along) continue // each way is a quarter of all of them
      const far = along + aside
      if (far < least) [found, least] = [id, far]
    }
    return found
  }
  return nearest([...places].filter(([id]) => linked.has(id))) ?? nearest(places)
}
