// Where a text matched what was looked for. It is only ever text: a page shows each piece by
// itself (`components/MarkedText.vue`), so a name or a description is never read as HTML.

export interface Piece { text: string; hit: boolean }

/** The server's snippet, whose matches stand between `**`s. */
export const piecesOf = (snippet: string): Piece[] =>
  snippet.split('**').map((text, at) => ({ text, hit: at % 2 === 1 })).filter(({ text }) => text)

export const wordsOf = (typed: string): string[] => typed.toLowerCase().split(/\s+/).filter(Boolean)

/** `text` with each place marked that holds one of `words` (`wordsOf`). */
export function marked(text: string, words: readonly string[]): Piece[] {
  const low = text.toLowerCase()
  if (low.length !== text.length) return [{ text, hit: false }] // İ: its places would be off
  const hit = new Uint8Array(text.length)
  for (const word of words) {
    for (let at = low.indexOf(word); at >= 0; at = low.indexOf(word, at + word.length)) hit.fill(1, at, at + word.length)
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
