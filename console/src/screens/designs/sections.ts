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
  const headings = [...partsOf(lines)].filter(isHeading)
  const found = new Map<string, string>()
  headings.forEach(({ after, level, said }, at) => {
    const next = headings.slice(at + 1).find((one) => one.level <= level)
    const words = wordsOf(said)
    if (!found.has(words)) found.set(words, all.slice(after, next?.at))
  })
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
