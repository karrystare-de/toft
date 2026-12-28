// What a hit showed of a text, handed to the page that opens it: that one goes there and lights the words.
// They were typed, and the line is the text's own, so neither is ever in an address, nor in anything that the
// browser keeps. The step to the page has a name for them and no more, and what it names is in this page's
// memory: Back, another tab of the console and the page beside find it there. After a reload, and in a tab
// that the browser opens, the name says nothing: the text opens as from anywhere else.
import type { Place, Step } from './looking'

export interface Sought {
  /** The artifact whose text it is of. */
  id: string
  /** What was typed. */
  text: string
  /** The line that the hit showed, with its matches between `**`s. */
  snippet: string
}
const MOST = 2000 // hits: a list shows 200 of them
const own = crypto.randomUUID() // so that no name is another page's, nor this one's from before a reload
let last = 0
/** By what it says: a list that is drawn again hands over nothing anew. */
const handed = new Map<string, { found: string; sought: Sought }>()

/** The page at `address`, at what was found in its text. */
export function atWords(address: string, { id, text, snippet }: Sought): Place {
  const said = JSON.stringify([id, text, snippet])
  const its = handed.get(said) ?? { found: `${own} ${last += 1}`, sought: { id, text, snippet } }
  handed.delete(said)
  handed.set(said, its) // the last one again
  for (const first of [...handed.keys()].slice(0, -MOST)) handed.delete(first)
  return { path: address, query: {}, state: { found: its.found }, force: true }
}
/** What the text of the artifact `id` was found by, when the page came by such a hit. */
export const soughtIn = ({ found }: Step, id: string): Sought | null =>
  [...handed.values()].find((one) => one.found === found && one.sought.id === id)?.sought ?? null

/** The name of what `place` was found by, for the link that leads there (`data-found`). */
export const foundOf = (place: Place): string | undefined => (typeof place === 'string' ? undefined : place.state.found)
/** Where a link leads, when something else than a press on it opens that: with what was found there. */
export function placeOn(link: HTMLElement): Place {
  const [address, { found }] = [link.getAttribute('href') ?? '', link.dataset]
  return found ? { path: address, query: {}, state: { found }, force: true } : address
}
