// How far the text of a design is, by the sections of its template: a section is written once it
// says more than the template began it with.
import { isHeading, partsOf, wordsOf } from '../../editor/sections'

/** `gone`: the text has no section of that name (any more). */
export type State = 'written' | 'empty' | 'gone'

const bare = (text: string): string => text.replace(/\s+/g, '')

/** What stands under each heading of `text`, up to the next of its rank or a higher one, by the
 * heading's words: the first of those that say the same. */
function bodies(text: string): Map<string, string> {
  const lines = text.split(/\r\n|\r|\n/)
  const all = lines.join('\n')
  const found = new Map<string, string>()
  // from the last one up, with where the next heading of each rank begins: a text may have very many
  const next = Array.from({ length: 7 }, () => all.length)
  for (const { at, after, level, said } of [...partsOf(lines)].filter(isHeading).reverse()) {
    found.set(wordsOf(said), all.slice(after, Math.min(...next.slice(1, level + 1))))
    next[level] = at
  }
  return found
}

/** The state of each of the `sections` in `text`, which began as the template's text `begun`. */
export function statesOf(text: string, sections: readonly { title: string }[], begun: string): State[] {
  const [now, was] = [bodies(text), bodies(begun)]
  return sections.map(({ title }) => {
    const said = now.get(wordsOf(title))
    if (said === undefined) return 'gone'
    return bare(said) === '' || bare(said) === bare(was.get(wordsOf(title)) ?? '') ? 'empty' : 'written'
  })
}
