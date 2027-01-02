// The screens and the levels there are, by part of their name, for Ctrl+K and the search page; and the way
// from one level to another.
import type { Router } from 'vue-router'
import { ACTS, LEVELS } from './acts'
import { shownKeys } from './keys'
import { labelOf, pageIn, start } from './levels'
import type { Place } from './looking'
import { folded, holds, marked, type Piece, wordsOf } from './marks'
import { AT_GLOBAL, FIRST, GLOBAL, RECENT, type Screen, screenAt, SCREENS } from './screens'
import { goToLevel } from './tabs'

export interface Way { key: string; label: Piece[]; hint: string; to: Place }

/** Where a screen is in `level`; in Global (null), the page that shows it for each level. */
export const screenIn = (level: string | null, screen: Screen): string =>
  (screen === GLOBAL ? pageIn(null) : pageIn(level, ...screen.path.split('/')))
/** The list in `level` of the screen that the page at `path` is of; in Global (null) the page of its own that
 * is of that screen, else its first. */
export function sameIn(level: string | null, path: string): string {
  const screen = screenAt(path.split('/').slice(path.startsWith('/l/') ? 3 : 2).join('/'))
  if (level === null) return screenIn(null, AT_GLOBAL.find((one) => one.screen === screen)?.screen ?? GLOBAL)
  return screenIn(level, screen ?? FIRST)
}
/** Another level is gone to where it was left, and at the same screen when it was not open yet; the one
 * the reader is in (`here`), at the list of their screen, as a run is one of its own level. Global (null) is
 * gone to in the same way. */
export function openLevel(router: Router, level: string | null, here: string | null): void {
  const list = sameIn(level, router.currentRoute.value.path)
  if (level === here) void router.push(list)
  else goToLevel(router, level, list)
}
/** `not built yet`, as the menu says it too. */
export const isBuilt = (screen: Screen): boolean => !!screen.pages

/** A screen, or a tab of one, which has a name of its own and no number. `words`: what else it is found by. */
interface Spot { screen: Screen; label: string; to: string; words: readonly string[]; tab?: true }
/** The names in a name: Runs and jobs. */
const namesIn = (label: string): string[] => folded(label).split(/, | and /)
/** What the address of a screen or a tab calls it, what its page is called, and what the page of one thing
 * in it is: Lakes is found by table, Vault by profile. */
function calledBy({ pages: its }: Screen, at: string): string[] {
  const pages = its ?? []
  const isIts = (path: string) => path === at || (path.includes('/:') && (path.startsWith(`${at}/:`) || !pages.some((page) => path.startsWith(`${page.path}/:`)) && pages[0]?.path === at))
  return [at.replace(/.*\//, ''), ...pages.filter(({ path }) => isIts(path)).map(({ title }) => title)].map(folded)
}
function spots(level: string | null): Spot[] {
  // all that was opened lately is of a level: Global's menu has no Recent
  const some = SCREENS.filter((screen) => level !== null || screen !== RECENT).map((screen): Spot => ({
    screen, label: screen.label, to: screenIn(level, screen), words: [String(screen.number ?? ''), ...screen.also ?? [], ...calledBy(screen, screen.path)].filter(Boolean),
  }))
  if (level === null) return some // which shows a screen, and none of its tabs
  return some.flatMap((spot) => [spot, ...(spot.screen.pages ?? [])
    .filter(({ path }) => path !== spot.screen.path && !path.includes(':'))
    .map(({ path, title }): Spot => ({ screen: spot.screen, label: title, to: pageIn(level, ...path.split('/')), words: calledBy(spot.screen, path), tab: true }))])
}
/** Each word as one of its kind: a query is found in Queries, and libraries in Library. */
export const single = (text: string): string => text.replace(/\b\w+/g, (word) => word.replace(/ies$/, 'y').replace(/(ch|sh|ss|x)es$/, '$1').replace(/([^s])s$/, '$1'))
/** Whether `name` starts with `typed`, or with the same words in another number. */
const starts = (name: string, typed: string): boolean => name.startsWith(typed) || `${single(name)} `.startsWith(`${single(typed)} `)
const LEAD = /^go( to)?( |$)/ // of the names, which the list shows as "Go to Queries"

/** The screens, and their tabs, that `typed` finds: `first` those that it starts to name, by a name or
 * another word for it, in either number, and `others` whose name has each word of it. The nearest comes
 * first: a name, a word or a number that is all of it, a screen before its tab, then the name whose first word has the fewest letters more
 * ("run" is Runs and jobs, not Runtimes), a tab, a later name in it, and the start of another word. One
 * that is not built yet is never first, or Enter would open a page that only says so. */
export function screensLike(typed: string, level: string | null): { first: Way[]; others: Way[] } {
  const all = wordsOf(typed).join(' ')
  const text = all.replace(LEAD, '')
  if (!all) return { first: [], others: [] }
  const words = wordsOf(text)
  const first: { way: Way; far: number }[] = []
  const others: Way[] = []
  for (const spot of spots(level)) {
    const { screen, label, to, tab } = spot
    const name = folded(label)
    const by = text ? spot.words.find((word) => starts(word, text)) : undefined
    const far = !text ? Infinity : Math.min(
      by && single(by) === single(text) ? 0 : by ? 2000 + (screen.number ?? 0) : Infinity,
      single(name) === single(text) ? 0 : starts(name, text) ? (tab ? 1000 : 0) + name.replace(/ .*/, '').length : Infinity,
      namesIn(label).some((one) => starts(one, text)) ? 1500 : Infinity,
    )
    const other = by && !/\d/.test(by) && !starts(name, text) && !single(name).includes(single(by)) ? ` (${by})` : ''
    const way = {
      key: `screen ${to}`, label: marked(`Go to ${label}${other}`, words), to,
      hint: isBuilt(screen) ? [screen.number ? `screen ${screen.number}` : 'screen', tab || !screen.go ? '' : `G ${screen.go}`].filter(Boolean).join(' · ') : 'not built yet',
    }
    if (far < Infinity && isBuilt(screen)) first.push({ way, far })
    else if (far < Infinity || holds(label, words)) others.push(way)
  }
  return { first: first.sort((a, b) => a.far - b.far).map(({ way }) => way), others }
}

/** The levels beside `here` whose name, or what they are called, has each of `words`: the archived ones
 * too, and those that have no key. None for no words. Each leads from the page at `path` to its screen
 * there; to go to the level as its key does is `openLevel`. */
export function levelsLike(words: readonly string[], here: string | null, path: string): (Way & { level: string })[] {
  if (!words.length) return []
  return (start.value?.levels ?? [])
    .filter(({ name, display_name }) => name !== here && holds(`${labelOf(name)} ${display_name ?? ''}`, words))
    .map(({ name, number, status }) => {
      const act = LEVELS[number - 1]
      return {
        key: `go to level ${name}`, label: marked(`Go to ${labelOf(name)}`, words),
        hint: [status === 'active' ? 'level' : status, act && shownKeys(ACTS[act]).join('+')].filter(Boolean).join(' · '),
        to: sameIn(name, path), level: name,
      }
    })
}
