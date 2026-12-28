// The headings of a text by their words, and which of them its reader is under: what the outline beside it
// shows. They are those that a `[[name#section]]` finds (`sections.ts`), so one in a block of code is none,
// and one that is underlined is one. The page reads this without the editor, which it does not wait for.
import { type Heading, isHeading, partsOf } from './sections'

export interface Head {
  /** Its words, as they are read: without the signs of Markdown. */
  said: string
  /** How many of the headings before it, it stands under: levels that are left out count for nothing. */
  depth: number
}
export interface Outlined {
  heads: readonly Head[]
  /** Which of them the reader is under; -1 before the first. */
  now: number
}
const SIGNS: [RegExp, string][] = [
  [/!?\[\[([^[\]|]+)\|([^[\]]+)\]\]/g, '$2'], [/!?\[\[([^[\]]+)\]\]/g, '$1'], // [[name|words]], [[name]]
  [/!?\[([^[\]]*)\]\((?:[^()\s]|\([^()\s]*\))*(?:\s+"[^"]*")?\)/g, '$1'], // [words](address)
  [/(\*{1,3}|~~)(?=\S)(.+?)(?<=\S)\1/g, '$2'], [/(?<![\p{L}\p{N}_])(_{1,3})(?=\S)(.+?)(?<=\S)\1(?![\p{L}\p{N}_])/gu, '$2'],
]
const MOST = 200 // letters of a heading: the outline shows two lines of one
/** A sign that is only a letter here, in code or behind a `\`, is another one meanwhile, and nothing reads it as a sign. */
const ASIDE = 0xe000
const aside = (text: string) => text.replace(/[!-/:-@[-`{-~]/g, (sign) => String.fromCharCode(ASIDE + sign.charCodeAt(0)))
const back = (text: string) => text.replace(/[\ue000-\ue07f]/g, (sign) => String.fromCharCode(sign.charCodeAt(0) - ASIDE))
/** The words of a heading, as they are read: a link by its own, and code letter for letter. */
export function readAs(said: string): string {
  const bare = said.slice(0, MOST).replace(/\\([!-/:-@[-`{-~])|(?<!`)(`+)(?!`)(.+?)(?<!`)\2(?!`)/g, (_, sign?: string, _marks?: string, code = '') => aside(sign ?? code.trim()))
  return back(SIGNS.reduce((text, [sign, words]) => text.replace(sign, words), bare)).replace(/\s+/g, ' ').trim()
}

/** The headings of a text that say something, in its order, and where each starts. */
export function headsOf(lines: Iterable<string>): (Head & { at: number })[] {
  const over: number[] = [] // the levels that the next one may stand under
  const its = [...partsOf(lines)].filter((part): part is Heading => isHeading(part) && !!readAs(part.said))
  return its.map(({ at, level, said }) => {
    while ((over.at(-1) ?? 0) >= level) over.pop()
    return { at, said: readAs(said), depth: over.push(level) - 1 }
  })
}

const LONG = { heads: 3, lines: 60, letters: 3000 }
/** Whether a text is so long that its reader has more use for its outline than for anything else beside it. */
export function isLong(text: string): boolean {
  const lines = text.split(/\r\n|\r|\n/)
  return (lines.length >= LONG.lines || text.length >= LONG.letters) && headsOf(lines).length >= LONG.heads
}

/** Which of `places` its reader is under: where the cursor is, while that is in sight, or else at the first
 * line that is. */
export function partAt(places: readonly number[], cursor: number, sight: { from: number; to: number }): number {
  const at = cursor >= sight.from && cursor <= sight.to ? cursor : sight.from
  return places.findLastIndex((place) => place <= at)
}
