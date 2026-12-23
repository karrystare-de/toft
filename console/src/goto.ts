// The screens there are, by part of their name: for Ctrl+K and the search page.
import { pageIn } from './levels'
import type { Place } from './looking'
import { marked, type Piece } from './marks'
import { GLOBAL, GROUPS } from './screens'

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
