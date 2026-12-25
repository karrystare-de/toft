// Where a text matched what was looked for. It is only ever text: a page shows each piece by
// itself (`components/MarkedText.vue`), so a name or a description is never read as HTML.

export interface Piece { text: string; hit: boolean }

/** The server's snippet, whose matches stand between `**`s. */
export const piecesOf = (snippet: string): Piece[] =>
  snippet.split('**').map((text, at) => ({ text, hit: at % 2 === 1 })).filter(({ text }) => text)

export const wordsOf = (typed: string): string[] => typed.toLowerCase().split(/\s+/).filter(Boolean)

const lower = (text: string): string => text.toLowerCase()
/** `text` as it is compared, and where in it each letter of that stands: `İ` in small letters is two,
 * and an accent by itself may be none. */
function comparedAs(text: string, as: (text: string) => string): [low: string, place: (at: number) => number] {
  if (/^[\0-\x7f]*$/.test(text)) return [as(text), (at) => at]
  const places: number[] = []
  let low = ''
  let from = 0
  for (const letter of text) {
    low += as(letter)
    while (places.length < low.length) places.push(from)
    from += letter.length
  }
  return [low, (at) => places[at] ?? text.length]
}

/** `text` with each place marked that holds one of `words` (`wordsOf`); `as`: how the words were made
 * what they are, where that is another way. */
export function marked(text: string, words: readonly string[], as = lower): Piece[] {
  const [low, place] = comparedAs(text, as)
  const hit = new Uint8Array(text.length)
  for (const word of words) {
    for (let at = low.indexOf(word); at >= 0; at = low.indexOf(word, at + word.length)) hit.fill(1, place(at), place(at + word.length))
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
