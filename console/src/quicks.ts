// What stands in Pinned and in Recent, as the menu, Ctrl+K and the Knowledge home show them: the pins in their
// order, and of what was opened last the newest eight that are neither pinned nor open now. What is open would
// come first as it opens, and push the others down under the mouse.
import { computed } from 'vue'
import type { Shape } from './components/shapes'
import { pageIn } from './levels'
import { asItIs, type Place } from './looking'
import { type Kept, type Pages, pagesOf, type Pin, type Recent, sortOf } from './pages'
import { openPages } from './recent'
import { openIn } from './screens/artifacts/address'
import { inWords, visible } from './text'

export const FEW = 8 // of Recent, in the menu
/** After G: a pin for each digit but 0, which is Global's. */
export const BY_DIGIT = 9

/** What tells one from the others. */
export const keyOf = ({ id, page }: Kept): string => id ?? page ?? ''
/** What the server knows it by. */
export const bodyOf = ({ id, page }: Kept): { id: string } | { page: string } => (id === null ? { page: page ?? '' } : { id })
/** Its address. */
const addressOf = (level: string, one: Kept): string => (one.page === null ? openIn(level, { ...one, id: one.id ?? '' }) : `${pageIn(level)}/${one.page}`)
/** Where it opens: a list that has no filter here opens with none, and not as it was left (`asleft.ts`). The pin
 * beside it may be of the same list with one. */
export const wayTo = (level: string, one: Kept): Place => (one.type === 'screen' ? asItIs(addressOf(level, one)) : addressOf(level, one))
export const isPersonals = ({ id }: Kept): boolean => !!id?.startsWith('personal:')
/** What it is called, without the prefix of Personal's, which a dot says. */
export const calledIn = (one: Kept): string => visible(isPersonals(one) ? one.name.replace(/^personal:/, '') : one.name)

/** Whether it is the page at `page`, an address after the level: what has a name there and an id here is known by
 * where it opens. */
export function isAt(one: Kept, level: string, page: string): boolean {
  if (one.page === page || addressOf(level, one) === `${pageIn(level)}/${page}`) return true
  const last = page.split('?')[0]?.split('/').at(-1) ?? ''
  return one.id !== null && last === encodeURIComponent(one.id)
}
/** The pin of the page at `page`, if it has one. */
export const pinOf = (pages: Pages, level: string, page: string): Pin | undefined => pages.pins.find((one) => isAt(one, level, page))

export const recentOf = ({ pins, recent }: Pages, level: string): Recent[] => {
  const pinned = new Set(pins.map(keyOf))
  const open = openPages(level)
  return recent.filter((one) => !pinned.has(keyOf(one)) && !open.some((page) => isAt(one, level, page))).slice(0, FEW)
}
/** Both lists of `level` as they are now; null until they are known, and for Global. */
export const useQuicks = (level: () => string | null) => computed(() => {
  const [of, pages] = [level(), pagesOf(level())]
  return of !== null && pages ? { pins: pages.pins, recent: recentOf(pages, of), opened: pages.opened } : null
})

const WORDS: Record<string, string> = { screen: 'page', list: 'filtered list', lake_table: 'table', library_file: 'file', schedule_entry: 'entry', tenant: 'page' }
/** What one is, in a word or two: `note`, `filtered list`. A document says its kind, where it has one. */
export const wordOf = (one: Kept): string => WORDS[one.type] ?? inWords(sortOf(one.type === 'document' ? one : { ...one, kind: null }))

/** The same of one that has a name of its own: what that is a name for. */
export const whatIs = (one: Kept | Pin): string => ('own_name' in one && one.own_name ? visible(one.title) : wordOf(one))

const ICONS: Record<string, Shape> = {
  screen: 'page', list: 'filters', tenant: 'page', document: 'document', template: 'document', lake_table: 'table', query: 'query', profile: 'profile', project: 'folder', scope: 'folder', lake: 'folder',
  library_file: 'file', run: 'run', day: 'day', week: 'day', schedule_entry: 'day', preset: 'preset', operation: 'tool', notebook: 'notebook', task: 'task', pipeline: 'pipeline', initiative: 'initiative', runtime: 'runtime',
}
export const iconOf = ({ type }: Kept): Shape => (Object.hasOwn(ICONS, type) ? ICONS[type] : undefined) ?? 'page'
