// The names on a picture: as large at any zoom, and none on another. The first ones have their
// room, and one that finds none is left out until there is more of it.
export interface Box { x: number; y: number; width: number; height: number }

const LONGEST = 28 // letters
/** A name as short as the picture has it. By whole letters: one may be two of JavaScript's. */
export function shortened(name: string): string {
  const letters = [...name.replace(/\s+/g, ' ')]
  return letters.length > LONGEST ? `${letters.slice(0, LONGEST - 1).join('').trimEnd()}…` : letters.join('')
}

const apart = (a: Box, b: Box) =>
  a.x >= b.x + b.width || b.x >= a.x + a.width || a.y >= b.y + b.height || b.y >= a.y + a.height
/** For each of `wanted`, in their order, the first of its boxes that has room: none lies on one
 * before it, or on what is `taken`. One whose boxes have none is left out. */
export function fitting<B extends Box>(wanted: Iterable<readonly B[]>, taken: readonly Box[] = []): B[] {
  const placed: B[] = []
  for (const boxes of wanted) {
    const free = boxes.find((box) => taken.every((other) => apart(box, other)) && placed.every((other) => apart(box, other)))
    if (free) placed.push(free)
  }
  return placed
}

const FIRST_LETTER = /\p{L}/u
const RIGHT_TO_LEFT = /[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]/
/** Which way a name is written: as its first letter is. */
export const directionOf = (name: string): 'rtl' | 'ltr' => (RIGHT_TO_LEFT.test(FIRST_LETTER.exec(name)?.[0] ?? '') ? 'rtl' : 'ltr')
