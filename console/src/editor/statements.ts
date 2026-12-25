// The statements of a text, and which one the cursor is in: Ctrl+Enter runs that one alone. A `;`
// parts them, but for one in a text, a name in quotes or a comment (`tokens.ts`), and those in a
// block, which is one statement, so that no half of it runs:
//  - Oracle: from BEGIN, DECLARE, CREATE FUNCTION and the like, or WITH FUNCTION to a line that
//    holds only `/`, as SQL*Plus has it, and so with a `<<name>>` before it. Such a line ends any
//    statement there.
//  - PostgreSQL: BEGIN ATOMIC ... END in CREATE FUNCTION, as psql has it.
//  - SQLite: CREATE TRIGGER, to `; END;`, also when EXPLAIN asks about it.
// It only says what is sent. What may run is the server's to say.
import { type Token, tokensOf } from './tokens'

export interface Statement {
  /** Its first word and its last, comments around it left out. */
  from: number
  to: number
  /** What ends it: its `;`, or the text's end. */
  end: number
}

const CREATES = /^CREATE (?:OR REPLACE )?(?:(?:NON)?EDITIONABLE )?(?:FUNCTION|PROCEDURE|PACKAGE|TRIGGER|TYPE)\b/
const PLSQL = /^(?:BEGIN\b|DECLARE\b|WITH (?:FUNCTION|PROCEDURE) (?!AS\b))/
const TRIGGER = /^(?:EXPLAIN (?:QUERY PLAN )?)?CREATE (?:TEMP |TEMPORARY )?TRIGGER\b/
const MANY = 6 // words that say what a statement is

/** Whether the `;` after these parts ends no statement: they are in a block that is open. */
function opens(sql: string, engine: string, parts: Token[]): boolean {
  const first = engine === 'oracle' ? afterLabels(sql, parts) : 0
  const words = parts.slice(first, first + MANY).map(({ kind, from, to }) => (kind === 'word' ? sql.slice(from, to).toUpperCase() : '?')).join(' ')
  if (engine === 'oracle') return CREATES.test(words) || (PLSQL.test(words) && !/^BEGIN(?: TRANSACTION| WORK)?$/.test(words))
  if (engine === 'postgres') return CREATES.test(words) && inAtomic(sql, parts)
  if (engine === 'duckdb') return false
  if (!TRIGGER.test(words)) return false
  const [before, last] = parts.slice(-2)
  return !(last && before && sql.slice(before.from, before.to) === ';' && /^end$/i.test(sql.slice(last.from, last.to)))
}
/** Which part comes after the `<<name>>`s that a block may begin with. */
function afterLabels(sql: string, parts: Token[]): number {
  let at = 0
  const sign = (i: number, is: string): boolean => parts[at + i]?.kind === 'other' && sql[parts[at + i]?.from ?? 0] === is
  while (sign(0, '<') && sign(1, '<') && sign(3, '>') && sign(4, '>')) at += 5
  return at
}
function inAtomic(sql: string, parts: Token[]): boolean {
  let depth = 0
  let was = ''
  for (const { kind, from, to } of parts) {
    const word = kind === 'word' ? sql.slice(from, to).toUpperCase() : ''
    if ((word === 'ATOMIC' && was === 'BEGIN') || (word === 'CASE' && depth)) depth += 1
    else if (word === 'END' && depth) depth -= 1
    was = word
  }
  return depth > 0
}
/** Whether it is a `/` that stands alone on its line. */
function isSlash(sql: string, { kind, from, to }: Token): boolean {
  if (kind !== 'other' || sql[from] !== '/') return false
  const start = sql.lastIndexOf('\n', from - 1) + 1
  const end = sql.indexOf('\n', to)
  return !sql.slice(start, from).trim() && !sql.slice(to, end < 0 ? undefined : end).trim()
}

/** The statements of `sql` on `engine`. Empty ones (`;;`, a comment alone) are none. */
export function statementsOf(sql: string, engine: string, tokens: readonly Token[] = tokensOf(sql, engine)): Statement[] {
  const found: Statement[] = []
  let own: Token[] = []
  const ends = (end: number): void => {
    const [first, last] = [own[0], own.at(-1)]
    if (first && last) found.push({ from: first.from, to: last.to, end })
    own = []
  }
  for (const token of tokens) {
    if (token.kind === 'comment') continue
    if (engine === 'oracle' && isSlash(sql, token)) ends(token.from)
    else if (token.kind === 'other' && sql[token.from] === ';' && !opens(sql, engine, own)) ends(token.from)
    else own.push(token)
  }
  ends(sql.length)
  return found
}

/** Which of `statements` the cursor is in, from 0; -1 when there are none. Between two it is the
 * next one, but on the line of a `;` the one before it; after the last it is the last. */
export function statementAt(sql: string, statements: readonly Statement[], cursor: number): number {
  let at = statements.findIndex(({ end }) => cursor <= end)
  if (at < 0) at = statements.length - 1
  const before = statements[at - 1]
  return before && /^[;/][^\S\n]*$/.test(sql.slice(before.end, cursor)) ? at - 1 : at
}
