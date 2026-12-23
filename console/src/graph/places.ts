// Where the artifacts of each picture are, in the page's memory only: one that is opened again, or
// that had a filter for a while, has them where they were.
import type { Places, Point } from './layout'

const KEPT = 30 // pictures
const kept = new Map<string, Map<string, Point>>()

export const placesOf = (picture: string): Places => kept.get(picture) ?? new Map()
export function keepPlaces(picture: string, places: Places): void {
  const all = kept.get(picture) ?? new Map<string, Point>()
  for (const [id, at] of places) all.set(id, at)
  kept.delete(picture)
  kept.set(picture, all) // the last one again
  for (const first of [...kept.keys()].slice(0, -KEPT)) kept.delete(first)
}
export const forgetPlaces = (): void => kept.clear()
