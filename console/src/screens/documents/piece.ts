// What a page can still send of a long text as it closes: the piece that changed, and which text
// it was made from (`left` in src/toft/console/screens/documents.py puts it in).
import { changeOf } from '../../editor/differ'

export interface Piece {
  /** Of the text it was made from: its length, and the CRC-32 of its UTF-16. */
  length: number
  sum: number
  /** What of that one `insert` takes the place of. */
  from: number
  to: number
  insert: string
}

const table = Uint32Array.from({ length: 256 }, (_, i) => {
  let value = i
  for (let bit = 0; bit < 8; bit += 1) value = value & 1 ? (value >>> 1) ^ 0xedb88320 : value >>> 1
  return value
})
/** Of its bytes as UTF-16, the lower half of each letter first: Python's `zlib.crc32`. */
export function sumOf(text: string): number {
  let sum = 0xffffffff
  for (let i = 0; i < text.length; i += 1) {
    const unit = text.charCodeAt(i)
    sum = (table[(sum ^ unit) & 255] as number) ^ (sum >>> 8)
    sum = (table[(sum ^ (unit >>> 8)) & 255] as number) ^ (sum >>> 8)
  }
  return (sum ^ 0xffffffff) >>> 0
}

/** What makes `text` of `old`: the least that does, with no letter cut in two. */
export function pieceOf(old: string, text: string): Piece {
  const { from, to, start, end } = changeOf(old, text)
  return { length: old.length, sum: sumOf(old), from, to, insert: text.slice(start, end) }
}
