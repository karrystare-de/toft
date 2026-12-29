// Finding words, and where a text holds them. `folded` is the one rule for the whole console: the
// server's own (`toft.core.search.folded`) gives the same, and the tests of both read `tests/words.json`.
// A text is only ever text: a page shows each piece by itself (`components/MarkedText.vue`), so a name
// or a description is never read as HTML.

export interface Piece { text: string; hit: boolean }

/** The server's snippet taken apart: what stands before its first match, that match, what stands before the
 * next one, and so on. Its matches stand between `**`s, and beside one the text may have a `*` of its own
 * (`***orders***` is that word in italics): a match begins and ends with no such sign, so the last two
 * before it are the snippet's, and the first two after it. */
export function partsOf(snippet: string): string[] {
  const parts: string[] = []
  const opens = /\*\*(?!\*)/g
  let at = 0
  for (let open = opens.exec(snippet); open; open = opens.exec(snippet)) {
    const end = snippet.indexOf('**', opens.lastIndex)
    if (end < 0) break
    parts.push(snippet.slice(at, open.index), snippet.slice(opens.lastIndex, end))
    opens.lastIndex = at = end + 2
  }
  return [...parts, snippet.slice(at)]
}
/** The server's snippet, with its matches marked. */
export const piecesOf = (snippet: string): Piece[] =>
  partsOf(snippet).map((text, at) => ({ text, hit: at % 2 === 1 })).filter(({ text }) => text)

const isPlain = (text: string): boolean => /^[\0-\x7f]*$/.test(text)
const OTHERS: Partial<Record<string, string>> = { đ: 'd', ß: 'ss', ς: 'σ' }
const folds = new Map<string, string>() // of each letter that was met
function foldOf(letter: string): string {
  const had = folds.get(letter)
  if (had !== undefined) return had
  const low = letter.toLowerCase()
  const first = low.normalize('NFD').charAt(0)
  const fold = /[\u0300-\u036f]/.test(letter) ? '' : /[a-z]/.test(first) ? first : OTHERS[low] ?? low
  folds.set(letter, fold)
  return fold
}
/** `text` as words are looked for in it: in small letters, each Latin letter without its marks, `đ` as
 * `d` and `ß` as `ss`. */
export function folded(text: string): string {
  if (isPlain(text)) return text.toLowerCase()
  let all = ''
  for (const letter of text.normalize('NFC')) all += foldOf(letter)
  return all
}
/** The words that were typed, `folded`; one without a letter or a digit asks for nothing (the dash of a title
 * that was pasted), unless each of them is such a one. A tag may be typed as it is written, `#lake`. */
export function wordsOf(typed: string): string[] {
  const words = folded(typed).split(/\s+/).filter(Boolean)
  const asking = words.filter((word) => /[\p{L}\p{N}]/u.test(word)).map((word) => word.replace(/^#+/, ''))
  return asking.length ? asking : words
}

/** `word` without the signs of a sentence or of SQL around it, as it is when it is copied out of one
 * (`"customer_id",`); the server's own is `toft.core.search.bare`. */
export const bare = (word: string): string => word.replace(/^["'`“”‘’«»()[\]{}<>.,;:=*?!…]+|["'`“”‘’«»()[\]{}<>.,;:=*?!…]+$/g, '') || word

/** Whether `text` holds each of `words` (`wordsOf`), in any order, with or without their marks. */
export function holds(text: string, words: readonly string[]): boolean {
  if (!words.length) return true
  const all = folded(text)
  return words.every((word) => all.includes(word))
}

/** Where each letter of `folded(text)` begins in `text`, and its end. A letter is one with what joins it:
 * the marks after it, or the parts of a Korean syllable. */
export function placesOf(text: string): number[] {
  const places: number[] = []
  let at = 0
  for (const letter of text.match(/[^\p{M}\u1160-\u11ff]?[\p{M}\u1160-\u11ff]*/gu) ?? []) {
    for (let of = folded(letter).length; of > 0; of -= 1) places.push(at)
    at += letter.length
  }
  return [...places, at]
}

/** `text` with each place marked that holds one of `words` (`wordsOf`): its own letters, marks and all. */
export function marked(text: string, words: readonly string[]): Piece[] {
  const all = folded(text)
  const places = isPlain(text) ? null : placesOf(text)
  const hit = new Uint8Array(text.length)
  for (const word of words) {
    for (let at = all.indexOf(word); at >= 0; at = all.indexOf(word, at + word.length)) {
      const end = at + word.length
      hit.fill(1, places?.[at] ?? at, places?.[end] ?? end)
    }
  }
  const pieces: Piece[] = []
  let from = 0
  for (let at = 1; at <= text.length; at += 1) {
    if (at < text.length && hit[at] === hit[from]) continue
    pieces.push({ text: text.slice(from, at), hit: hit[from] === 1 })
    from = at
  }
  return pieces
}
