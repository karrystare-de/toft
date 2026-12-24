// Going from one artifact of a picture to another with the arrows.
import type { Places } from './layout'

const WAYS = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowDown: [0, 1], ArrowUp: [0, -1] } as const
export type Arrow = keyof typeof WAYS
export const isArrow = (key: string): key is Arrow => Object.hasOwn(WAYS, key)

/** In words, where an arrow points from one. */
export const WHERE: Record<Arrow, string> = { ArrowRight: 'on its right', ArrowLeft: 'on its left', ArrowDown: 'below it', ArrowUp: 'above it' }

/** The nearest that way of `from`: one of `among`, or any (null). Null when none of them is that way. */
export function toward(from: string, arrow: Arrow, places: Places, among: ReadonlySet<string> | null): string | null {
  const here = places.get(from)
  if (!here) return null
  const [right, down] = WAYS[arrow]
  let found: string | null = null
  let least = Infinity
  for (const [id, at] of places) {
    if (id === from || (among && !among.has(id))) continue
    const along = (at.x - here.x) * right + (at.y - here.y) * down
    const aside = Math.abs((at.x - here.x) * down) + Math.abs((at.y - here.y) * right)
    if (along <= 0 || aside > along) continue // each way is a quarter of all of them
    if (along + aside < least) [found, least] = [id, along + aside]
  }
  return found
}
