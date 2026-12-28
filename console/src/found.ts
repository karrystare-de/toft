// Where a text holds the words that were searched for, by the rule of the server's search: `snippet_of` in
// `toft.core.search` gives a hit its line by it, and here the same place is found again in the text that
// opens. The tests of both read `tests/found.json`. It is not the rule of a filter (`holds` in `marks.ts`),
// which finds a word's middle too: a search knows words, and their beginnings while they are typed.
import { folded, partsOf, placesOf } from './marks'

/** From where to where in the text, and which of the words it is. */
export interface Match { from: number; to: number; word: number }

const LONGEST = 200 // letters: a longer word is not looked for
/** How many are found in one text: more are neither lit nor counted. The server looks for its line among as
 * many (`_MOST_MATCHES`), or that line may be of a place that is not found here. */
export const MOST = 5000
/** How much of a match, and of the text around it, the server's line keeps, in letters. */
const [MATCH, AROUND, NEAR, HIGHLIGHT] = [40, 60, 120, '**']
/** So many letters and digits of a line, beside the words that were found, tell it from another one. Of 6,000
 * lines of toft's own texts, 1 in 60 has fewer: such a one is known by what stands near it alone. */
const ENOUGH = 10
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
  /** Where in the text the letter `of` of the folded one begins; or where it ends, with all marks of its own:
   * the folded text has those that are not Latin's too, each at the place of its letter. */
  function placed(of: number, isEnd: boolean): number {
    let [low, high] = [0, starts.length - 1]
    while (low < high) {
      const middle = (low + high + 1) >> 1
      if ((starts[middle]?.folded ?? 0) <= of) low = middle
      else high = middle - 1
    }
    const [start, next] = [starts[low] ?? { text: 0, folded: 0 }, starts[low + 1]?.text ?? text.length]
    if (here !== low) [here, its] = [low, placesOf(text.slice(start.text, next))]
    const begins = its[of - start.folded] ?? next - start.text
    return start.text + (isEnd ? its.find((place, nth) => nth > of - start.folded && place > begins) ?? next - start.text : begins)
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
    matches.push({ from: placed(one.index, false), to: placed(pattern.lastIndex - 1, true), word })
  }
  return matches
}

const FAR = 16 * NEAR // enough of a text for that many letters, however many marks each has
const letters = (text: string) => [...text.normalize('NFC')]
const oneLine = (part: readonly string[]) => [...part.join('').replace(SPACES, ' ').replaceAll(HIGHLIGHT, '')]
const head = (part: string[], size: number) => (part.length <= size ? part : [...part.slice(0, size - 1), '…']).join('')
const tail = (part: string[], size: number) => (part.length <= size ? part : ['…', ...part.slice(1 - size)]).join('')
function middle(part: string[]): string {
  const half = Math.floor((AROUND - 1) / 2)
  return part.length <= AROUND ? part.join('') : [...part.slice(0, half), '…', ...part.slice(-half)].join('')
}

/** The line that the server shows of a text it found by the match `at`: what is around it and the others that
 * are near it, each cut to its bound. `of`: the part of the text to show it of. */
function lineAt(text: string, matches: readonly Match[], at: number, of: { from: number; to: number } = { from: 0, to: text.length }): string {
  const first = matches[at]
  if (!first) return ''
  const near = [first]
  for (const one of matches.slice(at + 1, at + 1 + NEAR)) {
    if (one.to > of.to || letters(text.slice(first.from, one.to)).length > NEAR) break
    near.push(one)
  }
  const last = near.at(-1) ?? first
  const parts = [tail(oneLine(letters(text.slice(Math.max(of.from, first.from - FAR), first.from)).slice(-NEAR)), AROUND)]
  near.forEach(({ from, to }, nth) => {
    if (nth) parts.push(middle(oneLine(letters(text.slice(near[nth - 1]?.to, from)))))
    parts.push(head(oneLine(letters(text.slice(from, to))), MATCH))
  })
  return [...parts, head(oneLine(letters(text.slice(last.to, Math.min(of.to, last.to + FAR))).slice(0, NEAR)), AROUND)].join(HIGHLIGHT)
}

/** From where to where in `text` the line of a match goes, up to the line breaks around it; no farther than is shown. */
function ownLine(text: string, { from, to }: Match): { from: number; to: number } {
  const start = Math.max(0, from - FAR)
  const [before, after] = [text.slice(start, from), text.slice(to, to + 2 * FAR)]
  const ends = after.search(/[\r\n]/)
  return { from: start + Math.max(before.lastIndexOf('\n'), before.lastIndexOf('\r')) + 1, to: to + (ends < 0 ? after.length : ends) }
}
/** How many letters two texts share from their start until one of them ends, or was cut to be shown; null when
 * another one comes before that. */
function shared(one: readonly string[], other: readonly string[]): number | null {
  let at = 0
  while (at < one.length && at < other.length && one[at] === other[at]) at += 1
  return at === one.length || at === other.length || one[at] === '…' || other[at] === '…' ? at : null
}
/** What stands around the first match of a snippet: what is before it backwards, and all that follows. */
function around(snippet: string): [string[], string[]] {
  const [before = '', its = ''] = partsOf(snippet)
  return [letters(before).reverse(), letters(snippet.slice(before.length + its.length + 2 * HIGHLIGHT.length))]
}

/** The letters and digits of what two lines share, beside the words that were found: they alone tell a line. */
function telling(side: readonly string[], agree: number): number {
  const plain = side.slice(0, agree).join('').split(HIGHLIGHT).filter((_, nth) => nth % 2 === 0)
  return plain.join('').match(/[\p{L}\p{N}]/gu)?.length ?? 0
}

/** Which of `matches` it is that a hit showed as `snippet`: the first with the very same line. When none has it,
 * something near it was changed since, and the line that it stands in may still be there letter for letter: it
 * is the one whose own line fits what was shown the furthest. Null when none does, or only one that says too
 * little to tell (`ENOUGH`), as another place that only holds the word is not what was seen. */
export function placeOf(text: string, matches: readonly Match[], snippet: string): number | null {
  const its = partsOf(snippet)[1]
  if (!its) return null
  const same = matches.map((_, nth) => nth).filter((nth) => {
    const { from, to } = matches[nth] ?? { from: 0, to: 0 }
    return head(oneLine(letters(text.slice(from, to))), MATCH) === its
  })
  const very = same.find((nth) => lineAt(text, matches, nth) === snippet)
  if (very !== undefined) return very
  const [before, after] = around(snippet)
  let best: { nth: number; letters: number } | null = null
  for (const nth of same) {
    const [itsBefore, itsAfter] = around(lineAt(text, matches, nth, ownLine(text, matches[nth] as Match)))
    const [back, on] = [shared(itsBefore, before), shared(itsAfter, after)]
    if (back === null || on === null || telling(itsBefore, back) + telling(itsAfter, on) < ENOUGH) continue
    if (back + on > (best?.letters ?? -1)) best = { nth, letters: back + on }
  }
  return best?.nth ?? null
}
