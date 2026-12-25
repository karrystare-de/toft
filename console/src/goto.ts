// The screens and the levels there are, by part of their name: for Ctrl+K and the search page.
import { ACTS, LEVELS } from './acts'
import { shownKeys } from './keys'
import { labelOf, pageIn, start } from './levels'
import type { Place } from './looking'
import { marked, type Piece } from './marks'
import { FIRST, GLOBAL, GROUPS } from './screens'

export interface Way { key: string; label: Piece[]; hint: string; to: Place }

/** The screens whose name has each of `words`, in `level`; none for no words. */
export function screensLike(words: readonly string[], level: string | null): Way[] {
  if (!words.length) return []
  return [...GROUPS.flatMap((group) => group.screens), GLOBAL]
    .filter((screen) => words.every((word) => screen.label.toLowerCase().includes(word)))
    .map((screen) => ({
      key: `screen ${screen.path}`, label: marked(`Go to ${screen.label}`, words),
      hint: screen.pages || screen === GLOBAL ? `screen ${screen.number}` : 'not built yet',
      to: screen === GLOBAL ? pageIn(null) : pageIn(level, screen.path),
    }))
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
