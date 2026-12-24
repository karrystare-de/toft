// Where the artifacts of each picture are, in the page's memory only: one that is opened again, or
// that had a filter for a while, has them where they were.
import type { Places, Point } from './layout'

const KEPT = 30 // pictures
export const REMEMBERED = 1500 // artifacts of one picture, the last ones that it showed
const kept = new Map<string, Map<string, Point>>()

export const placesOf = (picture: string): Places => kept.get(picture) ?? new Map()
export function keepPlaces(picture: string, places: Places): void {
  const all = kept.get(picture) ?? new Map<string, Point>()
  for (const [id, at] of places) {
    all.delete(id)
    all.set(id, at) // the last one again
  }
  for (const first of [...all.keys()].slice(0, -REMEMBERED)) all.delete(first)
  kept.delete(picture)
  kept.set(picture, all) // and so is the picture
  for (const first of [...kept.keys()].slice(0, -KEPT)) kept.delete(first)
}
export const forgetPlaces = (): void => kept.clear()
