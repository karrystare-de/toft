// Where a text holds the words that were searched for, by the rule of the server's search: `snippet_of` in
// `toft.core.search` gives a hit its line by it, and here the same place is found again in the text that
// opens. The tests of both read `tests/found.json`. It is not the rule of a filter (`holds` in `marks.ts`),
// which finds a word's middle too: a search knows words, and their beginnings while they are typed.
import { folded, placesOf } from './marks'

/** From where to where in the text, and which of the words it is. */
export interface Match { from: number; to: number; word: number }

const LONGEST = 200 // letters: a longer word is not looked for
/** How many are found in one text: more are neither lit nor counted. */
export const MOST = 5000
/** How much of a match, and of the text around it, the server's line keeps, in letters. */
const [MATCH, AROUND, NEAR, HIGHLIGHT] = [40, 60, 120, '**']
const SPACES = /[\t-\r\x1c-\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/g // as Python has them

/** The words of what was typed, as the server's `search_words` reads them, each as its parts. */
function askedFor(typed: string): string[][] {
  const words = typed.normalize('NFC').replace(/[\p{C}\p{Z}]/gu, ' ').split(' ').filter((word) => folded(word))
  return words.filter((word) => [...word].length <= LONGEST).map((word) => folded(word).match(/[\p{L}\p{N}]+/gu) ?? []).filter((parts) => parts.length)
}

/** `text` folded, with what it takes to find a place of that again in `text`. It goes by pieces of some
 * thousand letters, which end where a word does, so that only those that hold a match are measured. */
function foldedPieces(text: string) {
  const all: string[] = []
  const starts: { text: number; folded: number }[] = []
  const end = /\s|$/g
  for (let [at, sum] = [0, 0]; at < text.length;) {
    end.lastIndex = at + 2000
    const to = end.lastIndex < text.length ? (end.exec(text)?.index ?? text.length - 1) + 1 : text.length
    const piece = folded(text.slice(at, to))
    all.push(piece)
    starts.push({ text: at, folded: sum })
    at = to
    sum += piece.length
  }
  let [here, its]: [number, number[]] = [-1, []]
  /** Where in the text the letter `at` of the folded one is; for the end of a match, where its last letter ends. */
  function placed(at: number, isEnd: boolean): number {
    const of = isEnd ? at - 1 : at
    let [low, high] = [0, starts.length - 1]
    while (low < high) {
      const middle = (low + high + 1) >> 1
      if ((starts[middle]?.folded ?? 0) <= of) low = middle
      else high = middle - 1
    }
    const [start, next] = [starts[low] ?? { text: 0, folded: 0 }, starts[low + 1]?.text ?? text.length]
    if (here !== low) [here, its] = [low, placesOf(text.slice(start.text, next))]
    return start.text + (its[at - start.folded] ?? next - start.text)
  }
  return { all: all.join(''), placed }
}

/** The places of `text` that hold one of the words that were `typed`, the first `MOST`. A word is one from
 * its start, and may go on; one with signs in it (`orders_daily`) is each of its parts in a row. */
export function matchesOf(text: string, typed: string): Match[] {
  const words = askedFor(typed)
  if (!words.length) return []
  const pattern = new RegExp(`(?<![\\p{L}\\p{N}])(?:${words.map((parts) => `(${parts.join('[^\\p{L}\\p{N}]+')}[\\p{L}\\p{N}]*)`).join('|')})`, 'gu')
  const { all, placed } = foldedPieces(text)
  const matches: Match[] = []
  for (let one = pattern.exec(all); one && matches.length < MOST; one = pattern.exec(all)) {
    const word = one.findIndex((part, at) => at > 0 && part !== undefined) - 1
    matches.push({ from: placed(one.index, false), to: placed(pattern.lastIndex, true), word })
  }
  return matches
}

const letters = (text: string) => [...text.normalize('NFC')]
const oneLine = (part: readonly string[]) => [...part.join('').replace(SPACES, ' ').replaceAll(HIGHLIGHT, '')]
const head = (part: string[], size: number) => (part.length <= size ? part : [...part.slice(0, size - 1), '…']).join('')
const tail = (part: string[], size: number) => (part.length <= size ? part : ['…', ...part.slice(1 - size)]).join('')
function middle(part: string[]): string {
  const half = Math.floor((AROUND - 1) / 2)
  return part.length <= AROUND ? part.join('') : [...part.slice(0, half), '…', ...part.slice(-half)].join('')
}

/** The line that the server shows of a text it found by the match `at`: what is around it and the others that
 * are near it, each cut to its bound. */
function lineAt(text: string, matches: readonly Match[], at: number): string {
  const first = matches[at]
  if (!first) return ''
  const near = [first]
  for (const one of matches.slice(at + 1, at + 1 + NEAR)) {
    if (letters(text.slice(first.from, one.to)).length > NEAR) break
    near.push(one)
  }
  const FAR = 16 * NEAR // enough of the text for that many letters, however many marks each has
  const last = near.at(-1) ?? first
  const parts = [tail(oneLine(letters(text.slice(Math.max(0, first.from - FAR), first.from)).slice(-NEAR)), AROUND)]
  near.forEach(({ from, to }, nth) => {
    if (nth) parts.push(middle(oneLine(letters(text.slice(near[nth - 1]?.to, from)))))
    parts.push(head(oneLine(letters(text.slice(from, to))), MATCH))
  })
  return [...parts, head(oneLine(letters(text.slice(last.to, last.to + FAR)).slice(0, NEAR)), AROUND)].join(HIGHLIGHT)
}

/** Which of `matches` it is that a hit showed as `snippet`: the first with the very same line. Null when none
 * has it, as the text was changed since: another place that only holds the word is not what was seen. */
export function placeOf(text: string, matches: readonly Match[], snippet: string): number | null {
  const its = snippet.split(HIGHLIGHT)[1]
  if (!its) return null
  const at = matches.findIndex(({ from, to }, nth) => head(oneLine(letters(text.slice(from, to))), MATCH) === its && lineAt(text, matches, nth) === snippet)
  return at < 0 ? null : at
}
