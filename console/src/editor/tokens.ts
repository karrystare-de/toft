// SQL as an engine's parser splits it, as the server reads it too (`toft.core.sql_text`):
// `tests/sqltokens.json` holds the two equal. Here a text that ends inside a quote or a comment is
// being typed: that part goes to its end.

type Kind = 'word' | 'name' | 'string' | 'comment' | 'other'
export interface Token { kind: Kind; from: number; to: number }
/** A longer text is not coloured, no statement of it is marked and no name is offered: all of it is
 * read again at each letter. */
export const COLOURED_MAX = 100_000

interface Dialect {
  word: RegExp
  /** What opens a quoted name, and what closes it. */
  names: Record<string, string>
  /** What ends a comment after `--`. */
  lineEnd: RegExp
  /** A comment in a comment ends on its own. */
  nested?: boolean
  /** Oracle's `q'[...]'`. */
  qQuotes?: boolean
  /** `E'it\'s'` and `$tag$ ... $tag$`. */
  postgres?: boolean
}

const BLANK = String.raw`\t-\r\x1c-\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000`
const OTHER_LETTER = String.raw`[^\x00-\x7f${BLANK}]`
const ANY_WORD = new RegExp(String.raw`(?:[A-Za-z_]|${OTHER_LETTER})(?:[\w$]|${OTHER_LETTER})*`, 'uy')
const DIALECTS: Record<string, Dialect> = {
  oracle: { word: /[\p{L}\p{Nl}\p{No}][\p{L}\p{N}_$#]*/uy, names: { '"': '"' }, lineEnd: /\n/g, qQuotes: true },
  postgres: { word: ANY_WORD, names: { '"': '"' }, lineEnd: /[\r\n]/g, nested: true, postgres: true },
  duckdb: { word: /[\p{L}\p{Nl}\p{No}_][\p{L}\p{N}_$]*/uy, names: { '"': '"', '`': '`' }, lineEnd: /[\r\n]/g, nested: true, postgres: true },
}
const SQLITE: Dialect = { word: ANY_WORD, names: { '"': '"', '`': '`', '[': ']' }, lineEnd: /\n/g }
const Q_CLOSE: Record<string, string> = { '[': ']', '{': '}', '<': '>', '(': ')' }
const DOLLAR_TAG = /\$(?:[A-Za-z_\u{80}-\u{10ffff}][\w\u{80}-\u{10ffff}]*)?\$/uy
const BLANKS = new RegExp(`[${BLANK}]+`, 'y')

/** Where `what` matches at `at`, up to where; -1 when it doesn't. */
function past(what: RegExp, sql: string, at: number): number {
  what.lastIndex = at
  return what.test(sql) ? what.lastIndex : -1
}
/** Just past the next `closing`, or the text's end. */
const after = (sql: string, closing: string, at: number): number => {
  const found = sql.indexOf(closing, at)
  return found < 0 ? sql.length : found + closing.length
}
/** Just past what `quote` closes, which it stands in twice for itself; with `backslash`, `\'` too. */
function quoted(sql: string, at: number, quote: string, backslash = false): number {
  let i = at + 1
  while (i < sql.length) {
    if ((backslash && sql[i] === '\\') || (sql[i] === quote && sql[i + 1] === quote)) i += 2
    else if (sql[i] === quote) return i + 1
    else i += 1
  }
  return sql.length
}
function commented(sql: string, at: number, nested: boolean): number {
  if (!nested) return after(sql, '*/', at + 2)
  let depth = 0
  let i = at
  while (i < sql.length) {
    const two = sql.slice(i, i + 2)
    if (two === '/*') depth += 1
    else if (two === '*/') depth -= 1
    i += two === '/*' || two === '*/' ? 2 : 1
    if (!depth) return i
  }
  return sql.length
}

/** The parts of `sql` on `engine`, blanks left out. */
export function tokensOf(sql: string, engine: string): Token[] {
  const { word, names, lineEnd, nested = false, qQuotes, postgres } = DIALECTS[engine] ?? SQLITE
  const found: Token[] = []
  let i = 0
  const add = (kind: Kind, to: number): void => {
    found.push({ kind, from: i, to })
    i = to
  }
  while (i < sql.length) {
    const ch = sql[i] as string
    const closing = names[ch]
    let end = past(BLANKS, sql, i)
    if (end > 0) i = end
    else if (sql.startsWith('--', i)) {
      lineEnd.lastIndex = i
      add('comment', lineEnd.exec(sql)?.index ?? sql.length)
    } else if (sql.startsWith('/*', i)) add('comment', commented(sql, i, nested))
    else if (ch === "'") add('string', quoted(sql, i, "'"))
    else if (closing) add('name', closing === ch ? quoted(sql, i, ch) : after(sql, closing, i + 1))
    else if (postgres && ch === '$' && (end = past(DOLLAR_TAG, sql, i)) > 0) add('string', after(sql, sql.slice(i, end), end))
    else if ((end = past(word, sql, i)) > 0) {
      const text = sql[end] === "'" ? sql.slice(i, end).toUpperCase() : ''
      const open = sql[end + 1] ?? ''
      if (qQuotes && (text === 'Q' || text === 'NQ')) add('string', after(sql, `${Q_CLOSE[open] ?? open}'`, end + 2))
      else if (postgres && text === 'E') add('string', quoted(sql, end, "'", true))
      else add('word', end)
    } else add('other', i + ((sql.codePointAt(i) ?? 0) > 0xffff ? 2 : 1))
  }
  return found
}
