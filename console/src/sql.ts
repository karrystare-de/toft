// SQL in pieces to colour: words, texts, numbers, binds and comments. It only colours: what a
// piece is decides nothing, and the server reads the text itself.

export type Kind = 'word' | 'text' | 'number' | 'bind' | 'comment' | ''
export interface SqlPiece { text: string; kind: Kind }

const WORDS = `
  all and any as asc between by case cast coalesce cross current date desc distinct else end except
  exists extract false fetch first filter following from full group having in inner intersect
  interval is join last lateral left like limit minus natural next not null nulls offset on only or
  order outer over partition preceding range recursive right row rows select set sysdate systimestamp
  then timestamp to trunc true unbounded union using values when where window with
`.trim().split(/\s+/)
const IS_WORD = new Set(WORDS)
const PIECE = new RegExp([
  String.raw`(?<comment>--[^\n]*|/\*[\s\S]*?(?:\*/|$))`,
  String.raw`(?<text>'(?:[^']|'')*(?:'|$))`,
  String.raw`(?<named>"[^"\n]*(?:"|$))`, // a name in quotes: no word, and no bind in it
  String.raw`(?<bind>%\([A-Za-z_]\w*\)s|(?<!:):[A-Za-z_][\w$#]*)`,
  String.raw`(?<number>\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)`,
  String.raw`(?<word>[A-Za-z_][\w$#]*)`,
].join('|'), 'g')
/** A longer text is not coloured: it would make each key a wait. */
export const COLOURED_MAX = 100_000

/** The lines of `sql`, each in pieces. */
export function linesOf(sql: string): SqlPiece[][] {
  const lines: SqlPiece[][] = [[]]
  const add = (text: string, kind: Kind) => {
    text.split('\n').forEach((part, at) => {
      if (at) lines.push([])
      if (part) lines.at(-1)?.push({ text: part, kind })
    })
  }
  if (sql.length > COLOURED_MAX) {
    add(sql, '')
    return lines
  }
  let from = 0
  for (const found of sql.matchAll(PIECE)) {
    const { comment, text, bind, number, word } = found.groups ?? {}
    const kind: Kind = comment ? 'comment' : text ? 'text' : bind ? 'bind' : number ? 'number'
      : word && IS_WORD.has(word.toLowerCase()) ? 'word' : ''
    if (!kind) continue
    add(sql.slice(from, found.index), '')
    add(found[0], kind)
    from = found.index + found[0].length
  }
  add(sql.slice(from), '')
  return lines
}

/** A field of the page holds each line's end as `\n`. `text`, edited there, with the ends that
 * `was` has, so that an edit of one line is a change of one line. */
export const withEndsOf = (was: string, text: string): string => {
  const plain = text.replace(/\r\n/g, '\n')
  return /\r\n/.test(was) && !/[^\r]\n/.test(was) ? plain.replace(/\n/g, '\r\n') : plain
}
/** `text` as a field of the page holds it. */
export const inField = (text: string): string => text.replace(/\r\n?/g, '\n')
