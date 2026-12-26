// The screens and the levels there are, by part of their name: for Ctrl+K and the search page.
import { ACTS, LEVELS } from './acts'
import { folded } from './gridfind'
import { shownKeys } from './keys'
import { labelOf, pageIn, start } from './levels'
import type { Place } from './looking'
import { marked, type Piece } from './marks'
import { FIRST, GLOBAL, type Screen, SCREENS } from './screens'

export interface Way { key: string; label: Piece[]; hint: string; to: Place }

/** Where a screen is in `level`; in Global (null), the page that shows it for each level. */
export const screenIn = (level: string | null, screen: Screen): string =>
  (screen === GLOBAL ? pageIn(null) : pageIn(level, ...screen.path.split('/')))
/** `not built yet`, as the menu says it too. */
export const isBuilt = (screen: Screen): boolean => !!screen.pages

/** A screen, or a tab of one, which has a name of its own and no number. */
interface Spot { screen: Screen; label: string; to: string; words: readonly string[]; tab?: true }
function spots(level: string | null): Spot[] {
  const some = SCREENS.map((screen): Spot => ({ screen, label: screen.label, to: screenIn(level, screen), words: [String(screen.number), ...screen.also ?? []] }))
  if (level === null) return some // which shows a screen, and none of its tabs
  return some.flatMap((spot) => [spot, ...(spot.screen.pages ?? [])
    .filter(({ path }) => path !== spot.screen.path && !path.includes(':'))
    .map(({ path, title }): Spot => ({ screen: spot.screen, label: title, to: pageIn(level, ...path.split('/')), words: [], tab: true }))])
}
const LEAD = /^go( to)?( |$)/ // of the names, which the list shows as "Go to Queries"

/** The screens, and their tabs, that `typed` finds: `first` those whose name, number or other word
 * starts with it, and `others` whose name has each word of it. The nearest comes first: a number that
 * is all of it, then the name whose first word has the fewest letters more ("run" is Runs and jobs,
 * not Runtimes), a tab, and another word. One that is not built yet is never first, or Enter would
 * open a page that only says so. */
export function screensLike(typed: string, level: string | null): { first: Way[]; others: Way[] } {
  const all = folded(typed).trim().replace(/\s+/g, ' ')
  const text = all.replace(LEAD, '')
  if (!all) return { first: [], others: [] }
  const words = text.split(' ').filter(Boolean)
  const first: { way: Way; far: number }[] = []
  const others: Way[] = []
  for (const spot of spots(level)) {
    const { screen, label, to, tab } = spot
    const name = folded(label)
    const by = text && !name.startsWith(text) ? spot.words.find((word) => word.startsWith(text)) : undefined
    const other = by && screen.also?.includes(by) ? ` (${by})` : ''
    const way = {
      key: `screen ${to}`, label: marked(`Go to ${label}${other}`, words), to,
      hint: isBuilt(screen) || screen === GLOBAL ? [`screen ${screen.number}`, tab || !screen.go ? '' : `G ${screen.go}`].filter(Boolean).join(' · ') : 'not built yet',
    }
    if (text && isBuilt(screen) && (by || name.startsWith(text))) first.push({ way, far: by === text ? 0 : by ? 2000 + (screen.number ?? 0) : (tab ? 1000 : 0) + name.replace(/ .*/, '').length })
    else if (by || words.every((word) => name.includes(word))) others.push(way)
  }
  return { first: first.sort((a, b) => a.far - b.far).map(({ way }) => way), others }
}

/** The levels beside `here` whose name, or what they are called, has each of `words`: the archived ones
 * too, and those that have no key. None for no words. */
export function levelsLike(words: readonly string[], here: string | null): Way[] {
  if (!words.length) return []
  return (start.value?.levels ?? [])
    .filter(({ name, display_name }) => name !== here && words.every((word) => `${labelOf(name)} ${display_name ?? ''}`.toLowerCase().includes(word)))
    .map(({ name, number, status }) => {
      const act = LEVELS[number - 1]
      return {
        key: `go to level ${name}`, label: marked(`Go to ${labelOf(name)}`, words),
        hint: [status === 'active' ? 'level' : status, act && shownKeys(ACTS[act]).join('+')].filter(Boolean).join(' · '),
        to: pageIn(name, FIRST.path),
      }
    })
}
